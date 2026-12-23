"""Gains and losses of securities: events computed from prices and the journal (portfolio_gains)."""

from datetime import date
from decimal import Decimal as D

import pytest

from backend.models import InstrumentPrice, PortfolioOperation
from backend.services.portfolio_engine import NegativeQuantity, PriceBook
from backend.services.portfolio_gains import account_gain_events

_next_id = iter(range(1, 100_000))
END = date(2026, 12, 31)


def op(kind, day, quantity, price=None, fees="0", cost=None, instrument=1, account=1):
    """One journal line, saved-like (it has an id)."""
    return PortfolioOperation(
        id=next(_next_id), account_id=account, instrument_id=instrument, date=day, kind=kind,
        quantity=D(quantity), unit_price=None if price is None else D(price), fees=D(fees),
        cost=None if cost is None else D(cost),
    )


def price(day, value, instrument=1, source="manual"):
    return InstrumentPrice(id=next(_next_id), instrument_id=instrument, date=day, price=D(value), source=source)


def jan(day):
    return date(2026, 1, day)


def feb(day):
    return date(2026, 2, day)


def events(journal, prices=(), kinds=None, start=None, end=END, all_operations=None):
    """Events of the account of the journal; the price book also sees all_operations (other accounts)."""
    prices = list(prices)
    book = PriceBook(prices, all_operations if all_operations is not None else journal)
    sources = {(row.instrument_id, row.date): row.source for row in prices}
    return account_gain_events(journal, book, kinds or {1: "action", 2: "action"}, sources, start, end)


def effects(journal, prices=(), **kwargs):
    return [(event.date, event.effect, event.cause) for event in events(journal, prices, **kwargs)]


def test_new_price_alone():
    found = events([op("buy", jan(10), "10", "100")], [price(jan(31), "110")])
    assert [(e.date, e.effect, e.cause) for e in found] == [(jan(31), D("100.00"), "price")]
    event = found[0]
    assert (event.previous_price, event.previous_price_date) == (D("100"), jan(10))
    assert (event.price, event.price_date, event.price_source) == (D("110"), jan(31), "manual")
    assert (event.quantity_before, event.quantity_after) == (D("10"), D("10"))
    assert event.operation_id is None and event.account_id == 1 and event.instrument_id == 1


def test_buy_at_price_without_fees_is_neutral():
    assert effects([op("buy", jan(10), "10", "100")]) == []


def test_buy_fees_are_a_loss():
    buy = op("buy", jan(10), "10", "100", fees="5")
    found = events([buy])
    assert [(e.date, e.effect, e.cause) for e in found] == [(jan(10), D("-5.00"), "buy")]
    assert found[0].operation_id == buy.id
    assert found[0].price_source == "trade"


def test_price_entered_on_a_buy_day():
    assert effects([op("buy", jan(10), "10", "100")], [price(jan(10), "102")]) == [(jan(10), D("20.00"), "buy")]


def test_sale_with_gain():
    journal = [op("buy", jan(10), "10", "100"), op("sell", feb(15), "10", "120", fees="2")]
    assert effects(journal, [price(jan(31), "110")]) == [
        (jan(31), D("100.00"), "price"), (feb(15), D("98.00"), "sell")]


def test_sale_with_loss():
    journal = [op("buy", jan(10), "10", "100"), op("sell", feb(15), "10", "100")]
    assert effects(journal, [price(jan(31), "110")]) == [
        (jan(31), D("100.00"), "price"), (feb(15), D("-100.00"), "sell")]


def test_starting_statement_is_neutral():
    journal = [op("statement", jan(5), "100")]
    assert effects(journal, [price(jan(5), "26"), price(feb(1), "27")]) == [(feb(1), D("100.00"), "price")]


def test_statement_after_full_sale_is_neutral():
    journal = [op("buy", jan(10), "10", "100"), op("sell", jan(20), "10", "100"), op("statement", feb(10), "5")]
    assert effects(journal, [price(feb(10), "150")]) == []


def test_statement_adding_units_without_cost_is_a_gain():
    journal = [op("statement", jan(5), "10000", cost="10000"), op("statement", feb(5), "10250")]
    assert effects(journal, kinds={1: "fonds_euros"}) == [(feb(5), D("250.00"), "statement")]


def test_statement_with_a_payment_counts_only_the_gain():
    journal = [op("statement", jan(5), "10000", cost="10000"), op("statement", feb(5), "11250", cost="11000")]
    assert effects(journal, kinds={1: "fonds_euros"}) == [(feb(5), D("250.00"), "statement")]


def test_filling_in_the_cost_is_no_loss():
    """Same units, a cost given at last (imported or added without cost): nothing changed in value."""
    journal = [op("statement", jan(5), "100"), op("statement", feb(5), "100", cost="5000")]
    assert effects(journal, [price(jan(5), "60")]) == []


