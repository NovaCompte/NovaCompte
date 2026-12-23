"""Reports hold one currency: amounts in dollars were added to the euros (C-284)."""

from datetime import date

from backend.models import Account, Transaction
from backend.schemas import PivotParams, ReportParams
from backend.services import summary
from backend.services.month_status import month_status
from backend.services.net_worth import net_worth_series
from backend.services.pivot import pivot_cell, pivot_to_csv, run_pivot
from backend.services.reporting import run_report
from backend.services.sankey import run_sankey
from backend.services.savings import available_savings
from tests.jsdom_mini import run
from tests.test_pivot import _account, _category, _txn, session  # noqa: F401 (fixture)

DAY = date(2024, 3, 10)
MARCH = {"period": "custom", "date_from": date(2024, 3, 1), "date_to": date(2024, 3, 31)}


def _in(session, account: Account, currency: str, **fields) -> Account:
    """Set the currency (and other fields) of an account."""
    account.currency = currency
    for name, value in fields.items():
        setattr(account, name, value)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _two_currencies(session) -> tuple[Account, Account]:
    """100 spent and 1000 earned in euros, 30 spent in dollars, the same month and category."""
    euros = _in(session, _account(session, "Courant"), "EUR", availability="daily")
    dollars = _in(session, _account(session, "Broker"), "usd", availability="daily")
    food = _category(session, "Courses")
    salary = _category(session, "Salaire", kind="revenu")
    _txn(session, euros.id, -100.0, category_id=food.id, on=DAY)
    _txn(session, euros.id, 1000.0, category_id=salary.id, on=DAY)
    _txn(session, dollars.id, -30.0, category_id=food.id, on=DAY)
    return euros, dollars


def test_pivot_adds_the_euros_only_and_names_the_dollars(session):
    _two_currencies(session)
    result = run_pivot(session, PivotParams(**MARCH))
    assert (result["currency"], result["other_currencies"]) == ("EUR", ["USD"])
    assert result["grand_total"] == 900.0
    # The detail of a cell holds the same lines as the cell.
    assert pivot_cell(session, PivotParams(**MARCH), None, None)["total"] == 900.0


def test_pivot_on_the_dollar_account_is_in_dollars(session):
    _, dollars = _two_currencies(session)
    result = run_pivot(session, PivotParams(**MARCH, account_ids=[dollars.id]))
    assert (result["currency"], result["other_currencies"], result["grand_total"]) == ("USD", [], -30.0)
    assert "Total (USD)" in pivot_to_csv(result)


def test_pivot_comparison_keeps_the_same_currency(session):
    _, dollars = _two_currencies(session)
    _txn(session, dollars.id, -500.0, on=date(2024, 2, 10))
    result = run_pivot(session, PivotParams(**MARCH, compare="previous_period"))
    assert result["compare"]["grand_total"] == 0.0


def test_dollars_without_operation_in_the_period_are_not_mentioned(session):
    _two_currencies(session)
    params = PivotParams(period="custom", date_from=date(2024, 4, 1), date_to=date(2024, 4, 30))
    assert run_pivot(session, params)["other_currencies"] == []


def test_accounts_in_euros_only_change_nothing(session):
    """The line of an account that no longer exists is still reported when nothing is left out."""
    account = _account(session)
    _txn(session, account.id, -5.0, on=DAY)
    result = run_pivot(session, PivotParams(**MARCH))
    assert (result["currency"], result["other_currencies"], result["grand_total"]) == ("EUR", [], -5.0)
    assert ";Total;" in pivot_to_csv(result)


def test_simple_report_holds_one_currency(session):
    _, dollars = _two_currencies(session)
    result = run_report(session, ReportParams(**MARCH, group_by="category", scope="all"))
    assert (result["total"], result["currency"], result["other_currencies"]) == (900.0, "EUR", ["USD"])
    only = run_report(session, ReportParams(**MARCH, group_by="category", scope="account", scope_id=dollars.id))
    assert (only["total"], only["currency"], only["other_currencies"]) == (-30.0, "USD", [])


def test_sankey_draws_the_euros_only(session):
    _two_currencies(session)
    result = run_sankey(session, PivotParams(**MARCH), "expense")
    assert (result["currency"], result["other_currencies"]) == ("EUR", ["USD"])
    assert [n["total"] for n in result["nodes"] if n["label"] == "Courses"] == [100.0]


def _transfer(session, source: Account, target: Account, out: float, into: float) -> None:
    """A linked transfer, with its amount on each side."""
    sides = [
        Transaction(account_id=account.id, date=DAY, amount=amount, raw_payee="VIR", payee="VIR", is_transfer=True)
        for account, amount in ((source, -out), (target, into))
    ]
    session.add_all(sides)
    session.commit()
    sides[0].linked_transaction_id, sides[1].linked_transaction_id = sides[1].id, sides[0].id
    session.add_all(sides)
    session.commit()


def test_savings_in_dollars_count_for_the_euros_that_left(session):
    """200 euros sent to a dollar savings account, where they arrive as 220 dollars."""
    euros, _ = _two_currencies(session)
    savings = _in(session, _account(session, "Savings"), "USD", availability="immediate")
    _transfer(session, euros, savings, 200.0, 220.0)

    status = month_status(session, "2024-03")
    assert status["transfers_to_savings"]["immediate"] == 200.0
    flow = run_sankey(session, PivotParams(**MARCH), "flow")
    assert [n["total"] for n in flow["nodes"] if n["key"] == "savings"] == [200.0]
    assert [n["total"] for n in flow["nodes"] if n["key"] == "rest"] == [700.0]


def test_month_status_counts_the_euros_and_says_so(session):
    _two_currencies(session)
    status = month_status(session, "2024-03")
    assert (status["income"], status["expenses"], status["saved"]) == (1000.0, 100.0, 900.0)
    assert (status["currency"], status["other_currencies"]) == ("EUR", ["USD"])
    assert [row["total"] for row in status["top_expense_categories"]] == [-100.0]
    assert any("USD" in message for message in status["warnings"]["messages"])


def test_a_user_without_euros_reads_totals_in_their_currency(session):
    """The net worth of someone with dollar accounts only was shown as 0 euro."""
    _in(session, _account(session, "Broker"), "USD", opening_balance=50.0, availability="daily",
        opening_date=date(2020, 1, 1))
    result = summary.build_summary(session)
    assert (result["currency"], result["total_net_worth"], result["other_currency_totals"]) == ("USD", 50.0, [])
    assert result["balance_history"][-1]["balance"] == 50.0
    worth = net_worth_series(session, date.today(), date.today(), "total")
    assert (worth["currency"], worth["other_currencies"], worth["points"][-1]["total"]) == ("USD", [], 50.0)
    savings = available_savings(session)
    assert (savings["currency"], savings["daily"]["total"]) == ("USD", 50.0)


def test_the_screen_names_the_currency_only_when_it_matters():
    notes = run(r"""
    const env = makeEnv({});
    env.load(js("ui.js"));
    return [
        { currency: "EUR", other_currencies: [] },
        { currency: "EUR", other_currencies: ["USD", "CHF"] },
        { currency: "USD", other_currencies: [] },
    ].map((result) => env.window.ui.currencyNote(result));
    """)
    assert notes == [
        "",
        "Montants en euros. Les comptes en USD, CHF ne sont pas comptés.",
        "Montants en USD.",
    ]
