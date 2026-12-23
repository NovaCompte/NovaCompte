"""Accounts excluded from the uncategorized totals, per-account counts and the uncategorized filter."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import (
    create_db_engine,
    get_db_session,
    migrate_accounts_exclude_from_uncategorized,
)
from backend.main import app
from backend.models import Account, Category, Transaction
from backend.services import month_status, summary
from backend.services.checks import check_data
from tests.security_helpers import TEST_KEY


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _account(session: Session, name: str, excluded: bool = False) -> Account:
    account = Account(
        name=name, type="courant", opening_date=date(2024, 1, 1), exclude_from_uncategorized=excluded
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _tx(session: Session, account: Account, day: date = date(2026, 11, 3), **fields) -> Transaction:
    transaction = Transaction(account_id=account.id, date=day, amount=-10.0, raw_payee="X", payee="X", **fields)
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


@pytest.fixture
def two_accounts(session: Session):
    """A personal account with 2 uncategorized lines and an excluded joint account with 3."""
    category = Category(name="Courses", kind="depense")
    session.add(category)
    session.commit()
    personal = _account(session, "Perso")
    joint = _account(session, "Commun", excluded=True)
    _tx(session, personal)
    _tx(session, personal)
    _tx(session, personal, category_id=category.id)
    _tx(session, personal, is_transfer=True)
    _tx(session, personal, is_split=True)
    for _ in range(3):
        _tx(session, joint)
    return personal, joint


def test_summary_count_leaves_out_excluded_accounts(session: Session, two_accounts):
    assert summary.build_summary(session)["uncategorized_count"] == 2


def test_check_data_leaves_out_excluded_accounts(session: Session, two_accounts):
    personal, _ = two_accounts
    entries = check_data(session)["uncategorized_by_account"]
    assert entries == [{"account_id": personal.id, "account_name": "Perso", "count": 2}]


def test_month_status_count_leaves_out_excluded_accounts(session: Session, two_accounts):
    _, joint = two_accounts
    excluded = month_status.month_status(session, "2026-11")["warnings"]["uncategorized_count"]
    joint.exclude_from_uncategorized = False
    session.add(joint)
    session.commit()
    included = month_status.month_status(session, "2026-11")["warnings"]["uncategorized_count"]
    # month_status counts report lines, so the split without parts counts too: compare both runs.
    assert included - excluded == 3


def test_uncategorized_counts_route_lists_every_account(client: TestClient, session: Session, two_accounts):
    personal, joint = two_accounts
    empty = _account(session, "Vide")
    response = client.get("/accounts/uncategorized-counts")
    assert response.status_code == 200
    assert response.json() == [
        {"account_id": personal.id, "count": 2, "excluded": False},
        {"account_id": joint.id, "count": 3, "excluded": True},
        {"account_id": empty.id, "count": 0, "excluded": False},
    ]


def test_account_transactions_uncategorized_only_filter(client: TestClient, two_accounts):
    personal, _ = two_accounts
    response = client.get(f"/accounts/{personal.id}/transactions", params={"uncategorized_only": True})
    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "2"
    assert all(item["category_id"] is None and not item["is_split"] for item in response.json())


def test_flag_round_trips_through_the_api(client: TestClient):
    payload = {
        "name": "Commun",
        "type": "courant",
        "opening_date": "2024-01-01",
        "exclude_from_uncategorized": True,
    }
    created = client.post("/accounts", json=payload).json()
    assert created["exclude_from_uncategorized"] is True
    updated = client.put(f"/accounts/{created['id']}", json={**payload, "exclude_from_uncategorized": False}).json()
    assert updated["exclude_from_uncategorized"] is False


def test_migration_adds_column_defaulting_to_false(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE accounts (id INTEGER NOT NULL PRIMARY KEY, name VARCHAR NOT NULL)"
        )
        conn.exec_driver_sql("INSERT INTO accounts (id, name) VALUES (1, 'Ancien')")
    migrate_accounts_exclude_from_uncategorized(engine)
    migrate_accounts_exclude_from_uncategorized(engine)  # idempotent
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT exclude_from_uncategorized FROM accounts").fetchall()
    assert rows == [(0,)]
    engine.dispose()
