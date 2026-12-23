"""Split parts without a valid category: refused on write, fixed at startup, reported by check_data."""

from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.database import create_db_engine, init_db
from backend.models import Account, Category, Transaction, TransactionSplit
from backend.schemas import TransactionSplitCreate, TransactionSplitsUpdate
from backend.services.checks import check_data
from backend.services.errors import ValidationError
from backend.services.transactions_service import set_splits
from tests.security_helpers import TEST_KEY


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _split_transaction(session: Session) -> tuple[Transaction, Category]:
    account = Account(name="A", type="courant", currency="EUR", opening_balance=0.0, opening_date=date(2026, 1, 1))
    category = Category(name="Courses", kind="depense")
    session.add(account)
    session.add(category)
    session.commit()
    transaction = Transaction(account_id=account.id, date=date(2026, 2, 1), amount=-30.0, raw_payee="X", payee="X")
    session.add(transaction)
    session.commit()
    return transaction, category


def test_set_splits_refuses_an_unknown_category(session):
    transaction, category = _split_transaction(session)
    payload = TransactionSplitsUpdate(
        splits=[
            TransactionSplitCreate(category_id=category.id, amount=-10.0),
            TransactionSplitCreate(category_id=0, amount=-20.0),
        ]
    )
    with pytest.raises(ValidationError):
        set_splits(session, transaction.id, payload)
    assert session.query(TransactionSplit).count() == 0


def test_check_data_reports_parts_without_category(session):
    transaction, category = _split_transaction(session)
    transaction.is_split = True
    session.add(transaction)
    session.add(TransactionSplit(transaction_id=transaction.id, category_id=category.id, amount=-10.0))
    session.add(TransactionSplit(transaction_id=transaction.id, category_id=None, amount=-15.0))
    session.add(TransactionSplit(transaction_id=transaction.id, category_id=999, amount=-5.0))
    session.commit()

    parts = check_data(session)["split_parts_without_category"]

    assert [(p["transaction_id"], p["amount"], p["category_id"]) for p in parts] == [
        (transaction.id, -15.0, None),
        (transaction.id, -5.0, 999),
    ]


def test_startup_turns_category_zero_into_no_category(tmp_path: Path):
    engine = create_db_engine(tmp_path / "base.db", TEST_KEY)
    init_db(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO transaction_splits (transaction_id, category_id, amount) VALUES (1, 0, -5.0)")
        conn.exec_driver_sql("INSERT INTO transaction_splits (transaction_id, category_id, amount) VALUES (1, 7, -5.0)")

    init_db(engine)

    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT category_id FROM transaction_splits ORDER BY id").fetchall()
    assert [row[0] for row in rows] == [None, 7]
