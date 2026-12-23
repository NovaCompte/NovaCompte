"""Income / expense sections and the "Petite somme" row of the pivot report."""

from datetime import date

import pytest

from backend.schemas import PivotParams
from backend.services.pivot import pivot_cell, pivot_to_csv, run_pivot
from tests.pivot_helpers import section
from tests.test_pivot import _account, _category, _txn, session  # noqa: F401 (fixture)

TODAY = date(2026, 6, 30)
MARCH = date(2024, 3, 10)
MARCH_2023 = date(2023, 3, 10)


def _params(**kwargs) -> PivotParams:
    return PivotParams(
        period="custom", date_from=date(2024, 1, 1), date_to=date(2024, 12, 31), **kwargs
    )


def _keys(result: dict, key: str) -> list[tuple[str, int, object]]:
    return [(r["key"], r["level"], r["parent_key"]) for r in section(result, key)["rows"]]


def test_income_section_first_and_expenses_positive(session):
    account = _account(session)
    salary = _category(session, "Salaire", kind="revenu")
    food = _category(session, "Alimentation")
    _txn(session, account.id, 1000.0, category_id=salary.id, on=MARCH)
    _txn(session, account.id, -300.0, category_id=food.id, on=MARCH)

    result = run_pivot(session, _params(columns="none"), today=TODAY)

    assert [(s["key"], s["label"], s["sign"]) for s in result["sections"]] == [
        ("income", "Revenus", 1),
        ("expense", "Dépenses", -1),
    ]
    expense = section(result, "expense")
    assert expense["rows"][0]["total"] == 300.0
    assert expense["total"] == 300.0
    assert expense["count"] == 1
    assert section(result, "income")["total"] == 1000.0
    assert result["grand_total"] == 700.0
    assert "rows" not in result


def test_single_direction_has_one_section(session):
    account = _account(session)
    salary = _category(session, "Salaire", kind="revenu")
    food = _category(session, "Alimentation")
    _txn(session, account.id, 1000.0, category_id=salary.id, on=MARCH)
    _txn(session, account.id, -300.0, category_id=food.id, on=MARCH)

    result = run_pivot(session, _params(direction="expense"), today=TODAY)

    assert [s["key"] for s in result["sections"]] == ["expense"]


def test_small_roots_fold_with_their_children(session):
    account = _account(session)
    big = _category(session, "Logement")
    tiny = _category(session, "Factures")
    phone = _category(session, "Telephone", parent_id=tiny.id)
    gift = _category(session, "Cadeaux")
    _txn(session, account.id, -1000.0, category_id=big.id, on=MARCH)
    _txn(session, account.id, -5.0, category_id=phone.id, on=MARCH)
    _txn(session, account.id, -3.0, category_id=gift.id, on=MARCH)

    result = run_pivot(session, _params(), today=TODAY)

    assert _keys(result, "expense") == [
        (f"cat:{big.id}", 0, None),
        ("small", 0, None),
        (f"cat:{tiny.id}", 1, "small"),
        (f"cat:{gift.id}", 1, "small"),
    ]
    small = section(result, "expense")["rows"][1]
    assert small["label"] == "Petite somme"
    assert small["total"] == 8.0
    assert small["count"] == 2
    assert small["values"]["2024-03"] == 8.0


def test_lone_small_row_is_not_folded(session):
    account = _account(session)
    big = _category(session, "Logement")
    gift = _category(session, "Cadeaux")
    _txn(session, account.id, -1000.0, category_id=big.id, on=MARCH)
    _txn(session, account.id, -3.0, category_id=gift.id, on=MARCH)

    result = run_pivot(session, _params(), today=TODAY)

    assert [key for key, _, _ in _keys(result, "expense")] == [f"cat:{big.id}", f"cat:{gift.id}"]


