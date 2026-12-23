"""Pivot report: filters and groupings on the account type and availability."""

from datetime import date
from pathlib import Path
from typing import Optional

import pytest
from pydantic import ValidationError
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Person, Transaction
from backend.schemas import PivotParams
from backend.services.pivot import filtered_lines, pivot_cell, run_pivot
from backend.services.sankey import run_sankey
from tests.pivot_helpers import data_rows

START = date(2024, 3, 1)
END = date(2024, 3, 31)
DAY = date(2024, 3, 10)
TODAY = date(2024, 3, 20)


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _account(
    session: Session,
    name: str,
    account_type: str,
    availability: Optional[str],
    *,
    person_id: Optional[int] = None,
) -> Account:
    """An open account of the given type and availability."""
    account = Account(
        name=name,
        type=account_type,
        availability=availability,
        opening_balance=0.0,
        opening_date=date(2024, 1, 1),
        person_id=person_id,
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _txn(session: Session, account_id: int, amount: float) -> Transaction:
    """One uncategorized operation of the account on DAY."""
    transaction = Transaction(
        account_id=account_id, date=DAY, amount=amount, raw_payee="RAW", payee="Payee"
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


@pytest.fixture
def book(session: Session) -> dict:
    """Four accounts, one opération each: current, savings, locked savings, undocumented cash."""
    current = _account(session, "Courant", "courant", "daily")
    livret = _account(session, "Livret", "epargne", "immediate")
    pel = _account(session, "PEL", "epargne", "locked")
    cash = _account(session, "Caisse", "especes", None)
    return {
        "current": _txn(session, current.id, -10.0),
        "livret": _txn(session, livret.id, 20.0),
        "pel": _txn(session, pel.id, 30.0),
        "cash": _txn(session, cash.id, -40.0),
        "accounts": {"current": current, "livret": livret, "pel": pel, "cash": cash},
    }


def _ids(lines) -> set[int]:
    return {line.transaction_id for line in lines}


def test_filter_on_account_type(session, book):
    lines = filtered_lines(session, PivotParams(account_types=["epargne"]), START, END)

    assert _ids(lines) == {book["livret"].id, book["pel"].id}


def test_filter_on_account_type_ignores_case(session, book):
    pea = _account(session, "PEA", "PEA", "invested")
    in_pea = _txn(session, pea.id, 5.0)

    lines = filtered_lines(session, PivotParams(account_types=["pea", "ESPECES"]), START, END)

    assert _ids(lines) == {in_pea.id, book["cash"].id}


def test_filter_on_availability(session, book):
    lines = filtered_lines(session, PivotParams(availabilities=["immediate", "daily"]), START, END)

    assert _ids(lines) == {book["current"].id, book["livret"].id}


def test_filter_on_availability_none_keeps_undocumented_accounts(session, book):
    lines = filtered_lines(session, PivotParams(availabilities=["none", "locked"]), START, END)

    assert _ids(lines) == {book["cash"].id, book["pel"].id}


def test_type_and_availability_filters_intersect_with_the_other_account_filters(session, book):
    alice = Person(name="Alice")
    session.add(alice)
    session.commit()
    hers = _account(session, "Livret Alice", "epargne", "immediate", person_id=alice.id)
    in_hers = _txn(session, hers.id, 7.0)

    by_type_and_availability = filtered_lines(
        session, PivotParams(account_types=["epargne"], availabilities=["immediate"]), START, END
    )
    by_person = filtered_lines(
        session, PivotParams(account_types=["epargne"], person_ids=[alice.id]), START, END
    )
    by_account = filtered_lines(
        session,
        PivotParams(availabilities=["locked"], account_ids=[book["accounts"]["livret"].id]),
        START,
        END,
    )

    assert _ids(by_type_and_availability) == {book["livret"].id, in_hers.id}
    assert _ids(by_person) == {in_hers.id}
    assert by_account == []


def test_empty_lists_match_no_account(session, book):
    assert filtered_lines(session, PivotParams(account_types=[]), START, END) == []
    assert filtered_lines(session, PivotParams(availabilities=[]), START, END) == []


def test_unknown_availability_is_rejected():
    with pytest.raises(ValidationError):
        PivotParams(availabilities=["sometimes"])


def test_rows_by_account_type(session, book):
    pea = _account(session, "PEA", "PEA", "invested")
    _txn(session, pea.id, 5.0)

    result = run_pivot(
        session,
        PivotParams(period="custom", date_from=START, date_to=END, rows="account_type",
                    columns="none", small_threshold_pct=0),
        today=TODAY,
    )

    rows = {row["key"]: (row["label"], row["total"]) for row in data_rows(result)}
    assert rows == {
        "type:courant": ("Courant", -10.0),
        "type:epargne": ("Livret / épargne disponible", 50.0),
        "type:especes": ("Espèces", -40.0),
        # PEA is a known type since I-097: it gets its label whatever the case typed.
        "type:pea": ("PEA", 5.0),
    }


def test_rows_by_availability(session, book):
    result = run_pivot(
        session,
        PivotParams(period="custom", date_from=START, date_to=END, rows="availability",
                    columns="none", small_threshold_pct=0),
        today=TODAY,
    )

    rows = {row["key"]: (row["label"], row["total"]) for row in data_rows(result)}
    assert rows == {
        "avail:daily": ("Compte courant", -10.0),
        "avail:immediate": ("Épargne disponible", 20.0),
        "avail:locked": ("Épargne bloquée", 30.0),
        "avail:none": ("Non renseigné", -40.0),
    }


def test_columns_by_availability_follow_the_order_of_the_accounts_form(session, book):
    result = run_pivot(
        session,
        PivotParams(period="custom", date_from=START, date_to=END, rows="account_type",
                    columns="availability", small_threshold_pct=0),
        today=TODAY,
    )

    assert [column["key"] for column in result["columns"]] == [
        "avail:daily", "avail:immediate", "avail:locked", "avail:none",
    ]
    assert [column["label"] for column in result["columns"]] == [
        "Compte courant", "Épargne disponible", "Épargne bloquée", "Non renseigné",
    ]
    savings = next(row for row in data_rows(result) if row["key"] == "type:epargne")
    assert savings["values"]["avail:immediate"] == 20.0
    assert savings["values"]["avail:locked"] == 30.0
    assert savings["values"]["avail:daily"] == 0.0


def test_columns_by_account_type(session, book):
    result = run_pivot(
        session,
        PivotParams(period="custom", date_from=START, date_to=END, rows="availability",
                    columns="account_type", small_threshold_pct=0),
        today=TODAY,
    )

    assert [(column["key"], column["label"]) for column in result["columns"]] == [
        ("type:courant", "Courant"), ("type:especes", "Espèces"), ("type:epargne", "Livret / épargne disponible"),
    ]
    assert result["column_totals"] == {"type:courant": -10.0, "type:epargne": 50.0, "type:especes": -40.0}


def test_cell_of_an_availability_row_and_type_column(session, book):
    params = PivotParams(period="custom", date_from=START, date_to=END, rows="availability",
                         columns="account_type", small_threshold_pct=0)

    detail = pivot_cell(session, params, "avail:locked", "type:epargne", today=TODAY)
    empty = pivot_cell(session, params, "avail:locked", "type:courant", today=TODAY)

    assert [item["transaction_id"] for item in detail["items"]] == [book["pel"].id]
    assert detail["total"] == 30.0
    assert empty["items"] == []


def test_sankey_follows_the_availability_filter(session, book):
    params = PivotParams(period="custom", date_from=START, date_to=END, availabilities=["none"])

    result = run_sankey(session, params, "expense", 1, today=TODAY)

    assert max(node["total"] for node in result["nodes"]) == 40.0
