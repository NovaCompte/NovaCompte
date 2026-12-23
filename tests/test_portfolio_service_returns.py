"""Returns in the portfolio of an account (lot 5): per security, account totals, list of accounts.

Invented figures only.
"""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import InstrumentPrice, Transaction
from backend.schemas import AccountCreate, InstrumentWrite, PortfolioOperationWrite, StatementLine
from backend.services import accounts_service, portfolio_service as service

END = date(2026, 1, 1)


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def _setup(session):
    """Buy 10 at 100 (fees 10) on 01/01/2024, dividend 50, sell 2 at 120 (fees 5), price 130 at the end."""
    account = accounts_service.create_account(session, AccountCreate(
        name="PEA", type="titres", opening_date=date(2023, 1, 1), opening_balance=5000, has_portfolio=True))
    action = service.create_instrument(session, InstrumentWrite(name="Action A", kind="action"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=action.id, date=date(2024, 1, 1), kind="buy", quantity="10", unit_price="100", fees="10"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=action.id, date=date(2025, 1, 1), kind="sell", quantity="2", unit_price="120", fees="5"))
    session.add(Transaction(account_id=account.id, date=date(2024, 7, 1), amount=50.0, raw_payee="Dividende",
                            payee="Dividende", instrument_id=action.id))
    # A transfer naming the security is no income.
    session.add(Transaction(account_id=account.id, date=date(2024, 8, 1), amount=300.0, raw_payee="Virement",
                            payee="Virement", instrument_id=action.id, is_transfer=True))
    for day, price in ((date(2024, 12, 31), "125"), (date(2025, 12, 1), "118"), (date(2025, 12, 25), "120"), (END, "130")):
        session.add(InstrumentPrice(instrument_id=action.id, date=day, price=D(price)))
    session.commit()
    return account, action


def test_line_has_income_plus_value_and_returns(session):
    account, _ = _setup(session)
    line = service.account_portfolio(session, account.id, END)["lines"][0]
    assert line["value"] == D("1040.00") and line["cost"] == D("808.00")
    assert line["income"] == D("50") and line["gain"] == D("232.00") and line["plus_value"] == D("282.00")
    assert line["rt_total"].quantize(D("0.0001")) == D("0.3119")
    assert D("0.10") < line["rt_annual"] < D("0.20")


def test_period_returns_follow_the_price(session):
    account, _ = _setup(session)
    periods = service.account_portfolio(session, account.id, END)["lines"][0]["periods"]
    # A week back: 25/12/2025 at 120. Four weeks back: 01/12/2025 at 118 (3 days before the start, accepted).
    assert periods["week"].quantize(D("0.0001")) == D("0.0833")
    assert periods["weeks4"].quantize(D("0.0001")) == D("0.1017")
    # The year so far starts on 31/12/2025, the last price before is 25/12/2025.
    assert periods["ytd"].quantize(D("0.0001")) == D("0.0833")
    # One year back (01/01/2025) the price of the sale that day counts: 120.
    assert periods["year1"].quantize(D("0.0001")) == D("0.0833")
    # Three years back the security had no price at all.
    assert periods["years3"] is None


def test_old_price_at_the_start_still_gives_the_period_return(session):
    """C-173: like Money, the last price known before the start counts, however old it is."""
    account, action = _setup(session)
    end = date(2026, 3, 1)
    session.add(InstrumentPrice(instrument_id=action.id, date=end, price=D("140")))
    session.commit()
    periods = service.account_portfolio(session, account.id, end)["lines"][0]["periods"]
    # A week back (22/02/2026) and four weeks back (01/02/2026) the last price is from 01/01/2026: 130.
    assert periods["week"] == (D("140") / D("130") - 1).quantize(D("0.0001"))
    assert periods["weeks4"] == periods["week"]
    assert periods["months3"] is not None


def test_no_price_before_the_start_gives_no_period_return(session):
    """A period stays empty when the security has no price at or before its start (no made-up rate)."""
    account, action = _setup(session)
    end = date(2026, 3, 1)
    session.add(InstrumentPrice(instrument_id=action.id, date=end, price=D("140")))
    session.commit()
    # The first price of the security is its purchase of 01/01/2024: three years back is 01/03/2023.
    assert service.account_portfolio(session, account.id, end)["lines"][0]["periods"]["years3"] is None