def test_small_row_stays_under_the_threshold(session):
    """Smallest rows fold first and the whole group stays under the threshold (here 10)."""
    account = _account(session)
    big = _category(session, "Logement")
    names_amounts = [("A", 1.0), ("B", 2.0), ("C", 3.0), ("D", 6.0), ("E", 9.0)]
    cats = {name: _category(session, name) for name, _ in names_amounts}
    for name, amount in names_amounts:
        _txn(session, account.id, -amount, category_id=cats[name].id, on=MARCH)
    _txn(session, account.id, -979.0, category_id=big.id, on=MARCH)

    result = run_pivot(session, _params(small_threshold_pct=1), today=TODAY)

    # Total 1000, threshold 10: every row but Logement is under 10 on its own, but only
    # A + B + C (6) fit; adding D would reach 12.
    rows = section(result, "expense")["rows"]
    small = next(row for row in rows if row["key"] == "small")
    assert small["total"] == 6.0
    folded = {row["key"] for row in rows if row["parent_key"] == "small"}
    assert folded == {f"cat:{cats[name].id}" for name in ("A", "B", "C")}
    visible = {row["key"] for row in rows if row["level"] == 0}
    assert {f"cat:{cats['D'].id}", f"cat:{cats['E'].id}"} <= visible


def test_zero_threshold_disables_folding(session):
    account = _account(session)
    big = _category(session, "Logement")
    for name in ("A", "B"):
        _txn(session, account.id, -1.0, category_id=_category(session, name).id, on=MARCH)
    _txn(session, account.id, -1000.0, category_id=big.id, on=MARCH)

    result = run_pivot(session, _params(small_threshold_pct=0), today=TODAY)

    assert "small" not in [key for key, _, _ in _keys(result, "expense")]


def test_threshold_is_per_section(session):
    account = _account(session)
    salary = _category(session, "Salaire", kind="revenu")
    refund = _category(session, "Remboursement", kind="revenu")
    gift = _category(session, "Cadeau recu", kind="revenu")
    food = _category(session, "Alimentation")
    _txn(session, account.id, 50.0, category_id=salary.id, on=MARCH)
    _txn(session, account.id, 30.0, category_id=refund.id, on=MARCH)
    _txn(session, account.id, 20.0, category_id=gift.id, on=MARCH)
    _txn(session, account.id, -100000.0, category_id=food.id, on=MARCH)

    result = run_pivot(session, _params(small_threshold_pct=25), today=TODAY)

    # 20 and 30 are not below 25 % of the income total (100), whatever the expenses.
    assert [key for key, _, _ in _keys(result, "income")] == [
        f"cat:{salary.id}",
        f"cat:{refund.id}",
        f"cat:{gift.id}",
    ]


def test_fallback_rows_never_fold(session):
    account = _account(session)
    big = _category(session, "Logement")
    gift = _category(session, "Cadeaux")
    toy = _category(session, "Jouets")
    _txn(session, account.id, -1000.0, category_id=big.id, on=MARCH)
    _txn(session, account.id, -3.0, category_id=gift.id, on=MARCH)
    _txn(session, account.id, -2.0, category_id=toy.id, on=MARCH)
    _txn(session, account.id, -1.0, on=MARCH)

    result = run_pivot(session, _params(), today=TODAY)

    roots = [key for key, level, _ in _keys(result, "expense") if level == 0]
    assert roots == [f"cat:{big.id}", "small", "uncat"]


