"""Filters behind the Summary alerts: pending transfers, and uncategorized lines as the alert counts them."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Transaction
from backend.services import search, uncategorized


@pytest.fixture
def engine(tmp_path: Path):
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'filters.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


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


def _account(session: Session, name: str, **extra) -> Account:
    account = Account(name=name, type="courant", opening_date=date(2026, 1, 1), **extra)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _txn(session: Session, account: Account, payee: str, **extra) -> Transaction:
    transaction = Transaction(
        account_id=account.id, date=date(2026, 3, 1), amount=-10.0, raw_payee=payee, payee=payee, **extra
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _pending_and_linked(session: Session):
    courant = _account(session, "Courant")
    livret = _account(session, "Livret")
    pending = _txn(session, courant, "VIR ATTENTE", is_transfer=True, transfer_target_account_id=livret.id)
    left = _txn(session, courant, "VIR LIE", is_transfer=True)
    right = _txn(session, livret, "VIR LIE", is_transfer=True, linked_transaction_id=left.id)
    left.linked_transaction_id = right.id
    session.add(left)
    session.commit()
    _txn(session, courant, "ORDINAIRE")
    return courant, pending


def test_search_pending_only_keeps_transfers_waiting_for_their_other_side(session):
    _, pending = _pending_and_linked(session)

    result = search.search_transactions(session, pending_only=True)

    assert [item["id"] for item in result["items"]] == [pending.id]


def test_rest_pending_only_on_account_list_and_search(client, session):
    courant, pending = _pending_and_linked(session)

    listed = client.get(f"/accounts/{courant.id}/transactions", params={"pending_only": "true"})
    assert [row["id"] for row in listed.json()] == [pending.id]
    searched = client.get("/transactions/search", params={"pending_only": "true"}).json()
    assert [item["id"] for item in searched["items"]] == [pending.id]


def test_search_skip_excluded_accounts_matches_the_summary_count(session, client):
    kept_account = _account(session, "Courant")
    excluded_account = _account(session, "Joint", exclude_from_uncategorized=True)
    kept = _txn(session, kept_account, "A CLASSER")
    _txn(session, excluded_account, "A CLASSER AILLEURS")

    plain = search.search_transactions(session, uncategorized_only=True)
    counted = search.search_transactions(session, uncategorized_only=True, skip_excluded_accounts=True)

    assert plain["total"] == 2
    assert [item["id"] for item in counted["items"]] == [kept.id]
    assert counted["total"] == uncategorized.counted_total(session)
    rest = client.get(
        "/transactions/search", params={"uncategorized_only": "true", "skip_excluded_accounts": "true"}
    ).json()
    assert rest["total"] == 1
