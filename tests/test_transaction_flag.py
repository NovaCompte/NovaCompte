"""The "!" flag of an operation: a reminder to come back to a doubtful line, with a short note.

Covers the startup migration, the service, the REST route and filters, and the MCP tool.
"""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

import backend.database as db_module
from backend.database import get_db_session, migrate_transactions_flag
from backend.main import app
from backend.models import Account, Transaction
from backend.services import search, transactions_service
from backend.services.errors import NotFoundError, ValidationError
from tests.test_mcp_tools_write import add, call, fails, make_account, ok, reload


@pytest.fixture
def engine(tmp_path: Path):
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'flag.db'}", connect_args={"check_same_thread": False}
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
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _account(session: Session) -> Account:
    account = Account(name="Courant", type="courant", opening_date=date(2026, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _txn(session: Session, account: Account, payee: str = "PAYPAL", **extra) -> Transaction:
    transaction = Transaction(
        account_id=account.id, date=date(2026, 11, 2), amount=-2.99, raw_payee=payee, payee=payee, **extra
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


# ---- migration ----


def test_migration_adds_flag_columns_to_an_old_table(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE transactions (id INTEGER PRIMARY KEY, account_id INTEGER, date DATE, "
            "amount FLOAT, raw_payee VARCHAR, payee VARCHAR)"
        )
        conn.exec_driver_sql(
            "INSERT INTO transactions (account_id, date, amount, raw_payee, payee) VALUES (1, '2026-01-01', -1, 'A', 'A')"
        )

    migrate_transactions_flag(engine)
    migrate_transactions_flag(engine)  # second run: nothing to do, no error

    with engine.connect() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(transactions)")}
        flagged = conn.exec_driver_sql("SELECT flagged, flag_note FROM transactions").one()
    assert {"flagged", "flag_note"} <= columns
    assert tuple(flagged) == (0, None)


def test_migration_skips_a_missing_table(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    migrate_transactions_flag(engine)  # create_all() will create the table with the columns


# ---- service ----


def test_set_flag_with_note_then_clear_it(session: Session):
    transaction = _txn(session, _account(session))

    flagged = transactions_service.set_flag(session, transaction.id, True, "  achat de ma fille ?  ")
    assert flagged.flagged is True
    assert flagged.flag_note == "achat de ma fille ?"

    cleared = transactions_service.set_flag(session, transaction.id, False, "ignored")
    assert cleared.flagged is False
    # Unflagging drops the note: a note only makes sense on a flagged line.
    assert cleared.flag_note is None


def test_blank_note_is_stored_as_none(session: Session):
    transaction = _txn(session, _account(session))
    assert transactions_service.set_flag(session, transaction.id, True, "   ").flag_note is None


def test_note_too_long_is_refused(session: Session):
    transaction = _txn(session, _account(session))
    with pytest.raises(ValidationError):
        transactions_service.set_flag(session, transaction.id, True, "x" * 201)


def test_flag_unknown_transaction(session: Session):
    with pytest.raises(NotFoundError):
        transactions_service.set_flag(session, 999, True, None)


def test_flag_does_not_touch_the_rest_of_the_line(session: Session):
    account = _account(session)
    transaction = _txn(session, account, memo="Apple service")
    transactions_service.set_flag(session, transaction.id, True, None)
    saved = session.get(Transaction, transaction.id)
    assert (saved.amount, saved.payee, saved.memo, saved.category_id) == (-2.99, "PAYPAL", "Apple service", None)


def test_search_filters_flagged_and_returns_the_flag(session: Session):
    account = _account(session)
    kept = _txn(session, account, "PAYPAL")
    _txn(session, account, "CARREFOUR")
    transactions_service.set_flag(session, kept.id, True, "a verifier")

    result = search.search_transactions(session, flagged_only=True)

    assert [item["id"] for item in result["items"]] == [kept.id]
    assert result["items"][0]["flagged"] is True
    assert result["items"][0]["flag_note"] == "a verifier"


# ---- REST ----


def test_rest_flag_route_and_account_filter(client: TestClient, session: Session):
    account = _account(session)
    kept = _txn(session, account, "PAYPAL")
    _txn(session, account, "CARREFOUR")

    response = client.put(f"/transactions/{kept.id}/flag", json={"flagged": True, "note": "fille ?"})
    assert response.status_code == 200
    assert response.json()["flagged"] is True and response.json()["flag_note"] == "fille ?"

    listed = client.get(f"/accounts/{account.id}/transactions", params={"flagged_only": "true"})
    assert [row["id"] for row in listed.json()] == [kept.id]
    assert listed.headers["X-Total-Count"] == "1"

    searched = client.get("/transactions/search", params={"flagged_only": "true"}).json()
    assert [item["id"] for item in searched["items"]] == [kept.id]

    assert client.put("/transactions/999/flag", json={"flagged": True}).status_code == 404


# ---- MCP ----


@pytest.fixture
def db():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as db_session:
        yield db_session


def test_mcp_flag_transaction(db):
    account = make_account(db)
    transaction = add(
        db,
        Transaction(account_id=account.id, date=date(2026, 11, 2), amount=-2.99, payee="PAYPAL", raw_payee="PAYPAL"),
    )

    result = ok("flag_transaction", {"transaction_id": transaction.id, "note": "achat inconnu"})
    assert result["flagged"] is True and result["flag_note"] == "achat inconnu"
    assert reload(db, Transaction, transaction.id).flagged is True

    result = ok("flag_transaction", {"transaction_id": transaction.id, "flagged": False})
    assert result["flagged"] is False
    assert reload(db, Transaction, transaction.id).flag_note is None

    assert "introuvable" in fails("flag_transaction", {"transaction_id": 99999}).lower()