def test_bond_updated_every_15_days_matches_money_screen_of_26_11_2026(session):
    """The tester's LCL bond on the Money screen of 26/11/2026 (prices rebuilt from the rates shown).

    40 000 units bought at 1, quoted 1.0385 (value 41 540), prices entered about every 15 days: the
    price at the start of the four weeks (29/10) is 17 days old, the one at the start of the week
    (19/11) 11 days old. Money shows RT semaine 2.8 %, 4 semaines 0.9 %, 3 mois 2.2 %, cumul de
    l'année 2.1 %, an 1.8 %, 3 ans 10.7 % and RT tout 10.7 % (income 2 753.52).
    """
    account = accounts_service.create_account(session, AccountCreate(
        name="CT LCL", type="titres", opening_date=date(2023, 1, 1), opening_balance=50000, has_portfolio=True))
    bond = service.create_instrument(session, InstrumentWrite(name="LCL Obligations 2023 6 ans", kind="obligation"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=bond.id, date=date(2023, 6, 1), kind="buy", quantity="40000", unit_price="1"))
    session.add(Transaction(account_id=account.id, date=date(2025, 6, 30), amount=2753.52, raw_payee="Intérêts",
                            payee="Intérêts", instrument_id=bond.id))
    for day, price in ((date(2023, 11, 20), "0.9382"), (date(2025, 11, 20), "1.0201"), (date(2025, 12, 20), "1.0171"),
                       (date(2026, 8, 20), "1.0161"), (date(2026, 10, 12), "1.0292"), (date(2026, 11, 8), "1.0102"),
                       (date(2026, 11, 26), "1.0385")):
        session.add(InstrumentPrice(instrument_id=bond.id, date=day, price=D(price)))
    session.commit()
    line = service.account_portfolio(session, account.id, date(2026, 11, 26))["lines"][0]
    assert line["value"] == D("41540.00")
    one_decimal = D("0.001")
    periods = {key: rate.quantize(one_decimal) for key, rate in line["periods"].items()}
    assert periods == {"week": D("0.028"), "weeks4": D("0.009"), "months3": D("0.022"), "ytd": D("0.021"),
                       "year1": D("0.018"), "years3": D("0.107")}
    assert line["rt_total"].quantize(one_decimal) == D("0.107")
    totals = service.account_portfolio(session, account.id, date(2026, 11, 26))["totals"]
    assert totals["periods"]["week"].quantize(one_decimal) == D("0.028")


def test_account_totals(session):
    account, _ = _setup(session)
    totals = service.account_portfolio(session, account.id, END)["totals"]
    assert totals["invested"] == D("808.00") and totals["value"] == D("1040.00")
    assert totals["income"] == D("50") and totals["plus_value"] == D("282.00")
    assert totals["rt_total"].quantize(D("0.0001")) == D("0.3119") and totals["partial"] is False
    assert totals["periods"]["week"].quantize(D("0.0001")) == D("0.0833")


def test_unknown_cost_leaves_returns_empty_and_totals_partial(session):
    account, _ = _setup(session)
    other = service.create_instrument(session, InstrumentWrite(name="Fonds sans coût", kind="fonds"))
    service.save_statement(session, account.id, date(2025, 6, 1), [StatementLine(instrument_id=other.id, quantity="5", price="10")])
    portfolio = service.account_portfolio(session, account.id, END)
    line = next(row for row in portfolio["lines"] if row["instrument"]["name"] == "Fonds sans coût")
    assert line["rt_total"] is None and line["rt_annual"] is None and line["plus_value"] is None
    assert portfolio["totals"]["partial"] is True
    assert portfolio["totals"]["rt_total"].quantize(D("0.0001")) == D("0.3119")


def test_empty_account_has_empty_returns(session):
    account = accounts_service.create_account(session, AccountCreate(
        name="PEE", type="titres", opening_date=date(2023, 1, 1), has_portfolio=True))
    totals = service.account_portfolio(session, account.id, END)["totals"]
    assert totals["rt_total"] is None and totals["rt_annual"] is None and totals["value"] == D("0")


def test_list_of_accounts_gives_the_returns(session):
    account, _ = _setup(session)
    row = next(item for item in service.list_portfolio_accounts(session) if item["account_id"] == account.id)
    assert row["plus_value"] is not None and row["rt_total"] is not None