def test_correcting_the_cost_is_no_loss():
    journal = [op("statement", jan(5), "100", cost="5000"), op("statement", feb(5), "100", cost="5500")]
    assert effects(journal, [price(jan(5), "60")]) == []


def test_units_added_with_a_cost_after_an_unknown_cost_count_as_units():
    """The money put in cannot be told from a first known cost: the added units count, as without cost."""
    journal = [op("statement", jan(5), "100"), op("statement", feb(5), "110", cost="6600")]
    assert effects(journal, [price(jan(5), "60")]) == [(feb(5), D("600.00"), "statement")]


def test_statement_removing_units_is_a_loss():
    journal = [op("statement", jan(5), "100"), op("statement", feb(5), "95")]
    assert effects(journal, [price(jan(5), "10")]) == [(feb(5), D("-50.00"), "statement")]


def test_statement_to_zero_without_cost_loses_the_value():
    journal = [op("statement", jan(5), "100"), op("statement", feb(5), "0")]
    assert effects(journal, [price(jan(5), "10")]) == [(feb(5), D("-1000.00"), "statement")]


def test_unpriced_security_gains_only_on_sale():
    journal = [op("statement", jan(5), "10", cost="500"), op("sell", feb(5), "10", "60")]
    assert effects(journal) == [(feb(5), D("100.00"), "sell")]


def test_first_price_of_a_holding_at_unknown_cost_is_neutral():
    """A statement without cost nor price is worth 0: its first price values it, it is no gain."""
    journal = [op("statement", jan(5), "100")]
    assert effects(journal, [price(feb(1), "26.4"), price(date(2026, 3, 1), "27")]) == [
        (date(2026, 3, 1), D("60.00"), "price")]


def test_first_price_of_a_holding_at_known_cost_is_neutral():
    """I-170, rule 2: units entered with a cost but no price, valued at cost, then priced: no gain that day."""
    journal = [op("statement", jan(5), "10", cost="500")]
    assert effects(journal, [price(feb(1), "60"), price(feb(20), "66")]) == [(feb(20), D("60.00"), "price")]


def test_first_price_that_is_the_sale_price_keeps_price_minus_cost():
    """I-170: the exception, a sale on the first price day gives price minus cost."""
    journal = [op("statement", jan(5), "100", cost="5000"), op("sell", feb(5), "100", "80")]
    assert effects(journal) == [(feb(5), D("3000.00"), "sell")]


def test_first_price_of_another_account_sale_is_neutral_here():
    """The sale of the same security in another account values these units: no gain here."""
    mine = [op("statement", jan(5), "10", cost="500", account=1)]
    theirs = [op("statement", jan(6), "1", account=2), op("sell", feb(5), "1", "70", account=2)]
    assert effects(mine, all_operations=mine + theirs) == []


def test_bond_quoted_in_percent():
    journal = [op("buy", jan(10), "1000", "1.02", fees="4")]
    assert effects(journal, [price(feb(2), "1.035")], kinds={1: "obligation"}) == [
        (jan(10), D("-4.00"), "buy"), (feb(2), D("15.00"), "price")]


def test_two_accounts_same_security():
    first = [op("buy", jan(10), "10", "100", account=1)]
    second = [op("buy", jan(12), "5", "100", account=2)]
    everything = first + second
    prices = [price(jan(31), "110")]
    assert effects(first, prices, all_operations=everything) == [(jan(31), D("100.00"), "price")]
    found = events(second, prices, all_operations=everything)
    assert [(e.account_id, e.date, e.effect) for e in found] == [(2, jan(31), D("50.00"))]


def test_trade_price_in_another_account_counts_that_day():
    mine = [op("buy", jan(10), "10", "100", account=1)]
    theirs = [op("buy", feb(10), "1", "130", account=2)]
    found = events(mine, all_operations=mine + theirs)
    assert [(e.date, e.effect, e.cause, e.price_source) for e in found] == [(feb(10), D("300.00"), "price", "trade")]


def test_event_carries_the_date_of_its_price():
    journal = [op("statement", jan(5), "100"), op("statement", feb(5), "110")]
    event = events(journal, [price(jan(5), "10")])[0]
    assert (event.date, event.price_date, event.price) == (feb(5), jan(5), D("10"))
    assert (event.quantity_before, event.quantity_after) == (D("100"), D("110"))


def test_period_starting_after_history():
    journal = [op("buy", jan(10), "10", "100", fees="5")]
    prices = [price(jan(31), "110"), price(date(2026, 3, 31), "115")]
    assert effects(journal, prices, start=date(2026, 3, 1)) == [(date(2026, 3, 31), D("50.00"), "price")]


def test_events_after_the_end_are_left_out():
    journal = [op("buy", jan(10), "10", "100")]
    assert effects(journal, [price(jan(31), "110")], end=jan(30)) == []


