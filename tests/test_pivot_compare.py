from datetime import date
from pathlib import Path
from typing import Optional

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Transaction
from backend.schemas import PivotParams
from backend.services.pivot import PAYEE_ROW_LIMIT, run_pivot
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


def _account(session: Session) -> Account:
    account = Account(
        name="Compte", type="courant", opening_balance=0.0, opening_date=date(2020, 1, 1)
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
) -> None:
    session.add(
        Transaction(
            account_id=account_id,
            date=on,
            amount=amount,
            raw_payee="RAW",
            payee=payee,
            category_id=category_id,
        )
    )
    session.commit()


def _year(compare: str = "previous_year", **kwargs) -> PivotParams:
    kwargs.setdefault("small_threshold_pct", 0)
    return PivotParams(
        period="custom",
        date_from=date(2025, 1, 1),
        date_to=date(2025, 12, 31),
        compare=compare,
        **kwargs,
    )


def _by_key(result: dict) -> dict:
    return {row["key"]: row for row in data_rows(result)}


def test_compare_previous_year_delta(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    _txn(session, account.id, -100.0, date(2025, 3, 10), category_id=food.id)
    _txn(session, account.id, -80.0, date(2024, 3, 10), category_id=food.id)

    result = run_pivot(session, _year(), today=TODAY)

    row = _by_key(result)[f"cat:{food.id}"]
    assert row["total"] == -100.0
    assert row["compare_total"] == -80.0
    assert row["delta"] == -20.0
    assert row["delta_pct"] == -25.0
    assert result["compare"] == {"start": "2024-01-01", "end": "2024-12-31", "grand_total": -80.0}
    assert result["grand_total"] == -100.0


def test_compare_zero_base_pct_none(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    _txn(session, account.id, -100.0, date(2025, 3, 10), category_id=food.id)

    row = _by_key(run_pivot(session, _year(), today=TODAY))[f"cat:{food.id}"]

    assert row["compare_total"] == 0.0
    assert row["delta"] == -100.0
    assert row["delta_pct"] is None


def test_compare_row_only_in_previous_period_added(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    gone = _category(session, "Voyage")
    _txn(session, account.id, -100.0, date(2025, 3, 10), category_id=food.id)
    _txn(session, account.id, -40.0, date(2024, 3, 10), category_id=gone.id)
    _txn(session, account.id, -5.0, date(2024, 4, 10))

    result = run_pivot(session, _year(), today=TODAY)

    assert [row["key"] for row in data_rows(result)] == [f"cat:{food.id}", f"cat:{gone.id}", "uncat"]
    row = _by_key(result)[f"cat:{gone.id}"]
    assert row["total"] == 0.0
    assert row["count"] == 0
    assert row["compare_total"] == -40.0
    assert row["delta"] == 40.0
    assert row["delta_pct"] == 100.0
    assert set(row["values"].values()) == {0.0}
    assert len(row["values"]) == 12
    assert result["grand_total"] == -100.0
    assert result["compare"]["grand_total"] == -45.0


def test_compare_tree_adds_missing_root_and_child(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    shop = _category(session, "Courses", parent_id=food.id)
    travel = _category(session, "Voyage")
    trip = _category(session, "Train", parent_id=travel.id)
    _txn(session, account.id, -100.0, date(2025, 3, 10), category_id=shop.id)
    _txn(session, account.id, -30.0, date(2024, 3, 10), category_id=trip.id)

    result = run_pivot(session, _year(), today=TODAY)

    assert [(r["key"], r["level"], r["parent_key"]) for r in data_rows(result)] == [
        (f"cat:{food.id}", 0, None),
        (f"cat:{shop.id}", 1, f"cat:{food.id}"),
        (f"cat:{travel.id}", 0, None),
        (f"cat:{trip.id}", 1, f"cat:{travel.id}"),
    ]
    rows = _by_key(result)
    assert rows[f"cat:{travel.id}"]["compare_total"] == -30.0
    assert rows[f"cat:{trip.id}"]["compare_total"] == -30.0
    assert rows[f"cat:{food.id}"]["compare_total"] == 0.0


def test_compare_none_leaves_fields_null(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    _txn(session, account.id, -100.0, date(2025, 3, 10), category_id=food.id)
    _txn(session, account.id, -80.0, date(2024, 3, 10), category_id=food.id)

    result = run_pivot(session, _year(compare="none"), today=TODAY)

    row = _by_key(result)[f"cat:{food.id}"]
    assert result["compare"] is None
    assert (row["compare_total"], row["delta"], row["delta_pct"]) == (None, None, None)


def test_compare_previous_period_partial_month(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    _txn(session, account.id, -50.0, date(2026, 11, 5), category_id=food.id)
    _txn(session, account.id, -20.0, date(2026, 10, 14), category_id=food.id)
    _txn(session, account.id, -900.0, date(2026, 10, 15), category_id=food.id)

    result = run_pivot(
        session, PivotParams(period="current_month", compare="previous_period"), today=TODAY
    )

    assert (result["start"], result["end"]) == ("2026-11-01", "2026-11-14")
    assert result["compare"] == {"start": "2026-10-01", "end": "2026-10-14", "grand_total": -20.0}
    assert _by_key(result)[f"cat:{food.id}"]["compare_total"] == -20.0


def test_compare_applies_same_filters_to_both_periods(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    other = _category(session, "Loisirs")
    _txn(session, account.id, -100.0, date(2025, 3, 10), category_id=food.id)
    _txn(session, account.id, -80.0, date(2024, 3, 10), category_id=food.id)
    _txn(session, account.id, -60.0, date(2024, 3, 11), category_id=other.id)

    result = run_pivot(session, _year(category_ids=[food.id]), today=TODAY)

    assert [row["key"] for row in data_rows(result)] == [f"cat:{food.id}"]
    assert result["compare"]["grand_total"] == -80.0


def test_compare_payee_overflow_decided_on_main_period(session):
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
    session.add_all(
        Transaction(
            account_id=account.id,
            date=date(2024, 3, 10),
            amount=-1000.0,
            raw_payee="RAW",
            payee=name,
        )
        for name in ("Payee 250", "Payee 001", "Brand New")
    )
    session.commit()

    result = _by_key(run_pivot(session, _year(rows="payee"), today=TODAY))

    assert len(result) == PAYEE_ROW_LIMIT + 1
    assert result["payee:PAYEE 250"]["compare_total"] == -1000.0
    assert "payee:PAYEE 001" not in result
    assert "payee:BRAND NEW" not in result
    assert result["other"]["total"] == -sum(range(1, 51))
    assert result["other"]["compare_total"] == -2000.0


def test_compare_payee_only_in_previous_period_fills_free_slots(session):
    account = _account(session)
    _txn(session, account.id, -10.0, date(2025, 3, 10), payee="Alpha")
    _txn(session, account.id, -7.0, date(2024, 3, 10), payee="Beta")

    result = run_pivot(session, _year(rows="payee"), today=TODAY)

    assert [row["key"] for row in data_rows(result)] == ["payee:ALPHA", "payee:BETA"]
    assert _by_key(result)["payee:BETA"]["compare_total"] == -7.0
