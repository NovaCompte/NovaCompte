"""Freshness of the accounts: date of the last operation and of the last import (GET /accounts/freshness)."""

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, ImportBatch, Transaction
from backend.services import accounts_service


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
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _account(session: Session, name: str, closed: bool = False) -> Account:
    account = Account(name=name, type="courant", opening_date=date(2024, 1, 1), is_closed=closed)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _tx(session: Session, account: Account, day: date) -> None:
    session.add(Transaction(account_id=account.id, date=day, amount=-10.0, raw_payee="X", payee="X"))
    session.commit()


def _batch(session: Session, account: Account, when: datetime) -> None:
    session.add(ImportBatch(account_id=account.id, filename="f.ofx", format="OFX", imported_at=when))
    session.commit()


def test_freshness_gives_last_operation_and_last_import(session: Session):
    imported = _account(session, "Courant")
    _tx(session, imported, date(2026, 11, 3))
    _tx(session, imported, date(2026, 11, 28))
    _batch(session, imported, datetime(2026, 11, 1, 9, 0))
    _batch(session, imported, datetime(2026, 12, 2, 8, 30))
    manual = _account(session, "Livret")
    _tx(session, manual, date(2026, 6, 1))
    empty = _account(session, "Vide")

    result = {entry["account_id"]: entry for entry in accounts_service.list_freshness(session)}

    assert result[imported.id] == {
        "account_id": imported.id,
        "last_operation_date": date(2026, 11, 28),
        "last_import_at": datetime(2026, 12, 2, 8, 30),
    }
    assert result[manual.id]["last_operation_date"] == date(2026, 6, 1)
    assert result[manual.id]["last_import_at"] is None
    assert result[empty.id]["last_operation_date"] is None
    assert result[empty.id]["last_import_at"] is None


def test_freshness_ignores_future_operations(session: Session):
    """A scheduled operation dated after today must not make the account look up to date."""
    account = _account(session, "Courant")
    today = date.today()
    _tx(session, account, today - timedelta(days=12))
    _tx(session, account, today + timedelta(days=20))

    [entry] = accounts_service.list_freshness(session)

    assert entry["last_operation_date"] == today - timedelta(days=12)


def test_freshness_route_lists_every_account(client: TestClient, session: Session):
    open_account = _account(session, "Courant")
    closed = _account(session, "Ancien", closed=True)
    _tx(session, open_account, date(2026, 11, 28))
    _batch(session, open_account, datetime(2026, 12, 2, 8, 30))

    response = client.get("/accounts/freshness")

    assert response.status_code == 200
    assert response.json() == [
        {"account_id": open_account.id, "last_operation_date": "2026-11-28", "last_import_at": "2026-12-02T08:30:00"},
        {"account_id": closed.id, "last_operation_date": None, "last_import_at": None},
    ]