def test_buy_on_a_day_with_an_entered_price_says_so_and_splits_the_effect():
    """I-191: one line for the buy and the price of the day, flagged, with the three parts of its effect."""
    journal = [op("buy", jan(10), "10", "100"), op("buy", feb(10), "6", "109", fees="2")]
    [event] = events(journal, [price(feb(10), "110", source="yahoo")])
    assert (event.cause, event.entered_price, event.price_source) == ("buy", True, "yahoo")
    # 10 held from 100 to 110, 6 bought at 109 worth 110, 2 of fees.
    assert (event.held_effect, event.trade_effect, event.fees_effect) == (D("100.00"), D("6.00"), D("-2.00"))
    assert event.effect == D("104.00")


def test_buy_valued_by_its_own_price_has_no_entered_price():
    journal = [op("buy", jan(10), "10", "100"), op("buy", feb(10), "6", "109", fees="2")]
    [event] = events(journal)
    assert (event.cause, event.entered_price, event.price_source) == ("buy", False, "trade")
    assert (event.held_effect, event.trade_effect, event.fees_effect) == (D("90.00"), D("0.00"), D("-2.00"))


def test_sale_above_the_entered_price_splits_the_effect():
    journal = [op("buy", jan(10), "10", "100"), op("sell", feb(10), "4", "112", fees="3")]
    [event] = events(journal, [price(feb(10), "110")])
    assert (event.cause, event.entered_price) == ("sell", True)
    # 10 held from 100 to 110, 4 sold 2 above the price of the day, 3 of fees.
    assert (event.held_effect, event.trade_effect, event.fees_effect) == (D("100.00"), D("8.00"), D("-3.00"))
    assert event.effect == D("105.00")


def test_price_alone_is_all_held_effect():
    [event] = events([op("buy", jan(10), "10", "100")], [price(jan(31), "110")])
    assert (event.cause, event.entered_price) == ("price", False)
    assert (event.held_effect, event.trade_effect, event.fees_effect) == (D("100.00"), D("0.00"), D("0"))


def test_statement_never_claims_an_entered_price():
    """A statement writes its own price that day: the price is part of the statement."""
    journal = [op("statement", jan(5), "100"), op("statement", feb(5), "110")]
    [event] = events(journal, [price(jan(5), "10"), price(feb(5), "11")])
    assert (event.cause, event.entered_price) == ("statement", False)
    # 100 held from 10 to 11, 10 units added without money.
    assert (event.held_effect, event.trade_effect, event.fees_effect) == (D("100.00"), D("110.00"), D("0"))


def test_two_securities_are_sorted_by_date_then_security():
    journal = [op("buy", jan(10), "10", "100", instrument=2), op("buy", jan(10), "1", "50", instrument=1)]
    prices = [price(jan(31), "110", instrument=2), price(jan(31), "60", instrument=1)]
    assert [(e.instrument_id, e.effect) for e in events(journal, prices)] == [(1, D("10.00")), (2, D("100.00"))]


def test_sale_beyond_holdings_raises():
    with pytest.raises(NegativeQuantity):
        events([op("buy", jan(10), "1", "100"), op("sell", jan(20), "2", "100")])


# ---- Loading from the database, and the control property ----

from datetime import timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

from sqlmodel import Session, SQLModel, create_engine  # noqa: E402

from backend.models import Transaction  # noqa: E402
from backend.schemas import DatedPrice  # noqa: E402
from backend.services import portfolio_service  # noqa: E402
from backend.services.balances import portfolio_values  # noqa: E402
from backend.services.portfolio_gains import load_gain_events  # noqa: E402
from tests.e2e import seed  # noqa: E402
from tests.test_portfolio_service import make_account, make_instrument, trade  # noqa: E402


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def set_price(session, instrument, day, value):
    portfolio_service.set_dated_prices(session, [DatedPrice(instrument_id=instrument.id, date=day, price=D(value))], "manual")


def securities_change(session, account_id, start, end):
    """What the securities add to the balance at the end of `end`, minus at the end of the day before `start`."""
    before, after = portfolio_values(session, [start - timedelta(days=1), end]).get(account_id, [0.0, 0.0])
    return D(str(round(after, 2))) - D(str(round(before, 2)))


def total_effect(events_found, account_id):
    return sum((event.effect for event in events_found if event.account_id == account_id), D("0"))


