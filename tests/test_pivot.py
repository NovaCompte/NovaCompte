from datetime import date
from pathlib import Path
from typing import Optional

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Person, Transaction, TransactionSplit
from backend.schemas import PivotParams
from backend.services.pivot import filtered_lines, run_pivot
from tests.pivot_helpers import data_rows

START = date(2024, 3, 1)
END = date(2024, 3, 31)
DAY = date(2024, 3, 10)


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _person(session: Session, name: str = "Alice") -> Person:
    person = Person(name=name)
    session.add(person)
    session.commit()
    session.refresh(person)
    return person


def _account(
    session: Session,
    name: str = "Compte",
    *,
    person_id: Optional[int] = None,
    is_closed: bool = False,
) -> Account:
    account = Account(
        name=name,
        type="courant",
        opening_balance=0.0,
        opening_date=date(2024, 1, 1),
        person_id=person_id,
        is_closed=is_closed,
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(
    session: Session, name: str, kind: str = "depense", parent_id: Optional[int] = None
) -> Category:
    category = Category(name=name, kind=kind, parent_id=parent_id)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _txn(
    session: Session,
    account_id: int,
    amount: float,
    *,
    category_id: Optional[int] = None,
    payee: str = "Payee",
    memo: Optional[str] = None,
    is_split: bool = False,
    on: date = DAY,
) -> Transaction:
    transaction = Transaction(
        account_id=account_id,
        date=on,
        amount=amount,
        raw_payee="RAW",
        payee=payee,
        category_id=category_id,
        memo=memo,
        is_split=is_split,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _split(session: Session, transaction_id: int, amount: float, category_id: Optional[int]):
    session.add(
        TransactionSplit(transaction_id=transaction_id, amount=amount, category_id=category_id)
    )
    session.commit()


def _ids(lines) -> set[int]:
    return {line.transaction_id for line in lines}


def test_filter_root_category_includes_children(session):
    account = _account(session)
    root = _category(session, "Maison")
    child = _category(session, "Energie", parent_id=root.id)
    grandchild = _category(session, "Gaz", parent_id=child.id)
    other = _category(session, "Loisirs")
    in_root = _txn(session, account.id, -1.0, category_id=root.id)
    in_child = _txn(session, account.id, -2.0, category_id=child.id)
    in_grandchild = _txn(session, account.id, -3.0, category_id=grandchild.id)
    _txn(session, account.id, -4.0, category_id=other.id)

    lines = filtered_lines(session, PivotParams(category_ids=[root.id]), START, END)

    assert _ids(lines) == {in_root.id, in_child.id, in_grandchild.id}


def test_filter_split_part_outside_category_excluded(session):
    account = _account(session)
    food = _category(session, "Courses")
    fun = _category(session, "Loisirs")
    parent = _txn(session, account.id, -30.0, is_split=True)
    _split(session, parent.id, -20.0, food.id)
    _split(session, parent.id, -10.0, fun.id)

    lines = filtered_lines(session, PivotParams(category_ids=[food.id]), START, END)

    assert [(line.transaction_id, line.amount) for line in lines] == [(parent.id, -20.0)]


def test_filter_zero_means_uncategorized(session):
    account = _account(session)
    food = _category(session, "Courses")
    categorized = _txn(session, account.id, -1.0, category_id=food.id)
    uncategorized = _txn(session, account.id, -2.0)

    only_zero = filtered_lines(session, PivotParams(category_ids=[0]), START, END)
    without_zero = filtered_lines(session, PivotParams(category_ids=[food.id]), START, END)
    both = filtered_lines(session, PivotParams(category_ids=[0, food.id]), START, END)

    assert _ids(only_zero) == {uncategorized.id}
    assert _ids(without_zero) == {categorized.id}
    assert _ids(both) == {categorized.id, uncategorized.id}


def test_exclude_category_after_include(session):
    account = _account(session)
    root = _category(session, "Maison")
    child = _category(session, "Energie", parent_id=root.id)
    in_root = _txn(session, account.id, -1.0, category_id=root.id)
    _txn(session, account.id, -2.0, category_id=child.id)

    lines = filtered_lines(
        session,
        PivotParams(category_ids=[root.id], exclude_category_ids=[child.id]),
        START,
        END,
    )

    assert _ids(lines) == {in_root.id}


def test_filter_person_and_account_intersect(session):
    alice = _person(session, "Alice")
    bob = _person(session, "Bob")
    alice_a = _account(session, "A1", person_id=alice.id)
    alice_b = _account(session, "A2", person_id=alice.id)
    bob_a = _account(session, "B1", person_id=bob.id)
    on_a = _txn(session, alice_a.id, -1.0)
    on_b = _txn(session, alice_b.id, -2.0)
    on_bob = _txn(session, bob_a.id, -3.0)

    by_person = filtered_lines(session, PivotParams(person_ids=[alice.id]), START, END)
    intersect = filtered_lines(
        session,
        PivotParams(person_ids=[alice.id], account_ids=[alice_a.id, bob_a.id]),
        START,
        END,
    )
    disjoint = filtered_lines(
        session,
        PivotParams(person_ids=[bob.id], account_ids=[alice_a.id]),
        START,
        END,
    )
    everything = filtered_lines(session, PivotParams(), START, END)

    assert _ids(by_person) == {on_a.id, on_b.id}
    assert _ids(intersect) == {on_a.id}
    assert disjoint == []
    assert _ids(everything) == {on_a.id, on_b.id, on_bob.id}


def test_filter_closed_accounts_excluded_when_asked(session):
    open_account = _account(session, "Ouvert")
    closed_account = _account(session, "Ferme", is_closed=True)
    on_open = _txn(session, open_account.id, -1.0)
    on_closed = _txn(session, closed_account.id, -2.0)

    kept = filtered_lines(session, PivotParams(), START, END)
    dropped = filtered_lines(session, PivotParams(include_closed_accounts=False), START, END)

    assert _ids(kept) == {on_open.id, on_closed.id}
    assert _ids(dropped) == {on_open.id}


def test_filter_direction_expense_keeps_refund_on_expense_category(session):
    account = _account(session)
    food = _category(session, "Courses", kind="depense")
    salary = _category(session, "Salaire", kind="revenu")
    expense = _txn(session, account.id, -10.0, category_id=food.id)
    refund = _txn(session, account.id, 5.0, category_id=food.id)
    income = _txn(session, account.id, 100.0, category_id=salary.id)
    bare_expense = _txn(session, account.id, -3.0)
    bare_income = _txn(session, account.id, 3.0)

    expenses = filtered_lines(session, PivotParams(direction="expense"), START, END)
    incomes = filtered_lines(session, PivotParams(direction="income"), START, END)
    everything = filtered_lines(session, PivotParams(direction="all"), START, END)

    assert _ids(expenses) == {expense.id, refund.id, bare_expense.id}
    assert _ids(incomes) == {income.id, bare_income.id}
    assert len(everything) == 5


def test_filter_text_ignores_accents(session):
    account = _account(session)
    in_memo = _txn(session, account.id, -1.0, memo="CAFÉ DU COIN")
    in_payee = _txn(session, account.id, -2.0, payee="Le Café")
    _txn(session, account.id, -3.0, memo="boulangerie")

    lines = filtered_lines(session, PivotParams(text="cafe"), START, END)

    assert _ids(lines) == {in_memo.id, in_payee.id}


def test_filter_amount_bounds_absolute(session):
    account = _account(session)
    low = _txn(session, account.id, -10.0)
    high = _txn(session, account.id, 20.0)
    _txn(session, account.id, -9.99)
    _txn(session, account.id, 20.01)

    lines = filtered_lines(session, PivotParams(amount_min=10, amount_max=20), START, END)

    assert _ids(lines) == {low.id, high.id}


def test_filter_respects_dates_and_transfers(session):
    account = _account(session)
    inside = _txn(session, account.id, -1.0)
    transfer = _txn(session, account.id, -2.0)
    transfer.is_transfer = True
    session.add(transfer)
    session.commit()

    default = filtered_lines(session, PivotParams(), START, END)
    with_transfers = filtered_lines(session, PivotParams(exclude_transfers=False), START, END)
    outside = filtered_lines(session, PivotParams(), date(2024, 4, 1), date(2024, 4, 30))

    assert _ids(default) == {inside.id}
    assert _ids(with_transfers) == {inside.id, transfer.id}
    assert outside == []


TODAY = date(2026, 6, 30)


def _custom(start: date, end: date, **kwargs) -> PivotParams:
    kwargs.setdefault("small_threshold_pct", 0)
    return PivotParams(period="custom", date_from=start, date_to=end, **kwargs)


def _by_key(result: dict) -> dict:
    return {row["key"]: row for row in data_rows(result)}


def test_pivot_category_tree_subtotals(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    shop = _category(session, "Courses", parent_id=food.id)
    restaurant = _category(session, "Restaurant", parent_id=food.id)
    _txn(session, account.id, -50.0, category_id=shop.id, on=date(2026, 1, 10))
    _txn(session, account.id, -30.0, category_id=restaurant.id, on=date(2026, 2, 10))

    result = run_pivot(session, _custom(date(2026, 1, 1), date(2026, 2, 28)), today=TODAY)

    assert [(r["key"], r["level"], r["parent_key"]) for r in data_rows(result)] == [
        (f"cat:{food.id}", 0, None),
        (f"cat:{shop.id}", 1, f"cat:{food.id}"),
        (f"cat:{restaurant.id}", 1, f"cat:{food.id}"),
    ]
    rows = _by_key(result)
    assert rows[f"cat:{food.id}"]["total"] == -80.0
    assert rows[f"cat:{food.id}"]["label"] == "Alimentation"
    assert rows[f"cat:{food.id}"]["values"] == {"2026-01": -50.0, "2026-02": -30.0}
    assert rows[f"cat:{shop.id}"]["total"] == -50.0
    assert rows[f"cat:{restaurant.id}"]["total"] == -30.0
    assert rows[f"cat:{food.id}"]["count"] == 2
    assert result["grand_total"] == -80.0
    assert result["grand_count"] == 2
    assert result["start"] == "2026-01-01"
    assert result["end"] == "2026-02-28"
    assert result["compare"] is None
    assert rows[f"cat:{food.id}"]["compare_total"] is None
    assert rows[f"cat:{food.id}"]["delta"] is None
    assert rows[f"cat:{food.id}"]["delta_pct"] is None


def test_pivot_direct_on_root_child_row(session):
    account = _account(session)
    home = _category(session, "Maison")
    energy = _category(session, "Energie", parent_id=home.id)
    leisure = _category(session, "Loisirs")
    _txn(session, account.id, -10.0, category_id=home.id)
    _txn(session, account.id, -5.0, category_id=energy.id)
    _txn(session, account.id, -7.0, category_id=leisure.id)

    result = run_pivot(session, _custom(START, END), today=TODAY)
    rows = _by_key(result)

    direct = rows[f"cat:{home.id}:direct"]
    assert direct["label"] == "(directement sur Maison)"
    assert direct["level"] == 1
    assert direct["parent_key"] == f"cat:{home.id}"
    assert direct["total"] == -10.0
    assert rows[f"cat:{home.id}"]["total"] == -15.0
    # A root without children never gets a direct row.
    assert f"cat:{leisure.id}:direct" not in rows
    assert rows[f"cat:{leisure.id}"]["level"] == 0
    # Root then its children (by abs total), then the next root.
    assert [r["key"] for r in data_rows(result)] == [
        f"cat:{home.id}",
        f"cat:{home.id}:direct",
        f"cat:{energy.id}",
        f"cat:{leisure.id}",
    ]


def test_pivot_direct_row_absent_without_amounts(session):
    account = _account(session)
    home = _category(session, "Maison")
    energy = _category(session, "Energie", parent_id=home.id)
    _txn(session, account.id, -5.0, category_id=energy.id)

    result = run_pivot(session, _custom(START, END), today=TODAY)

    assert [r["key"] for r in data_rows(result)] == [f"cat:{home.id}", f"cat:{energy.id}"]


def test_pivot_tree_orders_by_abs_total_with_fallback_rows_last(session):
    account = _account(session)
    small = _category(session, "Petit")
    big = _category(session, "Gros")
    _txn(session, account.id, -1.0, category_id=small.id)
    _txn(session, account.id, 100.0, category_id=big.id)
    _txn(session, account.id, -500.0)
    _txn(session, account.id, -400.0, category_id=9999)

    result = run_pivot(session, _custom(START, END), today=TODAY)

    assert [r["key"] for r in data_rows(result)] == [
        f"cat:{big.id}",
        f"cat:{small.id}",
        "uncat",
        "unknown",
    ]


def test_pivot_empty_months_present(session):
    account = _account(session)
    _txn(session, account.id, -10.0, on=date(2026, 1, 15))
    _txn(session, account.id, -20.0, on=date(2026, 4, 15))

    result = run_pivot(session, _custom(date(2026, 1, 1), date(2026, 4, 30)), today=TODAY)

    assert [c["key"] for c in result["columns"]] == ["2026-01", "2026-02", "2026-03", "2026-04"]
    assert result["columns"][0]["label"] == "01/2026"
    assert result["column_totals"] == {
        "2026-01": -10.0,
        "2026-02": 0.0,
        "2026-03": 0.0,
        "2026-04": -20.0,
    }
    assert list(data_rows(result)[0]["values"]) == ["2026-01", "2026-02", "2026-03", "2026-04"]


def test_pivot_columns_by_account(session):
    zeta = _account(session, "Zeta")
    alpha = _account(session, "Alpha")
    _account(session, "Vide")
    food = _category(session, "Courses")
    _txn(session, zeta.id, -10.0, category_id=food.id)
    _txn(session, alpha.id, -4.0, category_id=food.id)
    _txn(session, alpha.id, -1.0, category_id=food.id)

    result = run_pivot(session, _custom(START, END, columns="account"), today=TODAY)

    assert result["columns"] == [
        {"key": f"acct:{alpha.id}", "label": "Alpha"},
        {"key": f"acct:{zeta.id}", "label": "Zeta"},
    ]
    assert result["column_totals"] == {f"acct:{alpha.id}": -5.0, f"acct:{zeta.id}": -10.0}
    assert data_rows(result)[0]["values"] == {f"acct:{alpha.id}": -5.0, f"acct:{zeta.id}": -10.0}


def test_pivot_columns_by_person(session):
    alice = _person(session, "Alice")
    mine = _account(session, "A1", person_id=alice.id)
    nobody = _account(session, "A2")
    _txn(session, mine.id, -3.0)
    _txn(session, nobody.id, -2.0)

    result = run_pivot(session, _custom(START, END, columns="person"), today=TODAY)

    # Sorted by label: "(" comes before letters.
    assert result["columns"] == [
        {"key": "person:none", "label": "(sans personne)"},
        {"key": f"person:{alice.id}", "label": "Alice"},
    ]
    assert result["column_totals"] == {f"person:{alice.id}": -3.0, "person:none": -2.0}


def test_pivot_columns_none_has_no_columns(session):
    account = _account(session)
    _txn(session, account.id, -10.0)

    result = run_pivot(session, _custom(START, END, columns="none"), today=TODAY)

    assert result["columns"] == []
    assert result["column_totals"] == {}
    assert data_rows(result)[0]["values"] == {}
    assert data_rows(result)[0]["total"] == -10.0
    assert result["grand_total"] == -10.0


def test_pivot_quarter_and_year_columns(session):
    account = _account(session)
    _txn(session, account.id, -1.0, on=date(2025, 12, 5))
    _txn(session, account.id, -2.0, on=date(2026, 2, 5))

    quarters = run_pivot(
        session, _custom(date(2025, 10, 1), date(2026, 3, 31), columns="quarter"), today=TODAY
    )
    years = run_pivot(
        session, _custom(date(2025, 1, 1), date(2026, 12, 31), columns="year"), today=TODAY
    )

    assert quarters["column_totals"] == {"2025-T4": -1.0, "2026-T1": -2.0}
    assert [c["label"] for c in quarters["columns"]] == ["T4 2025", "T1 2026"]
    assert years["column_totals"] == {"2025": -1.0, "2026": -2.0}


def test_pivot_unknown_category_row(session):
    account = _account(session)
    _txn(session, account.id, -10.0, category_id=9999)
    _txn(session, account.id, -4.0)

    rows = _by_key(run_pivot(session, _custom(START, END), today=TODAY))

    assert rows["unknown"]["label"] == "(catégorie inconnue)"
    assert rows["unknown"]["total"] == -10.0
    assert rows["uncat"]["label"] == "(non catégorisé)"
    assert rows["uncat"]["total"] == -4.0


def test_pivot_flat_row_keys_and_labels(session):
    alice = _person(session, "Alice")
    account = _account(session, "Compte A", person_id=alice.id)
    bare = _account(session, "Compte B")
    food = _category(session, "Alimentation")
    shop = _category(session, "Courses", parent_id=food.id)
    food.report_group = "Vie"
    session.add(food)
    session.commit()
    _txn(session, account.id, -5.0, category_id=shop.id, payee="Carrefour")
    _txn(session, bare.id, -3.0, category_id=food.id, payee="carrefour")

    def run(rows: str) -> dict:
        return run_pivot(session, _custom(START, END, rows=rows), today=TODAY)

    def keys(rows: str) -> dict[str, str]:
        return {row["key"]: row["label"] for row in data_rows(run(rows))}

    assert keys("category") == {f"cat:{food.id}": "Alimentation"}
    assert keys("subcategory") == {
        f"cat:{shop.id}": "Alimentation > Courses",
        f"cat:{food.id}": "Alimentation",
    }
    assert keys("report_group") == {"group:Vie": "Vie", "group:none": "(sans groupe)"}
    assert keys("account") == {f"acct:{account.id}": "Compte A", f"acct:{bare.id}": "Compte B"}
    assert keys("person") == {f"person:{alice.id}": "Alice", "person:none": "(sans personne)"}
    assert keys("payee") == {"payee:CARREFOUR": "CARREFOUR"}
    assert data_rows(run("payee"))[0]["count"] == 2


def test_pivot_payee_row_limit(session):
    account = _account(session)
    session.add_all(
        Transaction(
            account_id=account.id,
            date=DAY,
            amount=-float(index),
            raw_payee="RAW",
            payee=f"Payee {index:03d}",
        )
        for index in range(1, 251)
    )
    session.commit()

    result = run_pivot(session, _custom(START, END, rows="payee"), today=TODAY)

    assert len(data_rows(result)) == 201
    assert data_rows(result)[-1]["key"] == "other"
    assert data_rows(result)[-1]["label"] == "(autres)"
    assert data_rows(result)[-1]["count"] == 50
    assert data_rows(result)[-1]["total"] == -sum(range(1, 51))
    assert data_rows(result)[0]["key"] == "payee:PAYEE 250"
    assert result["grand_total"] == -sum(range(1, 251))
    assert sum(row["total"] for row in data_rows(result)) == result["grand_total"]
    assert result["grand_count"] == 250


def test_pivot_grand_total_equals_sum_of_lines(session):
    account = _account(session)
    food = _category(session, "Courses")
    _txn(session, account.id, -10.10, category_id=food.id, on=date(2026, 1, 3))
    _txn(session, account.id, -20.20, category_id=food.id, on=date(2026, 2, 3))
    _txn(session, account.id, 100.05, on=date(2026, 3, 3))
    parent = _txn(session, account.id, -30.0, is_split=True, on=date(2026, 3, 4))
    _split(session, parent.id, -20.0, food.id)
    _split(session, parent.id, -10.0, None)

    result = run_pivot(session, _custom(date(2026, 1, 1), date(2026, 3, 31)), today=TODAY)

    assert result["grand_total"] == pytest.approx(-10.10 - 20.20 + 100.05 - 30.0)
    assert result["grand_count"] == 5
    assert sum(result["column_totals"].values()) == pytest.approx(result["grand_total"])
    top_level = [row for row in data_rows(result) if row["level"] == 0]
    assert sum(row["total"] for row in top_level) == pytest.approx(result["grand_total"])


def test_pivot_monthly_average(session):
    account = _account(session)
    food = _category(session, "Courses")
    _txn(session, account.id, -100.0, category_id=food.id, on=date(2026, 1, 10))

    result = run_pivot(session, _custom(date(2026, 1, 1), date(2026, 3, 31)), today=TODAY)

    assert data_rows(result)[0]["total"] == -100.0
    assert data_rows(result)[0]["monthly_average"] == -33.33


def test_pivot_split_parts_in_their_categories(session):
    account = _account(session)
    food = _category(session, "Courses")
    fun = _category(session, "Loisirs")
    parent = _txn(session, account.id, -30.0, is_split=True)
    _split(session, parent.id, -20.0, food.id)
    _split(session, parent.id, -10.0, fun.id)

    result = run_pivot(session, _custom(START, END), today=TODAY)
    rows = _by_key(result)

    assert rows[f"cat:{food.id}"]["total"] == -20.0
    assert rows[f"cat:{fun.id}"]["total"] == -10.0
    assert result["grand_total"] == -30.0
    assert result["grand_count"] == 2


def test_pivot_resolves_period_with_today_and_earliest(session):
    account = _account(session)
    _txn(session, account.id, -1.0, on=date(2026, 5, 20))
    _txn(session, account.id, -2.0, on=date(2026, 6, 10))

    month = run_pivot(session, PivotParams(period="current_month"), today=TODAY)
    everything = run_pivot(session, PivotParams(period="all"), today=TODAY)
    empty = run_pivot(session, PivotParams(period="previous_year"), today=TODAY)

    assert (month["start"], month["end"], month["grand_total"]) == (
        "2026-06-01",
        "2026-06-30",
        -2.0,
    )
    assert (everything["start"], everything["grand_total"]) == ("2026-05-20", -3.0)
    assert data_rows(empty) == []
    assert empty["grand_total"] == 0.0
    assert [c["key"] for c in empty["columns"]] == [f"2025-{m:02d}" for m in range(1, 13)]
