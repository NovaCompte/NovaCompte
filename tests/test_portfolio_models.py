"""Portfolio tables: exact decimals, migration of older databases, account flag."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import create_db_engine, get_db_session, init_db
from backend.main import app
from backend.models import Account, InstrumentPrice, PortfolioOperation, Transaction
from backend.services.balances import compute_all_balances
from tests.security_helpers import TEST_KEY


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _store_quantity(engine, quantity: Decimal) -> None:
    with Session(engine) as session:
        session.add(
            PortfolioOperation(
                account_id=1, instrument_id=1, date=date(2026, 9, 3), kind="buy",
                quantity=quantity, unit_price=Decimal("50"),
            )
        )
        session.commit()


def test_decimal_round_trip(engine):
    _store_quantity(engine, Decimal("12.3456"))
    with Session(engine) as session:
        reloaded = session.exec(select(PortfolioOperation)).one()
    assert reloaded.quantity == Decimal("12.3456")
    assert isinstance(reloaded.quantity, Decimal)
    assert reloaded.fees == Decimal("0")
    assert reloaded.cost is None


@pytest.mark.parametrize(
    "value, stored", [("0.0000001", "0.0000001"), ("1E+3", "1000"), ("12.3456", "12.3456")]
)
def test_decimal_is_stored_without_exponent(engine, value, stored):
    _store_quantity(engine, Decimal(value))
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT quantity FROM portfolio_operations").scalar() == stored


def test_one_price_per_instrument_and_day(engine):
    from sqlalchemy.exc import IntegrityError

    with Session(engine) as session:
        for price in ("10", "11"):
            session.add(InstrumentPrice(instrument_id=1, date=date(2026, 9, 3), price=Decimal(price)))
        with pytest.raises(IntegrityError):
            session.commit()


def test_old_base_gets_columns_twice_without_change(tmp_path: Path):
    """A base of the previous version keeps its figures; running the migrations again changes nothing."""
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    init_db(engine)
    with engine.begin() as conn:
        for table in ("portfolio_operations", "instrument_prices"):
            conn.exec_driver_sql(f"DROP TABLE {table}")
        conn.exec_driver_sql("DROP TABLE transactions")
        conn.exec_driver_sql("DROP TABLE instruments")
        conn.exec_driver_sql("ALTER TABLE accounts DROP COLUMN has_portfolio")
        # The transactions table of 2.1, without instrument_id.
        conn.exec_driver_sql(
            "CREATE TABLE transactions (id INTEGER NOT NULL PRIMARY KEY, account_id INTEGER NOT NULL, "
            "date DATE NOT NULL, amount FLOAT NOT NULL, raw_payee VARCHAR NOT NULL, payee VARCHAR NOT NULL, "
            "normalized_payee VARCHAR, memo VARCHAR, category_id INTEGER, category_source VARCHAR, "
            "is_split BOOLEAN NOT NULL, is_transfer BOOLEAN NOT NULL, linked_transaction_id INTEGER, "
            "transfer_target_name VARCHAR, transfer_target_account_id INTEGER, cleared_status VARCHAR, "
            "flagged BOOLEAN NOT NULL DEFAULT 0, flag_note VARCHAR, import_batch_id INTEGER, "
            "external_id VARCHAR, dedup_hash VARCHAR, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
        )
        conn.exec_driver_sql(
            "INSERT INTO accounts (id, name, type, currency, opening_balance, opening_date, is_closed, sort_order) "
            "VALUES (1, 'PEA', 'titres', 'EUR', 100.0, '2024-01-01', 0, 0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO transactions (id, account_id, date, amount, raw_payee, payee, is_split, is_transfer, "
            "created_at, updated_at) VALUES (1, 1, '2024-02-01', 50.0, 'X', 'X', 0, 0, "
            "'2024-02-01 00:00:00', '2024-02-01 00:00:00')"
        )

    init_db(engine)
    init_db(engine)

    with Session(engine) as session:
        assert session.get(Account, 1).has_portfolio is False
        assert session.get(Transaction, 1).instrument_id is None
        assert compute_all_balances(session) == {1: 150.0}
    engine.dispose()


def test_update_without_has_portfolio_keeps_it(engine):
    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override
    try:
        client = TestClient(app)
        payload = {"name": "PEA", "type": "titres", "opening_date": "2024-01-01"}
        created = client.post("/accounts", json={**payload, "has_portfolio": True}).json()
        assert created["has_portfolio"] is True
        updated = client.put(f"/accounts/{created['id']}", json=payload).json()
        assert updated["has_portfolio"] is True
    finally:
        app.dependency_overrides.clear()


def test_migration_adds_quoted_in_percent_to_an_old_instruments_table(tmp_path: Path):
    from sqlalchemy import inspect

    from backend.database import migrate_instruments_quoted_in_percent

    old = create_db_engine(tmp_path / "old.db", TEST_KEY)
    with old.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE instruments (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL, kind VARCHAR NOT NULL)")
        conn.exec_driver_sql("INSERT INTO instruments (id, name, kind) VALUES (1, 'Obligation', 'obligation')")
    migrate_instruments_quoted_in_percent(old)
    migrate_instruments_quoted_in_percent(old)
    assert "quoted_in_percent" in [column["name"] for column in inspect(old).get_columns("instruments")]
    with old.connect() as conn:
        assert conn.exec_driver_sql("SELECT quoted_in_percent FROM instruments").scalar() == 0
    old.dispose()
