"""Securities in account balances, net worth, Summary and running balances."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Transaction
from backend.schemas import PivotParams, PortfolioOperationWrite, ReportParams
from backend.services import accounts_service, portfolio_service, reconciliation, summary, transactions_service
from backend.services.balances import compute_account_balance, compute_all_balances, portfolio_values
from backend.services.errors import ValidationError
from backend.services.net_worth import net_worth_series
from backend.services.reporting import run_report
from backend.services.sankey import run_sankey
from tests.test_portfolio_service import build_money_sample, make_account, make_instrument, sept, trade


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def add_cash(session, account, day, amount):
    row = Transaction(account_id=account.id, date=day, amount=amount, raw_payee="x", payee="x")
    session.add(row)
    session.commit()
    return row


def hold_ten_parts(session, **account_values):
    """Account with 1000 in cash, 10 units at 10 on 15/08, priced 10 on 31/08 and 12 on 30/09."""
    account = make_account(session, opening_balance=1000, **account_values)
    a = make_instrument(session)
    portfolio_service.add_operation(session, account.id, trade(a, "buy", date(2026, 8, 15), "10", "10", "5"))
    portfolio_service.set_prices(session, date(2026, 8, 31), {a.id: D("10")})
    portfolio_service.set_prices(session, sept(30), {a.id: D("12")})
    return account, a


def test_balance_includes_securities(session):
    account, _ = build_money_sample(session)
    assert compute_account_balance(session, account) == pytest.approx(5227.00)
    assert compute_all_balances(session)[account.id] == pytest.approx(5227.00)


def test_balance_equals_the_account_statement(session):
    account, _ = hold_ten_parts(session)
    total = portfolio_service.account_portfolio(session, account.id)["total"]
    assert compute_account_balance(session, account) == pytest.approx(float(total))


def test_other_accounts_unchanged(session):
    other = make_account(session, "Courant", type="courant", has_portfolio=False, opening_balance=12.34)
    add_cash(session, other, sept(1), 1.11)
    before = compute_all_balances(session)[other.id]
    assert portfolio_values(session, [None]) == {}
    hold_ten_parts(session)
    assert compute_all_balances(session)[other.id] == before
    assert compute_account_balance(session, other) == before


def test_net_worth_uses_price_of_each_month(session):
    hold_ten_parts(session)
    points = net_worth_series(session, date(2026, 7, 1), sept(30), "total")["points"]
    assert [point["total"] for point in points] == [1000, 995, 1015]


def test_closed_account_counts_until_last_portfolio_operation(session):
    account, _ = hold_ten_parts(session)
    add_cash(session, account, date(2026, 7, 10), 0)
    accounts_service.patch_account(session, account.id, is_closed=True)
    points = net_worth_series(session, date(2026, 7, 1), sept(30), "total")["points"]
    assert [point["total"] for point in points] == [1000, 995, 0]


def test_summary_history_matches_net_worth(session):
    hold_ten_parts(session)
    built = summary.build_summary(session)
    today = date.today()
    ends = summary._twelve_month_ends(today)
    points = net_worth_series(session, date(2026, 1, 1), ends[-1], "total")["points"]
    by_month = {point["date"][:7]: point["total"] for point in points}
    for row in built["balance_history"]:
        if row["month"] in by_month:
            assert row["balance"] == pytest.approx(by_month[row["month"]]), row["month"]
    assert built["total_net_worth"] == pytest.approx(1015)


def test_tracked_separately_stays_out_of_summary(session):
    hold_ten_parts(session, tracked_separately=True)
    built = summary.build_summary(session)
    assert built["total_net_worth"] == 0
    assert {row["balance"] for row in built["balance_history"]} == {0}


def test_running_balance_counts_trades_up_to_each_date(session):
    account, a = hold_ten_parts(session)
    rows = [add_cash(session, account, day, 1) for day in (date(2026, 8, 14), date(2026, 8, 15), sept(1))]
    portfolio_service.add_operation(session, account.id, trade(a, "sell", sept(2), "1", "20"))
    rows.append(add_cash(session, account, sept(3), 1))
    balances = transactions_service.running_balances(session, account.id, [row.id for row in rows])
    assert [balances[row.id] for row in rows] == [1001, 897, 898, 919]


def test_reports_and_sankey_ignore_trades_and_price_changes(session):
    account = make_account(session, opening_balance=1000)
    a = make_instrument(session)
    add_cash(session, account, sept(1), -10)
    params = ReportParams(period="custom", date_from=sept(1), date_to=sept(30), group_by="payee")
    pivot = PivotParams(period="custom", date_from=sept(1), date_to=sept(30))
    before = run_report(session, params), run_sankey(session, pivot)
    portfolio_service.add_operation(session, account.id, trade(a, "buy", sept(5), "10", "10"))
    portfolio_service.set_prices(session, sept(6), {a.id: D("99")})
    assert (run_report(session, params), run_sankey(session, pivot)) == before


def test_reconciliation_refused_on_portfolio_account(session):
    account, _ = hold_ten_parts(session)
    with pytest.raises(ValidationError):
        reconciliation.reconcile_state(session, account.id, sept(30))
    with pytest.raises(ValidationError):
        reconciliation.finish_reconciliation(session, account.id, sept(30), 1000.0, [])


def test_query_count_does_not_grow_with_accounts(session):
    def queries() -> int:
        counted = []
        listener = lambda *args: counted.append(args[2])  # noqa: E731
        event.listen(session.get_bind(), "before_cursor_execute", listener)
        session.expire_all()
        compute_all_balances(session)
        net_worth_series(session, date(2026, 1, 1), sept(30), "account")
        event.remove(session.get_bind(), "before_cursor_execute", listener)
        return len(counted)

    hold_ten_parts(session)
    before = queries()
    for index in range(5):
        account, instrument = make_account(session, f"CT {index}"), make_instrument(session, f"T{index}")
        payload = PortfolioOperationWrite(
            instrument_id=instrument.id, date=sept(1), kind="buy", quantity="1", unit_price="1"
        )
        portfolio_service.add_operation(session, account.id, payload)
    assert queries() == before
