"""Securities gains and losses rows of the pivot report (include_securities_gains)."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, Person, Transaction
from backend.schemas import DatedPrice, PivotParams
from backend.services import portfolio_service
from backend.services.pivot import pivot_cell, pivot_to_csv, run_pivot
from backend.services.sankey import run_sankey
from tests.pivot_helpers import section
from tests.test_portfolio_service import make_account, make_instrument, trade

APRIL_MAY = {"period": "custom", "date_from": date(2026, 4, 1), "date_to": date(2026, 5, 31)}


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def add(session, row):
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def bank(session) -> dict:
    """Two persons, a current account, a salary, groceries and two small expenses in April."""
    first = add(session, Person(name="Alice"))
    second = add(session, Person(name="Bruno"))
    current = add(session, Account(name="Courant", type="courant", opening_date=date(2026, 1, 1), person_id=first.id))
    salary = add(session, Category(name="Salaire", kind="revenu"))
    food = add(session, Category(name="Courses", kind="depense"))
    leisure = add(session, Category(name="Loisirs", kind="depense"))
    gifts = add(session, Category(name="Cadeaux", kind="depense"))
    for amount, day, category in ((2000, 25, salary), (-200, 5, food), (-10, 6, leisure), (-12, 7, gifts)):
        add(session, Transaction(account_id=current.id, date=date(2026, 4, day), amount=amount, raw_payee="x",
                                 payee="x", category_id=category.id))
    return {"persons": (first, second), "food": food}


def securities(session, persons) -> dict:
    """Account A (Alice): X +570 on 30/04, buy of Y with 5 of fees on 15/04, X -120 on 31/05.

    Account B (Bruno): W +12 on 20/03 (compared period) and +30 on 20/05.
    """
    a = make_account(session, "Titres A", person_id=persons[0].id)
    b = make_account(session, "Titres B", person_id=persons[1].id)
    x, y, w = (make_instrument(session, name) for name in ("Action X", "Action Y", "Action W"))
    for account, payload in (
        (a, trade(x, "buy", date(2026, 3, 10), "10", "100")),
        (b, trade(w, "buy", date(2026, 3, 2), "3", "100")),
        (a, trade(y, "buy", date(2026, 4, 15), "5", "40", "5")),
    ):
        portfolio_service.add_operation(session, account.id, payload)
    portfolio_service.set_dated_prices(session, [
        DatedPrice(instrument_id=instrument.id, date=day, price=D(value)) for instrument, day, value in (
            (w, date(2026, 3, 20), "104"), (x, date(2026, 4, 30), "157"),
            (w, date(2026, 5, 20), "114"), (x, date(2026, 5, 31), "145"))], "manual")
    return {"a": a, "b": b, "x": x, "y": y, "w": w}


@pytest.fixture
def data(session):
    found = bank(session)
    found.update(securities(session, found["persons"]))
    return found


def params(**values) -> PivotParams:
    return PivotParams(**{**APRIL_MAY, "include_securities_gains": True, "rows": "category", **values})


def row(result, section_key, key):
    return next(item for item in section(result, section_key)["rows"] if item["key"] == key)


def keys(result, section_key):
    return [item["key"] for item in section(result, section_key)["rows"]]


def test_without_the_box_result_is_unchanged(session):
    found = bank(session)
    plain = PivotParams(**APRIL_MAY, rows="category_tree", columns="month")
    before = run_pivot(session, plain)
    securities(session, found["persons"])
    assert run_pivot(session, plain) == before


def test_saved_config_without_the_key_is_unchanged():
    assert PivotParams.model_validate({"period": "year", "rows": "category"}).include_securities_gains is False


@pytest.mark.parametrize("rows", ["category", "subcategory", "report_group"])
def test_two_rows_in_category_groupings(session, data, rows):
    result = run_pivot(session, params(rows=rows))
    plus, minus = row(result, "income", "gains:plus"), row(result, "expense", "gains:minus")
    assert (plus["label"], plus["total"], plus["count"]) == ("Plus-values des titres", 600.0, 2)
    assert (minus["label"], minus["total"], minus["count"]) == ("Moins-values des titres", 125.0, 2)
    assert result["grand_total"] == pytest.approx(2000 - 222 + 600 - 125)


def test_tree_has_one_child_per_security(session, data):
    result = run_pivot(session, params(rows="category_tree"))
    children = {item["key"]: (item["level"], item["parent_key"], item["label"], item["total"])
                for item in section(result, "income")["rows"] if item["key"].startswith("gains:plus:")}
    assert children == {
        f"gains:plus:{data['x'].id}": (1, "gains:plus", "Action X", 570.0),
        f"gains:plus:{data['w'].id}": (1, "gains:plus", "Action W", 30.0),
    }
    assert row(result, "income", "gains:plus")["level"] == 0


def test_account_person_and_payee_rows(session, data):
    by_account = run_pivot(session, params(rows="account"))
    assert row(by_account, "income", f"acct:{data['a'].id}")["total"] == 570.0
    assert row(by_account, "expense", f"acct:{data['a'].id}")["total"] == 125.0
    assert row(by_account, "income", f"acct:{data['b'].id}")["total"] == 30.0
    by_person = run_pivot(session, params(rows="person"))
    assert row(by_person, "income", f"person:{data['persons'][0].id}")["total"] == 2570.0
    by_payee = run_pivot(session, params(rows="payee"))
    assert row(by_payee, "income", "payee:ACTION X")["total"] == 570.0
    assert row(by_payee, "expense", "payee:ACTION X")["total"] == 120.0


def test_month_and_account_columns(session, data):
    by_month = run_pivot(session, params(columns="month"))
    assert row(by_month, "income", "gains:plus")["values"] == {"2026-04": 570.0, "2026-05": 30.0}
    assert row(by_month, "expense", "gains:minus")["values"] == {"2026-04": 5.0, "2026-05": 120.0}
    by_account = run_pivot(session, params(columns="account"))
    values = row(by_account, "income", "gains:plus")["values"]
    assert (values[f"acct:{data['a'].id}"], values[f"acct:{data['b'].id}"]) == (570.0, 30.0)


def test_comparison_runs_the_same_calculation(session, data):
    result = run_pivot(session, params(compare="previous_period"))
    assert row(result, "income", "gains:plus")["compare_total"] == 12.0


def test_gain_rows_are_never_folded_in_small_sums(session, data):
    result = run_pivot(session, params(small_threshold_pct=50))
    expense = section(result, "expense")["rows"]
    assert "small" in keys(result, "expense")
    minus = row(result, "expense", "gains:minus")
    assert (minus["level"], minus["parent_key"]) == (0, None)
    assert {item["key"] for item in expense if item["parent_key"] == "small"} == {
        f"cat:{item}" for item in _category_ids(result, ("Loisirs", "Cadeaux"))}


def _category_ids(result, names):
    return [int(item["key"].split(":")[1]) for section_ in result["sections"] for item in section_["rows"]
            if item["label"] in names]


def test_filters_on_gain_lines(session, data):
    only_a = run_pivot(session, params(account_ids=[data["a"].id]))
    assert (row(only_a, "income", "gains:plus")["total"], row(only_a, "expense", "gains:minus")["total"]) == (570.0, 125.0)
    only_bruno = run_pivot(session, params(person_ids=[data["persons"][1].id]))
    assert row(only_bruno, "income", "gains:plus")["total"] == 30.0
    income = run_pivot(session, params(direction="income"))
    assert [item["key"] for item in income["sections"]] == ["income"]
    large = run_pivot(session, params(amount_min=100))
    assert (row(large, "income", "gains:plus")["total"], row(large, "expense", "gains:minus")["total"]) == (570.0, 120.0)
    named = run_pivot(session, params(text="action x"))
    assert (row(named, "income", "gains:plus")["total"], row(named, "expense", "gains:minus")["total"]) == (570.0, 120.0)


def test_category_filters_do_not_touch_gain_lines(session, data):
    kept = run_pivot(session, params(category_ids=[data["food"].id]))
    assert row(kept, "income", "gains:plus")["total"] == 600.0
    excluded = run_pivot(session, params(exclude_category_ids=[data["food"].id]))
    assert row(excluded, "expense", "gains:minus")["total"] == 125.0


def test_cell_lists_the_events(session, data):
    cell = pivot_cell(session, params(columns="month"), "gains:minus", "2026-04", section="expense")
    assert cell["total"] == -5.0
    [item] = cell["items"]
    assert (item["transaction_id"], item["split_id"], item["payee"], item["category_path"], item["amount"]) == (
        None, None, "Action Y", "Moins-values des titres", -5.0)
    assert (item["date"], item["account_id"], item["account_name"]) == ("2026-04-15", data["a"].id, "Titres A")
    assert item["gain"] == {
        "instrument_id": data["y"].id, "instrument_name": "Action Y", "cause": "buy",
        "previous_price": None, "previous_price_date": None, "price": "40", "price_date": "2026-04-15",
        "price_source": "trade", "entered_price": False,
    }


def test_cell_of_a_price_gives_old_and_new_price(session, data):
    cell = pivot_cell(session, params(columns="month"), "gains:plus", "2026-04", section="income")
    [item] = cell["items"]
    assert item["gain"]["previous_price"] == "100" and item["gain"]["previous_price_date"] == "2026-03-10"
    assert item["gain"]["price"] == "157" and item["gain"]["cause"] == "price"


def test_cell_gives_the_journal_scope(session, data):
    by_month = pivot_cell(session, params(columns="month"), "gains:minus", "2026-04", section="expense")
    assert by_month["gains_journal"] == {"account_ids": [data["a"].id], "date_from": "2026-04-01", "date_to": "2026-04-30"}
    by_account = pivot_cell(session, params(columns="account"), "gains:plus", f"acct:{data['b'].id}", section="income")
    assert by_account["gains_journal"] == {"account_ids": [data["b"].id], "date_from": "2026-04-01", "date_to": "2026-05-31"}
    by_person = pivot_cell(session, params(columns="person", account_ids=[data["a"].id, data["b"].id]),
                           "gains:plus", f"person:{data['persons'][0].id}", section="income")
    assert by_person["gains_journal"]["account_ids"] == [data["a"].id]
    plain = pivot_cell(session, PivotParams(**APRIL_MAY), None, None)
    assert "gains_journal" not in plain


def test_csv_has_the_two_rows(session, data):
    text = pivot_to_csv(run_pivot(session, params(columns="none")))
    assert "Plus-values des titres;600,00" in text.replace("\r\n", "\n")
    assert "Moins-values des titres" in text


def test_sankey_draws_the_two_rows(session, data):
    result = run_sankey(session, params(), direction="flow")
    node_keys = {node["key"] for node in result["nodes"]}
    assert {"in:gains:plus", "out:gains:minus"} <= node_keys


def test_journal_scope_keeps_only_accounts_with_securities(session, data):
    current = next(account for account in session.exec(select(Account)).all() if account.name == "Courant")
    cell = pivot_cell(session, params(account_ids=[current.id, data["a"].id]), "gains:plus", None, section="income")
    assert cell["gains_journal"]["account_ids"] == [data["a"].id]


def test_journal_scope_follows_an_account_row(session, data):
    """I-169 (2): a row per account narrows the journal like an account column does."""
    cell = pivot_cell(session, params(rows="account"), f"acct:{data['b'].id}", None, section="income")
    assert cell["gains_journal"]["account_ids"] == [data["b"].id]


def test_ordinary_cell_has_no_journal_even_with_the_box(session, data):
    """I-169 (1): "Voir le journal" only where the cell holds value changes."""
    cell = pivot_cell(session, params(), f"cat:{data['food'].id}", None, section="expense")
    assert cell["items"] and "gains_journal" not in cell


def test_all_period_starts_at_the_first_securities_operation(session, data):
    """I-169 (4): with the box, "all" also covers the gains before the first bank transaction."""
    result = run_pivot(session, PivotParams(period="all", include_securities_gains=True, rows="category"),
                       today=date(2026, 6, 30))
    plus = row(result, "income", "gains:plus")
    # W +12 on 20/03 is before the first bank transaction (05/04): it counts.
    assert plus["total"] == 612.0


def test_price_without_previous_one_is_judged_against_the_cost(session):
    """I-169 (5): units entered with a cost and sold far above it are flagged in the journal."""
    from backend.services.portfolio_gains import gains_journal

    account = make_account(session, "PEE")
    fund = make_instrument(session, "FCPE")
    portfolio_service.add_operation(session, account.id, trade(fund, "statement", date(2026, 1, 5), "100", cost="5000"))
    portfolio_service.add_operation(session, account.id, trade(fund, "sell", date(2026, 2, 5), "100", "80"))
    [event] = gains_journal(session, None, date(2026, 1, 1), date(2026, 2, 28))
    assert event["previous_price"] is None and event["change_pct"] is None
    assert event["unusual"] is True and event["effect"] == D("3000.00")
