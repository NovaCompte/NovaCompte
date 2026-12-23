from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Transaction
from backend.services.balances import compute_account_balance


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def test_balance_is_opening_balance_when_no_transactions(session: Session):
    account = Account(name="Compte", type="courant", opening_balance=100.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)

    assert compute_account_balance(session, account) == 100.0


def test_balance_adds_signed_transaction_amounts(session: Session):
    account = Account(name="Compte", type="courant", opening_balance=100.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(Transaction(account_id=account.id, date=date(2024, 1, 5), amount=-30.0, raw_payee="X", payee="X"))
    session.add(Transaction(account_id=account.id, date=date(2024, 1, 6), amount=50.0, raw_payee="Y", payee="Y"))
    session.commit()

    assert compute_account_balance(session, account) == 120.0
