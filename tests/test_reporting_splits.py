from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Transaction, TransactionSplit
from backend.schemas import ReportParams
from backend.services import reporting, summary


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session) -> Account:
    account = Account(name="Compte", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(session: Session, name: str) -> Category:
    category = Category(name=name, kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _split_txn(session: Session, account_id: int, amount: float, parts: list[tuple]) -> Transaction:
    transaction = Transaction(
        account_id=account_id, date=date.today(), amount=amount, raw_payee="X", payee="X", is_split=True,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    for category_id, part_amount in parts:
        session.add(TransactionSplit(transaction_id=transaction.id, category_id=category_id, amount=part_amount))
    session.commit()
    return transaction


def _params(group_by: str) -> ReportParams:
    return ReportParams(period="current_month", scope="all", group_by=group_by)


def test_split_transaction_counted_per_part_category(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    home = _category(session, "Maison")
    _split_txn(session, account.id, -100.0, [(food.id, -60.0), (home.id, -40.0)])

    result = reporting.run_report(session, _params("category"))

    rows = {row["label"]: row for row in result["rows"]}
    assert rows["Alimentation"] == {"label": "Alimentation", "total": -60.0, "count": 1}
    assert rows["Maison"] == {"label": "Maison", "total": -40.0, "count": 1}


def test_split_with_null_part_category_goes_to_uncategorized(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    _split_txn(session, account.id, -100.0, [(food.id, -70.0), (None, -30.0)])

    result = reporting.run_report(session, _params("category"))

    rows = {row["label"]: row for row in result["rows"]}
    assert rows["(non catégorisé)"]["total"] == -30.0
    assert rows["(non catégorisé)"]["count"] == 1
    assert rows["Alimentation"]["total"] == -70.0


def test_split_total_equals_transaction_amount(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    home = _category(session, "Maison")
    _split_txn(session, account.id, -100.0, [(food.id, -60.0), (home.id, -40.0)])

    result = reporting.run_report(session, _params("category"))

    assert result["total"] == pytest.approx(-100.0)


def test_group_by_account_ignores_splits(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    home = _category(session, "Maison")
    _split_txn(session, account.id, -100.0, [(food.id, -60.0), (home.id, -40.0)])

    result = reporting.run_report(session, _params("account"))

    assert result["rows"] == [{"label": "Compte", "total": -100.0, "count": 1}]


def test_split_without_split_rows_falls_back_to_transaction_category(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    transaction = Transaction(
        account_id=account.id, date=date.today(), amount=-25.0, raw_payee="X", payee="X",
        category_id=food.id, is_split=True,
    )
    session.add(transaction)
    session.commit()

    result = reporting.run_report(session, _params("category"))

    assert result["rows"] == [{"label": "Alimentation", "total": -25.0, "count": 1}]


def test_summary_top_categories_uses_split_parts(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    home = _category(session, "Maison")
    _split_txn(session, account.id, -100.0, [(food.id, -60.0), (home.id, -40.0)])

    result = summary.build_summary(session)

    top = {row["label"]: row["total"] for row in result["top_categories"]}
    assert top == {"Alimentation": -60.0, "Maison": -40.0}