def test_returns_overview_gives_each_open_account_and_a_total_over_all(session):
    """Home Rendements view: one row per open account, a total over every security held (not an average)."""
    account, action = _setup(session)
    other = accounts_service.create_account(session, AccountCreate(
        name="CTO", type="titres", opening_date=date(2023, 1, 1), opening_balance=5000, has_portfolio=True))
    fund = service.create_instrument(session, InstrumentWrite(name="ETF B", kind="etf"))
    service.add_operation(session, other.id, PortfolioOperationWrite(
        instrument_id=fund.id, date=date(2024, 1, 1), kind="buy", quantity="10", unit_price="10"))
    for day, price in ((date(2025, 12, 25), "10"), (END, "11")):
        session.add(InstrumentPrice(instrument_id=fund.id, date=day, price=D(price)))
    closed = accounts_service.create_account(session, AccountCreate(
        name="Clos", type="titres", opening_date=date(2023, 1, 1), has_portfolio=True))
    closed.is_closed = True
    session.add(closed)
    session.commit()
    overview = service.returns_overview(session, END)
    assert [row["account_name"] for row in overview["accounts"]] == ["PEA", "CTO"]
    first, second = (row["totals"] for row in overview["accounts"])
    assert first["periods"]["week"].quantize(D("0.0001")) == D("0.0833")
    assert second["periods"]["week"] == D("0.1")
    # A week: 8 x 120 + 10 x 10 = 1060 at the start, 8 x 130 + 10 x 11 = 1150 at the end.
    totals = overview["totals"]
    assert totals["periods"]["week"] == (D("1150") / D("1060") - 1).quantize(D("0.0001"))
    assert totals["value"] == first["value"] + second["value"]
    assert totals["plus_value"] == first["plus_value"] + second["plus_value"]


def test_future_operation_counts_in_the_flows_as_in_the_value(session):
    account, action = _setup(session)
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=action.id, date=date(2099, 1, 1), kind="buy", quantity="2", unit_price="130"))
    line = service.account_portfolio(session, account.id)["lines"][0]
    # 10 units held; the gain and the total return see the same buys.
    assert line["quantity"] == D("10")
    assert line["rt_total"] == ((D("1300") + D("50") + D("235") - D("1010") - D("260")) / D("1270")).quantize(D("0.0001"))


def test_sold_security_stays_in_the_account_totals(session):
    account, action = _setup(session)
    other = service.create_instrument(session, InstrumentWrite(name="Action B", kind="action"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=other.id, date=date(2024, 1, 1), kind="buy", quantity="10", unit_price="100"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=other.id, date=date(2025, 1, 1), kind="sell", quantity="10", unit_price="200"))
    session.add(Transaction(account_id=account.id, date=date(2024, 6, 1), amount=40.0, raw_payee="Dividende",
                            payee="Dividende", instrument_id=other.id))
    session.commit()
    portfolio = service.account_portfolio(session, account.id, END)
    assert [line["instrument"]["name"] for line in portfolio["lines"]] == ["Action A"]
    totals = portfolio["totals"]
    # A: put in 1010, out 50 + 235, value 1040. B: put in 1000, out 2000 + 40.
    assert totals["rt_total"] == ((D("1040") + D("285") + D("2040") - D("2010")) / D("2010")).quantize(D("0.0001"))
    assert totals["income"] == D("90")
    assert totals["plus_value"] == D("282.00") + D("1040")


def test_cash_fees_of_a_security_are_a_loss_not_money_put_in(session):
    """C-158: 1 000 bought, 50 of fees paid in cash, still worth 1 000: -5 %, not -4,76 %."""
    account = accounts_service.create_account(session, AccountCreate(
        name="CT", type="titres", opening_date=date(2023, 1, 1), opening_balance=5000, has_portfolio=True))
    action = service.create_instrument(session, InstrumentWrite(name="Action F", kind="action"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=action.id, date=date(2025, 6, 1), kind="buy", quantity="10", unit_price="100"))
    session.add(Transaction(account_id=account.id, date=date(2025, 6, 2), amount=-50.0, raw_payee="Frais",
                            payee="Frais", instrument_id=action.id))
    session.add(InstrumentPrice(instrument_id=action.id, date=END, price=D("100")))
    session.commit()
    line = service.account_portfolio(session, account.id, END)["lines"][0]
    assert line["rt_total"] == D("-0.0500")


def test_total_income_plus_gain_equals_plus_value_with_unknown_cost_and_sold(session):
    """C-161: the total row adds up even with a line at an unknown cost and a security sold."""
    account, _ = _setup(session)
    unknown = service.create_instrument(session, InstrumentWrite(name="Fonds sans coût", kind="fonds"))
    service.save_statement(session, account.id, date(2025, 6, 1), [StatementLine(instrument_id=unknown.id, quantity="5", price="10")])
    session.add(Transaction(account_id=account.id, date=date(2025, 7, 1), amount=7.0, raw_payee="Coupon",
                            payee="Coupon", instrument_id=unknown.id))
    sold = service.create_instrument(session, InstrumentWrite(name="Action B", kind="action"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=sold.id, date=date(2024, 1, 1), kind="buy", quantity="10", unit_price="100"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=sold.id, date=date(2025, 1, 1), kind="sell", quantity="10", unit_price="200"))
    session.commit()
    totals = service.account_portfolio(session, account.id, END)["totals"]
    assert totals["partial"] is True
    assert totals["income"] == D("50")
    assert totals["sold_gain"] == D("1000")
    assert totals["income"] + totals["gain"] == totals["plus_value"]