def build_two_accounts(session):
    """Account A: buy with fees, prices, a sale, a euro fund with a payment, a starting position.

    Account B buys the same share on 01/03, which gives A a price that day. Contributions of
    statements in A: 1000 (euro fund starts, 05/02), 200 (payment declared, 10/04), 1000 (Z starts, 20/05).
    """
    a = make_account(session, "A")
    b = make_account(session, "B")
    x = make_instrument(session, "Action X")
    y = make_instrument(session, "Fonds euros Y", kind="fonds_euros")
    z = make_instrument(session, "Action Z")
    for account, payload in (
        (a, trade(x, "buy", jan(10), "10", "100", "5")),
        (a, trade(y, "statement", feb(5), "1000", cost="1000")),
        (b, trade(x, "buy", date(2026, 3, 1), "3", "100")),
        (a, trade(x, "sell", date(2026, 3, 15), "4", "120", "2")),
        (a, trade(y, "statement", date(2026, 4, 10), "1300", cost="1200")),
        (a, trade(z, "statement", date(2026, 5, 20), "50")),
    ):
        portfolio_service.add_operation(session, account.id, payload)
    set_price(session, x, jan(31), "110")
    set_price(session, x, date(2026, 4, 30), "105")
    set_price(session, z, date(2026, 5, 20), "20")
    set_price(session, z, date(2026, 6, 30), "22")
    return a, b


def test_control_property_on_built_journals(session):
    a, b = build_two_accounts(session)
    contributions = {(jan(1), END): {a.id: D("2200"), b.id: D("0")},
                     (date(2026, 3, 1), date(2026, 5, 31)): {a.id: D("1200"), b.id: D("0")}}
    for (start, end), expected in contributions.items():
        found = load_gain_events(session, start, end)
        assert found, (start, end)
        for account_id, contribution in expected.items():
            assert total_effect(found, account_id) == securities_change(session, account_id, start, end) - contribution


def test_control_property_on_the_demo_securities(session):
    """The securities of the end-to-end base (tests/e2e/seed.py), replayed through the service.

    Contributions: the euro fund starts at 3 000 (CT, 05/01/2024); the FCPE, entered without
    cost nor price on 02/01/2025, is valued by its first price on 26/11/2025 (100 x 26.4).
    """
    accounts = {name: make_account(session, name, opening_date=date(2024, 1, 1)) for name in (seed.PEA, seed.CT)}
    instruments = {name: make_instrument(session, **body) for name, body in seed.INSTRUMENTS.items()}
    for account, name, body in seed.OPERATIONS:
        portfolio_service.add_operation(session, accounts[account].id, trade(
            instruments[name], body["kind"], date.fromisoformat(body["date"]), body["quantity"],
            body.get("unit_price"), body.get("fees", "0"), body.get("cost")))
    portfolio_service.set_dated_prices(session, [
        DatedPrice(instrument_id=instruments[name].id, date=date.fromisoformat(day), price=D(value))
        for name, rows in seed.PRICES.items() for day, value in rows], "manual")
    periods = {(date(2024, 1, 1), date(2026, 11, 26)): {seed.PEA: D("2640.00"), seed.CT: D("3000")},
               (date(2026, 1, 1), date(2026, 11, 26)): {seed.PEA: D("0"), seed.CT: D("0")}}
    for (start, end), expected in periods.items():
        found = load_gain_events(session, start, end)
        for name, contribution in expected.items():
            account_id = accounts[name].id
            assert total_effect(found, account_id) == securities_change(session, account_id, start, end) - contribution


def test_account_filter(session):
    a, b = build_two_accounts(session)
    assert {event.account_id for event in load_gain_events(session, None, END, [a.id])} == {a.id}
    assert load_gain_events(session, None, END, []) == []
    assert {event.account_id for event in load_gain_events(session, None, END)} == {a.id, b.id}


def test_closed_account_stops_after_its_last_activity_month(session):
    account = make_account(session, "Clos")
    x = make_instrument(session, "Action X")
    portfolio_service.add_operation(session, account.id, trade(x, "buy", date(2026, 3, 10), "10", "100"))
    set_price(session, x, date(2026, 3, 31), "110")
    set_price(session, x, date(2026, 5, 31), "120")
    account.is_closed = True
    session.add(account)
    session.commit()
    assert [event.date for event in load_gain_events(session, None, END)] == [date(2026, 3, 31)]
    # An operation in May keeps May in its history.
    session.add(Transaction(account_id=account.id, date=date(2026, 5, 2), amount=-1, raw_payee="x", payee="x"))
    session.commit()
    assert [event.date for event in load_gain_events(session, None, END)] == [date(2026, 3, 31), date(2026, 5, 31)]


def test_impossible_sale_skips_only_that_account(session, caplog):
    a, b = build_two_accounts(session)
    session.add(PortfolioOperation(account_id=b.id, instrument_id=1, date=date(2026, 6, 1), kind="sell",
                                   quantity=D("99"), unit_price=D("100"), fees=D("0")))
    session.commit()
    found = load_gain_events(session, None, END)
    assert {event.account_id for event in found} == {a.id}
    assert "B" in caplog.text or str(b.id) in caplog.text


def test_no_securities_gives_no_event(session):
    assert load_gain_events(session, None, END) == []