def test_zero_section_total_folds_nothing(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    fun = _category(session, "Loisirs")
    _txn(session, account.id, -10.0, category_id=food.id, on=MARCH)
    _txn(session, account.id, 10.0, category_id=food.id, on=MARCH)
    _txn(session, account.id, -4.0, category_id=fun.id, on=MARCH)
    _txn(session, account.id, 4.0, category_id=fun.id, on=MARCH)

    result = run_pivot(session, _params(), today=TODAY)

    assert section(result, "expense")["total"] == 0.0
    assert "small" not in [key for key, _, _ in _keys(result, "expense")]


def test_compare_only_row_folds_into_small(session):
    account = _account(session)
    big = _category(session, "Logement")
    gift = _category(session, "Cadeaux")
    toy = _category(session, "Jouets")
    gone = _category(session, "Ancien")
    _txn(session, account.id, -1000.0, category_id=big.id, on=MARCH)
    _txn(session, account.id, -3.0, category_id=gift.id, on=MARCH)
    _txn(session, account.id, -2.0, category_id=toy.id, on=MARCH)
    _txn(session, account.id, -50.0, category_id=gone.id, on=MARCH_2023)

    result = run_pivot(session, _params(compare="previous_year"), today=TODAY)

    rows = {r["key"]: r for r in section(result, "expense")["rows"]}
    assert rows["small"]["total"] == 5.0
    assert rows["small"]["compare_total"] == 50.0
    assert rows["small"]["delta"] == -45.0
    assert rows[f"cat:{gone.id}"]["parent_key"] == "small"
    expense = section(result, "expense")
    assert (expense["total"], expense["compare_total"], expense["delta"]) == (1005.0, 50.0, 955.0)


def test_cell_small_and_section_drill_down(session):
    account = _account(session)
    salary = _category(session, "Salaire", kind="revenu")
    big = _category(session, "Logement")
    gift = _category(session, "Cadeaux")
    toy = _category(session, "Jouets")
    _txn(session, account.id, 2000.0, category_id=salary.id, on=MARCH)
    _txn(session, account.id, -1000.0, category_id=big.id, on=MARCH)
    _txn(session, account.id, -3.0, category_id=gift.id, on=MARCH)
    _txn(session, account.id, -2.0, category_id=toy.id, on=MARCH)
    params = _params()

    small = pivot_cell(session, params, "small", None, today=TODAY, section="expense")
    assert small["total"] == -5.0
    assert len(small["items"]) == 2
    child = pivot_cell(session, params, f"cat:{gift.id}", "2024-03", today=TODAY, section="expense")
    assert child["total"] == -3.0
    expenses = pivot_cell(session, params, None, None, today=TODAY, section="expense")
    assert expenses["total"] == -1005.0
    income = pivot_cell(session, params, None, None, today=TODAY, section="income")
    assert income["total"] == 2000.0
    assert pivot_cell(session, params, None, None, today=TODAY)["total"] == 995.0


def test_same_account_in_both_sections(session):
    account = _account(session, "Courant")
    salary = _category(session, "Salaire", kind="revenu")
    food = _category(session, "Alimentation")
    _txn(session, account.id, 1000.0, category_id=salary.id, on=MARCH)
    _txn(session, account.id, -300.0, category_id=food.id, on=MARCH)
    params = _params(rows="account", columns="none")

    result = run_pivot(session, params, today=TODAY)

    key = f"acct:{account.id}"
    assert [r["key"] for r in section(result, "income")["rows"]] == [key]
    assert [r["key"] for r in section(result, "expense")["rows"]] == [key]
    cell = pivot_cell(session, params, key, None, today=TODAY, section="expense")
    assert cell["total"] == -300.0


def test_csv_lists_sections_and_balance(session):
    account = _account(session)
    salary = _category(session, "Salaire", kind="revenu")
    food = _category(session, "Alimentation")
    _txn(session, account.id, 1000.0, category_id=salary.id, on=MARCH)
    _txn(session, account.id, -300.0, category_id=food.id, on=MARCH)

    lines = pivot_to_csv(run_pivot(session, _params(columns="none"), today=TODAY))[1:].split("\r\n")

    assert lines[1:7] == [
        "Revenus",
        "Salaire;1000,00;83,33",
        "Total Revenus;1000,00;83,33",
        "Dépenses",
        "Alimentation;300,00;25,00",
        "Total Dépenses;300,00;25,00",
    ]
    assert lines[7] == "Solde;700,00;"


@pytest.mark.parametrize("bad", [-1, 101])
def test_threshold_bounds(bad):
    with pytest.raises(ValueError):
        PivotParams(small_threshold_pct=bad)