def test_groups_give_subtotals_per_kind_in_screen_order(session):
    """Option "Grouper par type": one subtotal per kind held, actions before ETF before "autre"."""
    account, _ = _setup(session)
    etf = service.create_instrument(session, InstrumentWrite(name="ETF Monde", kind="etf"))
    other = service.create_instrument(session, InstrumentWrite(name="Divers", kind="autre"))
    for instrument, price in ((etf, "50"), (other, "20")):
        service.add_operation(session, account.id, PortfolioOperationWrite(
            instrument_id=instrument.id, date=date(2024, 1, 1), kind="buy", quantity="4", unit_price=price))
        session.add(InstrumentPrice(instrument_id=instrument.id, date=END, price=D(price) * 2))
    session.commit()
    portfolio = service.account_portfolio(session, account.id, END)
    groups = portfolio["groups"]
    assert [group["kind"] for group in groups] == ["action", "etf", "autre"]
    action, fund, rest = (group["totals"] for group in groups)
    assert action["value"] == D("1040.00") and action["plus_value"] == D("282.00")
    assert action["rt_total"].quantize(D("0.0001")) == D("0.3119")
    assert fund["value"] == D("400") and fund["rt_total"] == D("1") and fund["rt_annual"] is not None
    assert rest["value"] == D("160")
    assert sum((group["totals"]["value"] for group in groups), D("0")) == portfolio["totals"]["value"]


def test_groups_leave_sold_securities_out(session):
    """A security sold in full has no line: it stays in the account total, not in its kind's group."""
    account, action = _setup(session)
    other = service.create_instrument(session, InstrumentWrite(name="Action B", kind="action"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=other.id, date=date(2024, 1, 1), kind="buy", quantity="10", unit_price="100"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=other.id, date=date(2025, 1, 1), kind="sell", quantity="10", unit_price="200"))
    portfolio = service.account_portfolio(session, account.id, END)
    [group] = portfolio["groups"]
    assert group["totals"]["plus_value"] == D("282.00") and group["totals"]["sold_plus_value"] is None
    assert portfolio["totals"]["plus_value"] == D("282.00") + D("1000")


def test_empty_account_has_no_group(session):
    account = accounts_service.create_account(session, AccountCreate(
        name="PEE", type="titres", opening_date=date(2023, 1, 1), has_portfolio=True))
    assert service.account_portfolio(session, account.id, END)["groups"] == []


def test_a_mistyped_year_on_a_purchase_does_not_break_the_screens(session):
    """1925 typed for 2025: the annual rate is a small one over a century, not a division by zero."""
    account = accounts_service.create_account(session, AccountCreate(
        name="PEA", type="titres", opening_date=date(1900, 1, 1), opening_balance=0, has_portfolio=True))
    action = service.create_instrument(session, InstrumentWrite(name="A"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=action.id, date=date(1925, 1, 1), kind="buy", quantity="1", unit_price="10"))
    session.add(InstrumentPrice(instrument_id=action.id, date=END, price=D("1000")))
    session.commit()
    # 10 became 1000 in 36890 days, 101.07 years of 365 days: 100 ** (1 / 101.07) - 1 = 4.66 %.
    assert service.account_portfolio(session, account.id, END)["lines"][0]["rt_annual"] == D("0.0466")
    assert service.list_portfolio_accounts(session)[0]["rt_annual"] is not None


def test_dividends_of_a_sold_position_of_unknown_cost_are_not_counted_as_a_loss(session):
    """A starting position without cost, a dividend, then everything sold: the gain is unknown, not -50."""
    account = accounts_service.create_account(session, AccountCreate(
        name="PEA", type="titres", opening_date=date(2023, 1, 1), opening_balance=0, has_portfolio=True))
    action = service.create_instrument(session, InstrumentWrite(name="A"))
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=action.id, date=date(2024, 1, 1), kind="statement", quantity="10"))
    session.add(Transaction(account_id=account.id, date=date(2024, 6, 1), amount=50.0, raw_payee="Dividende",
                            payee="Dividende", instrument_id=action.id))
    session.commit()
    service.add_operation(session, account.id, PortfolioOperationWrite(
        instrument_id=action.id, date=date(2025, 1, 1), kind="sell", quantity="10", unit_price="20"))
    totals = service.account_portfolio(session, account.id, END)["totals"]
    assert (totals["income"], totals["gain"], totals["plus_value"]) == (D("50"), D("0"), D("50"))
