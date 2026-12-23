"""Regression tests for the final review of the transfers work (rules, import, suggestions).

Each test reproduces one defect found by the whole-branch review: rules re-applied to
operations that had just become transfers, preview/commit disagreement at import, inapplicable
transfer rules blocking others, a pending operation stolen as a counterpart, and so on.
"""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Category, CategorySuggestion, Rule, Transaction
from backend.services import bank_import, rules_service, transfer_matcher
from backend.schemas import RuleCreate


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'review.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine, tmp_path, monkeypatch):
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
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


def _account(session: Session, name: str, is_closed: bool = False) -> int:
    account = Account(
        name=name, type="courant", opening_date=date(2026, 1, 1), is_closed=is_closed
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _category(session: Session, name: str = "Divers") -> int:
    category = Category(name=name, kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    return category.id


def _tx(session: Session, account_id: int, amount: float, payee: str, day: int = 5, **kw) -> Transaction:
    transaction = Transaction(
        account_id=account_id, date=date(2026, 3, day), amount=amount,
        raw_payee=payee, payee=payee, **kw,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _reload(session: Session, transaction: Transaction) -> Transaction:
    session.expire_all()
    return session.get(Transaction, transaction.id)


def _rule(session: Session, pattern: str, priority: int = 0, **target) -> Rule:
    return rules_service.create_rule(
        session,
        RuleCreate(field="payee", match_type="contient", pattern=pattern, priority=priority, **target),
    )


# ---- 1. rules never touch an operation that became a transfer earlier in the same run ----


def test_rules_apply_skips_operation_linked_earlier_in_same_run(session, client):
    a, b = _account(session, "A"), _account(session, "B")
    category = _category(session)
    source = _tx(session, a, -50.0, "EPARGNE MENSUELLE")
    opposite = _tx(session, b, 50.0, "VERSEMENT RECU")
    _rule(session, "EPARGNE", transfer_account_id=b)
    _rule(session, "VERSEMENT", category_id=category)

    response = client.post("/rules/apply")

    assert response.json()["updated"] == 1
    source, opposite = _reload(session, source), _reload(session, opposite)
    assert source.linked_transaction_id == opposite.id
    assert opposite.linked_transaction_id == source.id
    assert opposite.category_id is None


def test_rules_apply_does_not_break_a_link_made_earlier_in_same_run(session, client):
    a, b, c = _account(session, "A"), _account(session, "B"), _account(session, "C")
    source = _tx(session, a, -50.0, "EPARGNE MENSUELLE")
    opposite = _tx(session, b, 50.0, "VERSEMENT RECU")
    _rule(session, "EPARGNE", transfer_account_id=b)
    _rule(session, "VERSEMENT", transfer_account_id=c)

    response = client.post("/rules/apply")

    assert response.json()["updated"] == 1
    source, opposite = _reload(session, source), _reload(session, opposite)
    assert source.linked_transaction_id == opposite.id
    assert opposite.linked_transaction_id == source.id


STATEMENT_B = "!Type:Bank\r\nD03/03/26\r\nT50.00\r\nPVIR RECU COURANT\r\n^\r\n".encode("utf-8")


def test_import_keeps_pending_link_made_by_the_user(session):
    a, b, c = _account(session, "A"), _account(session, "B"), _account(session, "C")
    waiting = _tx(session, a, -50.0, "VIR LIVRET", day=3)
    transfer_matcher.assign_transfer(session, waiting.id, b)
    _rule(session, "RECU", transfer_account_id=c)

    analyzed = bank_import.analyze_bank_import(session, b, "b.qif", STATEMENT_B)
    bank_import.commit_bank_import(session, analyzed["token"])

    waiting = _reload(session, waiting)
    imported = session.exec(select(Transaction).where(Transaction.account_id == b)).one()
    assert waiting.linked_transaction_id == imported.id
    assert imported.linked_transaction_id == waiting.id


# ---- 2. editing a field of a transfer that carries a category keeps the link ----


def test_editing_memo_of_linked_transfer_with_category_keeps_link(session, client):
    a, b = _account(session, "A"), _account(session, "B")
    category = _category(session)
    source = _tx(session, a, -50.0, "VIR", category_id=category)
    opposite = _tx(session, b, 50.0, "RECU", category_id=category)
    client.post("/transfers/link", json={"transaction_id": source.id, "linked_transaction_id": opposite.id})
    row = _reload(session, source)

    response = client.put(
        f"/transactions/{source.id}",
        json={"date": row.date.isoformat(), "amount": row.amount, "payee": row.payee,
              "memo": "note", "category_id": row.category_id},
    )

    assert response.status_code == 200
    assert response.json()["transfer_state"] == "linked"
    assert _reload(session, opposite).linked_transaction_id == source.id


def test_manual_link_clears_categories(session, client):
    a, b = _account(session, "A"), _account(session, "B")
    category = _category(session)
    source = _tx(session, a, -50.0, "VIR", category_id=category)
    opposite = _tx(session, b, 50.0, "RECU", category_id=category)

    client.post("/transfers/link", json={"transaction_id": source.id, "linked_transaction_id": opposite.id})

    assert _reload(session, source).category_id is None
    assert _reload(session, opposite).category_id is None


# ---- 3. a pending operation aimed at another account is not a counterpart ----


def test_pending_toward_another_account_is_not_taken_as_counterpart(session):
    a, b, c = _account(session, "A"), _account(session, "B"), _account(session, "C")
    elsewhere = _tx(session, b, 100.0, "RECU")
    transfer_matcher.assign_transfer(session, elsewhere.id, c)
    source = _tx(session, a, -100.0, "VIR")

    result = transfer_matcher.assign_transfer(session, source.id, b)

    assert result["state"] == "pending"
    elsewhere = _reload(session, elsewhere)
    assert elsewhere.linked_transaction_id is None
    assert elsewhere.transfer_target_account_id == c


def test_pending_toward_the_source_account_is_a_counterpart(session):
    a, b = _account(session, "A"), _account(session, "B")
    waiting = _tx(session, b, 100.0, "RECU")
    transfer_matcher.assign_transfer(session, waiting.id, a)
    source = _tx(session, a, -100.0, "VIR")

    result = transfer_matcher.assign_transfer(session, source.id, b)

    assert result == {"state": "linked", "linked_transaction_id": waiting.id}


# ---- 4. import preview and commit agree when a transfer rule cannot apply ----


def test_import_into_the_rule_target_account_is_ordinary_in_preview_and_commit(session):
    a, b = _account(session, "A"), _account(session, "B")
    _rule(session, "RECU", transfer_account_id=b)

    analyzed = bank_import.analyze_bank_import(session, b, "b.qif", STATEMENT_B)
    line = analyzed["lines"][0]
    assert line["is_transfer"] is False
    assert line["is_uncategorized"] is True
    committed = bank_import.commit_bank_import(session, analyzed["token"])

    imported = session.exec(select(Transaction).where(Transaction.account_id == b)).one()
    assert imported.is_transfer is False
    assert imported.category_source is None
    assert committed["summary"]["uncategorized"] == 1
    assert a != b


def test_import_rule_toward_closed_account_does_not_block_lower_priority_rule(session):
    a, closed = _account(session, "A"), _account(session, "Ancien")
    category = _category(session)
    _rule(session, "RECU", priority=5, transfer_account_id=closed)
    session.add(Rule(field="payee", match_type="contient", pattern="RECU", category_id=category, priority=0))
    session.get(Account, closed).is_closed = True  # closed after the rule was created
    session.add(session.get(Account, closed))
    session.commit()

    analyzed = bank_import.analyze_bank_import(session, a, "a.qif", STATEMENT_B)

    assert analyzed["lines"][0]["category_id"] == category
    assert analyzed["lines"][0]["is_transfer"] is False


# ---- 5. a transfer rule that cannot apply neither wins nor discards a suggestion ----


def test_rules_apply_inapplicable_transfer_rule_does_not_block_other_rules(session, client):
    a, b = _account(session, "A"), _account(session, "B")
    category = _category(session)
    tx = _tx(session, a, -20.0, "VIR LIVRET")
    _rule(session, "LIVRET", priority=5, transfer_account_id=b)
    session.add(Rule(field="payee", match_type="contient", pattern="LIVRET", category_id=category, priority=0))
    session.commit()
    session.get(Account, b).is_closed = True
    session.add(session.get(Account, b))
    session.commit()

    response = client.post("/rules/apply")

    assert response.json()["updated"] == 1
    assert _reload(session, tx).category_id == category


def test_apply_rule_keeps_suggestion_when_transfer_rule_cannot_apply(session):
    a = _account(session, "A")
    category = _category(session)
    tx = _tx(session, a, -20.0, "VIR LIVRET")
    rule = _rule(session, "LIVRET", transfer_account_id=_account(session, "B"))
    session.add(CategorySuggestion(transaction_id=tx.id, category_id=category, status="pending"))
    session.commit()
    session.get(Account, rule.transfer_account_id).is_closed = True
    session.add(session.get(Account, rule.transfer_account_id))
    session.commit()

    assert rules_service.apply_rule(session, rule.id) == {"updated": 0}

    session.expire_all()
    suggestion = session.exec(select(CategorySuggestion)).one()
    assert suggestion.status == "pending"


# ---- 7. assigning a transfer drops pending category suggestions of both sides ----


def test_assign_transfer_discards_pending_suggestions(session):
    a, b = _account(session, "A"), _account(session, "B")
    category = _category(session)
    source = _tx(session, a, -50.0, "VIR")
    opposite = _tx(session, b, 50.0, "RECU")
    session.add(CategorySuggestion(transaction_id=source.id, category_id=category, status="pending"))
    session.add(CategorySuggestion(transaction_id=opposite.id, category_id=category, status="pending"))
    session.commit()

    transfer_matcher.assign_transfer(session, source.id, b)

    session.expire_all()
    assert [s.status for s in session.exec(select(CategorySuggestion)).all()] == ["rejected", "rejected"]


# ---- night of 2026-11-18: backlog "Virements : petits durcissements" (2) and (3) ----


def test_a_transfer_cannot_be_split(session):
    """Splitting is refused on a transfer, pending or linked, as assign_transfer refuses the reverse."""
    from backend.schemas import TransactionSplitCreate, TransactionSplitsUpdate
    from backend.services import transactions_service
    from backend.services.errors import ValidationError

    source = _account(session, "Courant")
    target = _account(session, "Livret")
    category = _category(session)
    pending = _tx(session, source, -100.0, "VIR LIVRET")
    transfer_matcher.assign_transfer(session, pending.id, target)
    session.commit()
    assert _reload(session, pending).is_transfer

    body = TransactionSplitsUpdate(splits=[
        TransactionSplitCreate(category_id=category, amount=-60.0),
        TransactionSplitCreate(category_id=category, amount=-40.0),
    ])
    with pytest.raises(ValidationError):
        transactions_service.set_splits(session, pending.id, body)
    assert not _reload(session, pending).is_split


def test_transfer_rule_toward_its_own_scope_account_is_refused(session):
    from backend.services.errors import ValidationError

    account = _account(session, "Courant")
    with pytest.raises(ValidationError):
        _rule(session, "VIR", transfer_account_id=account, scope_account_id=account)
