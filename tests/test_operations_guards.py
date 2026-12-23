"""Guards between splits, transfers, held loan installments and the lists that show them."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Category, Rule, Transaction, TransactionSplit
from backend.services import rules_service, search, transactions_service
from backend.services.transfer_matcher import suggest_heuristic_transfers


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def client(engine):
    def override():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def _add(session: Session, row):
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _account(session: Session, name: str, **fields) -> Account:
    return _add(session, Account(name=name, type="courant", opening_date=date(2026, 1, 1), **fields))


def _transaction(session: Session, account: Account, amount: float, payee: str = "VIR X", **fields) -> Transaction:
    values = {"date": date(2026, 3, 1), "raw_payee": payee, "payee": payee, **fields}
    return _add(session, Transaction(account_id=account.id, amount=amount, **values))


def test_a_split_operation_is_not_suggested_as_a_transfer(session):
    a, b = _account(session, "A"), _account(session, "B")
    _transaction(session, a, -50, is_split=True)
    _transaction(session, b, 50)

    assert suggest_heuristic_transfers(session) == []


@pytest.mark.parametrize(
    "other, message",
    [
        ({"amount": 50, "is_split": True}, "ventilée"),
        ({"amount": 40}, "montants opposés"),
        ({"amount": 50, "same_account": True}, "comptes différents"),
    ],
)
def test_linking_refuses_a_pair_that_is_not_one_transfer(client, session, other, message):
    """The pair list may be stale: the two operations changed since it was drawn."""
    a, b = _account(session, "A"), _account(session, "B")
    first = _transaction(session, a, -50)
    target = a if other.pop("same_account", False) else b
    second = _transaction(session, target, other.pop("amount"), **other)

    response = client.post(
        "/transfers/link", json={"transaction_id": first.id, "linked_transaction_id": second.id}
    )

    assert response.status_code == 422
    assert message in response.json()["detail"]
    session.expire_all()
    assert not session.get(Transaction, first.id).is_transfer
    assert not session.get(Transaction, second.id).is_transfer


@pytest.mark.parametrize("typed", ["école", "ECOLE", "Ecole"])
def test_account_list_search_ignores_case_and_accents(session, typed):
    account = _account(session, "A")
    _transaction(session, account, -10, payee="ÉCOLE Sainte-Anne")
    _transaction(session, account, -10, payee="Boulangerie")

    found, total = transactions_service.list_account_transactions(session, account.id, q=typed)

    assert total == 1
    assert found[0].payee == "ÉCOLE Sainte-Anne"


@pytest.mark.parametrize("typed, expected", [("100%", ["Remise 100%"]), ("A_B", ["REF A_B"])])
def test_account_list_search_takes_percent_and_underscore_literally(session, typed, expected):
    account = _account(session, "A")
    for payee in ("Remise 100%", "Total 1000", "REF A_B", "REF AXB"):
        _transaction(session, account, -10, payee=payee)

    found, _ = transactions_service.list_account_transactions(session, account.id, q=typed)

    assert [t.payee for t in found] == expected


def _held_installment(session: Session) -> Transaction:
    """An installment kept on the credit account alone ("statement missing")."""
    credit = _account(session, "Prêt")
    return _transaction(session, credit, 300, payee="ECHEANCE PRET", loan_part="unfound",
                        normalized_payee="ECHEANCE PRET")


def test_uncategorized_search_matches_the_counters_on_held_installments(session):
    _held_installment(session)

    assert search.search_transactions(session, uncategorized_only=True)["total"] == 0


def test_no_rule_gives_a_category_to_a_held_installment(client, session):
    held = _held_installment(session)
    category = _add(session, Category(name="Divers", kind="depense"))
    rule = _add(session, Rule(field="payee", match_type="contient", pattern="ECHEANCE", category_id=category.id))

    assert client.post("/rules/apply").json() == {"updated": 0, "remaining_uncategorized": 0}
    assert rules_service.apply_rule(session, rule.id) == {"updated": 0}
    session.refresh(held)
    assert held.category_id is None


def test_applying_the_rules_does_not_reload_each_leftover_operation(client, session, engine):
    """The count of what remains used to reload every operation one by one after the commit."""
    account = _account(session, "A")
    category = _add(session, Category(name="Divers", kind="depense"))
    session.add(Rule(field="payee", match_type="contient", pattern="CONNU", category_id=category.id))
    for index in range(60):
        session.add(Transaction(account_id=account.id, date=date(2026, 3, 1), amount=-1,
                                raw_payee=f"X{index}", payee=f"X{index}"))
    _transaction(session, account, -1, payee="CONNU")
    queries: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda conn, cursor, statement, *a: queries.append(statement))

    result = client.post("/rules/apply").json()

    assert result == {"updated": 1, "remaining_uncategorized": 60}
    by_id = [query for query in queries if query.endswith("WHERE transactions.id = ?")]
    assert len(by_id) <= 1


def _split_operation(client, session: Session) -> tuple[Transaction, int]:
    """A -100 operation split -60 / -40, and the id of the category of the parts."""
    account = _account(session, "A")
    category = _add(session, Category(name="Divers", kind="depense"))
    operation = _transaction(session, account, -100, payee="COURSES")
    response = client.put(f"/transactions/{operation.id}/splits", json={"splits": [
        {"category_id": category.id, "amount": -60}, {"category_id": category.id, "amount": -40},
    ]})
    assert response.status_code == 200
    return operation, category.id


def _edit(client, operation_id: int, **changes):
    values = {"date": "2026-03-01", "amount": -100, "payee": "COURSES", "memo": None, "category_id": None}
    return client.put(f"/transactions/{operation_id}", json={**values, **changes})


def test_the_amount_of_a_split_operation_cannot_change_under_its_parts(client, session):
    operation, _ = _split_operation(client, session)

    response = _edit(client, operation.id, amount=-30)

    assert response.status_code == 422
    assert "ventilée" in response.json()["detail"]
    session.expire_all()
    assert session.get(Transaction, operation.id).amount == -100


def test_the_other_fields_of_a_split_operation_stay_editable(client, session):
    operation, _ = _split_operation(client, session)

    assert _edit(client, operation.id, memo="ticket").status_code == 200


def test_removing_the_split_frees_the_amount(client, session):
    """The way out of the refusal above: an empty list of parts removes the split."""
    operation, _ = _split_operation(client, session)

    assert client.put(f"/transactions/{operation.id}/splits", json={"splits": []}).status_code == 200
    assert _edit(client, operation.id, amount=-30).status_code == 200

    session.expire_all()
    assert not session.get(Transaction, operation.id).is_split
    assert session.exec(select(TransactionSplit)).all() == []
