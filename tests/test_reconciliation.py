from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Reconciliation, Transaction
from backend.services.errors import NotFoundError, ValidationError
from backend.services.reconciliation import finish_reconciliation, reconcile_state


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    return engine


@pytest.fixture
def session(engine) -> Session:
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, opening_balance: float = 100.0) -> int:
    account = Account(
        name="Compte", type="courant", opening_balance=opening_balance, opening_date=date(2024, 1, 1)
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _tx(
    session: Session,
    account_id: int,
    day: date,
    amount: float,
    status: str | None = None,
    payee: str = "P",
) -> int:
    transaction = Transaction(
        account_id=account_id,
        date=day,
        amount=amount,
        raw_payee=payee,
        payee=payee,
        normalized_payee=payee.lower(),
        cleared_status=status,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction.id


def _statuses(session: Session) -> dict[int, str | None]:
    session.expire_all()
    return {t.id: t.cleared_status for t in session.exec(select(Transaction)).all()}


def test_state_lists_unreconciled_up_to_date(session: Session):
    account_id = _account(session)
    late = _tx(session, account_id, date(2024, 2, 10), -5.0, payee="Late")
    first_same_day = _tx(session, account_id, date(2024, 1, 31), -10.0, "cleared", payee="B")
    second_same_day = _tx(session, account_id, date(2024, 1, 31), -20.0, None, payee="A")
    early = _tx(session, account_id, date(2024, 1, 5), -1.0, payee="Early")
    _tx(session, account_id, date(2024, 1, 6), -2.0, "reconciled", payee="Done")
    other_account = _account(session)
    _tx(session, other_account, date(2024, 1, 7), -3.0, payee="Other")

    state = reconcile_state(session, account_id, date(2024, 1, 31))

    assert state["account_id"] == account_id
    assert state["statement_date"] == date(2024, 1, 31)
    assert [item["id"] for item in state["items"]] == [early, first_same_day, second_same_day]
    assert late not in [item["id"] for item in state["items"]]
    assert set(state["items"][0]) == {"id", "date", "payee", "memo", "amount", "cleared_status"}
    assert state["items"][1]["cleared_status"] == "cleared"
    assert state["last_reconciliation"] is None


def test_state_reconciled_balance_includes_opening(session: Session):
    account_id = _account(session, opening_balance=100.0)
    _tx(session, account_id, date(2024, 1, 6), -2.25, "reconciled")
    _tx(session, account_id, date(2024, 1, 7), 10.0, "reconciled")
    _tx(session, account_id, date(2024, 1, 8), -50.0, "cleared")
    _tx(session, account_id, date(2024, 1, 9), -50.0, None)

    state = reconcile_state(session, account_id, date(2024, 1, 31))

    assert state["reconciled_balance"] == 107.75


def test_state_unknown_account(session: Session):
    with pytest.raises(NotFoundError) as excinfo:
        reconcile_state(session, 999, date(2024, 1, 31))
    assert excinfo.value.message == "Account not found"


def test_finish_with_zero_difference(session: Session):
    account_id = _account(session, opening_balance=100.0)
    a = _tx(session, account_id, date(2024, 1, 5), -30.0)
    b = _tx(session, account_id, date(2024, 1, 6), 10.0, "cleared")
    untouched = _tx(session, account_id, date(2024, 1, 7), -1.0)

    result = finish_reconciliation(session, account_id, date(2024, 1, 31), 80.0, [a, b])

    assert result["reconciled"] == 2
    statuses = _statuses(session)
    assert statuses[a] == "reconciled"
    assert statuses[b] == "reconciled"
    assert statuses[untouched] is None
    rows = session.exec(select(Reconciliation)).all()
    assert len(rows) == 1
    assert rows[0].id == result["reconciliation_id"]
    assert rows[0].account_id == account_id
    assert rows[0].statement_date == date(2024, 1, 31)
    assert rows[0].statement_balance == 80.0
    assert reconcile_state(session, account_id, date(2024, 1, 31))["reconciled_balance"] == 80.0


def test_finish_within_tolerance_and_duplicate_ids(session: Session):
    account_id = _account(session, opening_balance=0.0)
    a = _tx(session, account_id, date(2024, 1, 5), -10.0)

    result = finish_reconciliation(session, account_id, date(2024, 1, 31), -10.004, [a, a])

    assert result["reconciled"] == 1


def test_finish_empty_selection_allowed(session: Session):
    account_id = _account(session, opening_balance=100.0)
    _tx(session, account_id, date(2024, 1, 5), -30.0, "reconciled")

    result = finish_reconciliation(session, account_id, date(2024, 1, 31), 70.0, [])

    assert result["reconciled"] == 0
    assert session.exec(select(Reconciliation)).one().id == result["reconciliation_id"]


def test_finish_with_difference_422_nothing_written(session: Session):
    account_id = _account(session, opening_balance=100.0)
    a = _tx(session, account_id, date(2024, 1, 5), -30.0)

    with pytest.raises(ValidationError) as excinfo:
        finish_reconciliation(session, account_id, date(2024, 1, 31), 75.5, [a])

    assert excinfo.value.status_code == 422
    assert excinfo.value.message == "Difference of 5.50 remains"
    assert excinfo.value.message_fr == "Il reste un écart de 5,50 €."
    assert _statuses(session)[a] is None
    assert session.exec(select(Reconciliation)).all() == []


def test_finish_rejects_other_account_transaction(session: Session):
    account_id = _account(session, opening_balance=0.0)
    other_account = _account(session, opening_balance=0.0)
    mine = _tx(session, account_id, date(2024, 1, 5), -10.0)
    foreign = _tx(session, other_account, date(2024, 1, 5), -10.0)

    with pytest.raises(ValidationError) as excinfo:
        finish_reconciliation(session, account_id, date(2024, 1, 31), -20.0, [mine, foreign])

    assert excinfo.value.message == f"Transaction {foreign} cannot be reconciled"
    assert excinfo.value.message_fr == f"L'opération {foreign} ne peut pas être rapprochée."
    statuses = _statuses(session)
    assert statuses[mine] is None and statuses[foreign] is None
    assert session.exec(select(Reconciliation)).all() == []


def test_finish_rejects_unknown_transaction(session: Session):
    account_id = _account(session, opening_balance=0.0)

    with pytest.raises(ValidationError) as excinfo:
        finish_reconciliation(session, account_id, date(2024, 1, 31), 0.0, [9999])

    assert excinfo.value.message == "Transaction 9999 cannot be reconciled"


def test_finish_rejects_after_statement_date(session: Session):
    account_id = _account(session, opening_balance=0.0)
    late = _tx(session, account_id, date(2024, 2, 1), -10.0)

    with pytest.raises(ValidationError) as excinfo:
        finish_reconciliation(session, account_id, date(2024, 1, 31), -10.0, [late])

    assert excinfo.value.message == f"Transaction {late} cannot be reconciled"
    assert _statuses(session)[late] is None


def test_finish_rejects_already_reconciled(session: Session):
    account_id = _account(session, opening_balance=0.0)
    done = _tx(session, account_id, date(2024, 1, 5), -10.0, "reconciled")

    with pytest.raises(ValidationError) as excinfo:
        finish_reconciliation(session, account_id, date(2024, 1, 31), -20.0, [done])

    assert excinfo.value.message == f"Transaction {done} cannot be reconciled"


def test_finish_bad_id_reported_in_ascending_order(session: Session):
    account_id = _account(session, opening_balance=0.0)
    other_account = _account(session, opening_balance=0.0)
    first = _tx(session, other_account, date(2024, 1, 5), -1.0)
    second = _tx(session, other_account, date(2024, 1, 5), -1.0)

    with pytest.raises(ValidationError) as excinfo:
        finish_reconciliation(session, account_id, date(2024, 1, 31), 0.0, [second, first])

    assert excinfo.value.message == f"Transaction {first} cannot be reconciled"


def test_finish_unknown_account(session: Session):
    with pytest.raises(NotFoundError):
        finish_reconciliation(session, 999, date(2024, 1, 31), 0.0, [])


def test_last_reconciliation_returned(session: Session):
    account_id = _account(session, opening_balance=0.0)
    a = _tx(session, account_id, date(2024, 1, 5), -10.0)
    b = _tx(session, account_id, date(2024, 2, 5), -5.0)
    finish_reconciliation(session, account_id, date(2024, 1, 31), -10.0, [a])
    finish_reconciliation(session, account_id, date(2024, 2, 29), -15.0, [b])

    state = reconcile_state(session, account_id, date(2024, 3, 31))

    assert state["last_reconciliation"] == {
        "statement_date": date(2024, 2, 29),
        "statement_balance": -15.0,
    }


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_routes_roundtrip(client: TestClient, session: Session):
    account_id = _account(session, opening_balance=100.0)
    a = _tx(session, account_id, date(2024, 1, 5), -30.0, payee="Shop")

    response = client.get(
        f"/accounts/{account_id}/reconcile", params={"statement_date": "2024-01-31"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reconciled_balance"] == 100.0
    assert body["statement_date"] == "2024-01-31"
    assert body["last_reconciliation"] is None
    assert [item["id"] for item in body["items"]] == [a]
    assert body["items"][0]["payee"] == "Shop"

    response = client.post(
        f"/accounts/{account_id}/reconcile",
        json={"statement_date": "2024-01-31", "statement_balance": 10.0, "transaction_ids": [a]},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Difference of -60.00 remains"

    response = client.post(
        f"/accounts/{account_id}/reconcile",
        json={"statement_date": "2024-01-31", "statement_balance": 70.0, "transaction_ids": [a]},
    )
    assert response.status_code == 200
    assert response.json()["reconciled"] == 1
    reconciliation_id = response.json()["reconciliation_id"]

    response = client.get(
        f"/accounts/{account_id}/reconcile", params={"statement_date": "2024-01-31"}
    )
    body = response.json()
    assert body["reconciled_balance"] == 70.0
    assert body["items"] == []
    assert body["last_reconciliation"] == {"statement_date": "2024-01-31", "statement_balance": 70.0}
    assert reconciliation_id >= 1

    assert client.get("/accounts/999/reconcile", params={"statement_date": "2024-01-31"}).status_code == 404
    assert client.get(f"/accounts/{account_id}/reconcile").status_code == 422


@pytest.mark.parametrize("bad_balance", [float("nan"), float("inf"), float("-inf")])
def test_finish_rejects_non_finite_balance(session: Session, bad_balance: float):
    account_id = _account(session, opening_balance=0.0)
    a = _tx(session, account_id, date(2024, 1, 5), -10.0)

    with pytest.raises(ValidationError):
        finish_reconciliation(session, account_id, date(2024, 1, 31), bad_balance, [a])

    assert _statuses(session)[a] is None
    assert session.exec(select(Reconciliation)).all() == []


def test_route_rejects_nan_balance(client: TestClient, session: Session):
    account_id = _account(session, opening_balance=0.0)
    a = _tx(session, account_id, date(2024, 1, 5), -10.0)

    response = client.post(
        f"/accounts/{account_id}/reconcile",
        content=f'{{"statement_date": "2024-01-31", "statement_balance": NaN, "transaction_ids": [{a}]}}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert _statuses(session)[a] is None
    assert session.exec(select(Reconciliation)).all() == []


def test_finish_float_sums_reconcile_with_zero_difference(session: Session):
    account_id = _account(session, opening_balance=100.0)
    ids = [_tx(session, account_id, date(2024, 1, 5 + i), 0.1) for i in range(10)]
    ids += [_tx(session, account_id, date(2024, 1, 20), 0.2)]

    result = finish_reconciliation(session, account_id, date(2024, 1, 31), 101.2, ids)

    assert result["reconciled"] == 11
