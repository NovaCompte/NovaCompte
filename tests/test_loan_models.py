"""Loan and LoanInstallment tables, the loan columns of transactions and the debt availability."""
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import get_args

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.database import init_db
from backend.models import Account, Loan, LoanInstallment
from backend.schemas import AccountAvailability, AvailabilityFilter
from backend.services.net_worth import AVAILABILITY_LABELS
from backend.services.pivot import ACCOUNT_TYPE_LABELS


@pytest.fixture
def session(tmp_path: Path):
    """Plain session on a throwaway SQLite database with the current schema."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'loans.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def add(session: Session, obj):
    """Insert and return a refreshed row."""
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


def reload(session: Session, model, pk: int):
    """Read a row again from the database, bypassing the identity map."""
    session.expire_all()
    return session.get(model, pk)


def test_loan_and_installments_round_trip_decimals(session):
    account = add(session, Account(name="Pret piscine", type="credit", availability="debt",
                                   opening_balance=-14000.0, opening_date=date(2024, 10, 7)))
    loan = add(session, Loan(account_id=account.id, kind="consommation", principal=Decimal("14000"),
                             nominal_rate=Decimal("3.445"), first_due_date=date(2024, 11, 7),
                             term_months=48, installment=Decimal("312.64"), schedule_source="calcul"))
    row = add(session, LoanInstallment(loan_id=loan.id, number=1, due_date=date(2024, 11, 7),
                                       payment=Decimal("312.64"), principal=Decimal("272.45"),
                                       interest=Decimal("40.19"), insurance=Decimal("5.72"),
                                       remaining=Decimal("13727.55")))
    assert reload(session, Loan, loan.id).nominal_rate == Decimal("3.445")
    assert reload(session, Loan, loan.id).share == Decimal("1")
    assert reload(session, Loan, loan.id).insurance_monthly == Decimal("0")
    assert reload(session, LoanInstallment, row.id).remaining == Decimal("13727.55")


def test_a_credit_account_has_at_most_one_loan(session):
    account = add(session, Account(name="Pret", type="credit", availability="debt",
                                   opening_date=date(2025, 1, 1)))
    kwargs = dict(account_id=account.id, kind="autre", principal=Decimal("1000"),
                  nominal_rate=Decimal("0"), first_due_date=date(2025, 1, 5), term_months=10,
                  installment=Decimal("100"), schedule_source="calcul")
    add(session, Loan(**kwargs))
    with pytest.raises(Exception):
        add(session, Loan(**kwargs))


def test_migration_adds_loan_columns_to_an_old_transactions_table(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE transactions (id INTEGER PRIMARY KEY, account_id INTEGER, "
                             "date DATE, amount FLOAT)")
    init_db(engine)
    with engine.connect() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(transactions)").fetchall()}
    assert {"loan_part", "loan_installment_id", "category_before_link"} <= columns


def test_debt_is_an_accepted_availability():
    assert "debt" in get_args(AccountAvailability)
    assert "debt" in get_args(AvailabilityFilter)
    assert AVAILABILITY_LABELS["debt"] == "Dettes"
    assert ACCOUNT_TYPE_LABELS["credit"] == "Crédit"


def test_migration_adds_the_recalibration_columns_to_an_old_loans_table(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE loans (id INTEGER PRIMARY KEY, account_id INTEGER, kind VARCHAR, "
                             "term_months INTEGER)")
        conn.exec_driver_sql("INSERT INTO loans (id, account_id, kind, term_months) VALUES (1, 1, 'autre', 12)")
    init_db(engine)
    with engine.connect() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(loans)").fetchall()}
        kept = conn.exec_driver_sql("SELECT recalibrated_on, recalibrated_capital FROM loans").fetchall()
    assert {"recalibrated_on", "recalibrated_capital"} <= columns
    assert kept == [(None, None)]
