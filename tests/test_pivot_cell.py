from datetime import date
from pathlib import Path
from typing import Optional

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Transaction, TransactionSplit
from backend.schemas import PivotParams
from backend.services.pivot import PAYEE_ROW_LIMIT, pivot_cell, run_pivot
from tests.pivot_helpers import data_rows

TODAY = date(2026, 11, 14)


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, name: str = "Compte") -> Account:
    account = Account(
        name=name, type="courant", opening_balance=0.0, opening_date=date(2020, 1, 1)
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(session: Session, name: str, parent_id: Optional[int] = None) -> Category:
    category = Category(name=name, kind="depense", parent_id=parent_id)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _txn(
    session: Session,
    account_id: int,
    amount: float,
    on: date,
    *,
    category_id: Optional[int] = None,
    payee: str = "Payee",
    memo: Optional[str] = None,
) -> Transaction:
    transaction = Transaction(
        account_id=account_id,
        date=on,
        amount=amount,
        raw_payee="RAW",
        payee=payee,
        category_id=category_id,
        memo=memo,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _year(**kwargs) -> PivotParams:
    kwargs.setdefault("small_threshold_pct", 0)
    return PivotParams(
        period="custom", date_from=date(2025, 1, 1), date_to=date(2025, 12, 31), **kwargs
    )


def test_cell_root_includes_children(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    shop = _category(session, "Courses", parent_id=food.id)
    other = _category(session, "Loisirs")
    _txn(session, account.id, -10.0, date(2025, 3, 1), category_id=shop.id, payee="Shop")
    _txn(session, account.id, -5.0, date(2025, 3, 2), category_id=food.id, payee="Direct")
    _txn(session, account.id, -99.0, date(2025, 3, 3), category_id=other.id)

    root = pivot_cell(session, _year(), f"cat:{food.id}", None, today=TODAY)
    child = pivot_cell(session, _year(), f"cat:{shop.id}", None, today=TODAY)
    direct = pivot_cell(session, _year(), f"cat:{food.id}:direct", None, today=TODAY)

    assert [item["payee"] for item in root["items"]] == ["Direct", "Shop"]
    assert root["total"] == -15.0
    assert [item["payee"] for item in child["items"]] == ["Shop"]
    assert [item["payee"] for item in direct["items"]] == ["Direct"]
    assert root["items"][1]["category_path"] == "Alimentation > Courses"
    assert root["items"][0]["category_path"] == "Alimentation"


def test_cell_total_matches_pivot_value(session):
    account = _account(session)
    categories = [_category(session, name) for name in ("Alimentation", "Loisirs", "Sante")]
    amount = 1.0
    for category in categories:
        for month in (1, 2, 3):
            for day in (5, 20):
                amount += 1.37
                _txn(
                    session,
                    account.id,
                    -amount,
                    date(2025, month, day),
                    category_id=category.id,
                )
    _txn(session, account.id, -3.33, date(2025, 2, 2))
    params = _year(columns="month")

    result = run_pivot(session, params, today=TODAY)

    checked = 0
    for row in data_rows(result):
        for column_key, value in row["values"].items():
            if value == 0.0:
                continue
            cell = pivot_cell(session, params, row["key"], column_key, today=TODAY)
            assert cell["total"] == value
            assert round(sum(item["amount"] for item in cell["items"]), 2) == value
            checked += 1
    assert checked == 10


def test_cell_split_part_shows_part_amount(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    fun = _category(session, "Loisirs")
    transaction = _txn(session, account.id, -100.0, date(2025, 3, 10), payee="Market")
    transaction.is_split = True
    session.add(transaction)
    session.add_all(
        [
            TransactionSplit(
                transaction_id=transaction.id, category_id=food.id, amount=-70.0, memo="legumes"
            ),
            TransactionSplit(transaction_id=transaction.id, category_id=fun.id, amount=-30.0),
        ]
    )
    session.commit()

    cell = pivot_cell(session, _year(), f"cat:{food.id}", None, today=TODAY)

    assert cell["total"] == -70.0
    assert len(cell["items"]) == 1
    item = cell["items"][0]
    assert item["amount"] == -70.0
    assert item["transaction_id"] == transaction.id
    assert item["split_id"] is not None
    assert item["memo"] == "legumes"
    assert item["category_path"] == "Alimentation"


def test_cell_row_none_column_set(session):
    account = _account(session, "Courant")
    savings = _account(session, "Epargne")
    food = _category(session, "Alimentation")
    fun = _category(session, "Loisirs")
    _txn(session, account.id, -10.0, date(2025, 3, 1), category_id=food.id)
    _txn(session, account.id, -20.0, date(2025, 4, 1), category_id=fun.id)
    _txn(session, account.id, -30.0, date(2025, 3, 15), category_id=fun.id)
    _txn(session, savings.id, -40.0, date(2025, 3, 20))

    by_month = pivot_cell(session, _year(columns="month"), None, "2025-03", today=TODAY)
    by_account = pivot_cell(
        session, _year(columns="account"), None, f"acct:{savings.id}", today=TODAY
    )
    everything = pivot_cell(session, _year(), None, None, today=TODAY)

    assert [item["date"] for item in by_month["items"]] == [
        "2025-03-20",
        "2025-03-15",
        "2025-03-01",
    ]
    assert by_month["total"] == -80.0
    assert [item["account_name"] for item in by_account["items"]] == ["Epargne"]
    assert by_account["items"][0]["category_path"] is None
    assert everything["total"] == -100.0
    assert len(everything["items"]) == 4


def test_cell_same_date_orders_transaction_desc_then_split_asc(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    first = _txn(session, account.id, -1.0, date(2025, 3, 1), category_id=food.id)
    second = _txn(session, account.id, -10.0, date(2025, 3, 1))
    second.is_split = True
    session.add(second)
    session.add_all(
        [
            TransactionSplit(transaction_id=second.id, category_id=food.id, amount=-4.0),
            TransactionSplit(transaction_id=second.id, category_id=food.id, amount=-6.0),
        ]
    )
    session.commit()

    cell = pivot_cell(session, _year(), None, None, today=TODAY)

    assert [(i["transaction_id"], i["amount"]) for i in cell["items"]] == [
        (second.id, -4.0),
        (second.id, -6.0),
        (first.id, -1.0),
    ]


def test_cell_other_payees(session):
    account = _account(session)
    session.add_all(
        Transaction(
            account_id=account.id,
            date=date(2025, 3, 10),
            amount=-float(index),
            raw_payee="RAW",
            payee=f"Payee {index:03d}",
        )
        for index in range(1, 251)
    )
    session.commit()
    params = _year(rows="payee", columns="none")

    other = pivot_cell(session, params, "other", None, today=TODAY)
    kept = pivot_cell(session, params, "payee:PAYEE 250", None, today=TODAY)
    folded = pivot_cell(session, params, "payee:PAYEE 001", None, today=TODAY)
    row_other = {r["key"]: r for r in data_rows(run_pivot(session, params, today=TODAY))}["other"]

    assert len(other["items"]) == 250 - PAYEE_ROW_LIMIT
    assert {item["payee"] for item in other["items"]} == {f"Payee {i:03d}" for i in range(1, 51)}
    assert other["total"] == row_other["total"] == -sum(range(1, 51))
    assert [item["payee"] for item in kept["items"]] == ["Payee 250"]
    assert folded["items"] == []
    assert folded["total"] == 0.0
