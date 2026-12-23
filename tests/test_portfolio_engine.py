"""Portfolio arithmetic, checked against amounts read in Microsoft Money."""

from datetime import date
from decimal import Decimal as D

import pytest

from backend.models import InstrumentPrice, PortfolioOperation
from backend.services.portfolio_engine import (
    NegativeQuantity,
    Position,
    cash_effect,
    holding_value,
    line_value,
    price_at,
    replay,
    replay_at_dates,
)

_next_id = iter(range(1, 10_000))


def op(kind, day, quantity, price=None, fees="0", cost=None, instrument=1):
    return PortfolioOperation(
        id=next(_next_id), account_id=1, instrument_id=instrument, date=day, kind=kind,
        quantity=D(quantity), unit_price=None if price is None else D(price), fees=D(fees),
        cost=None if cost is None else D(cost),
    )


def sept(day):
    return date(2026, 9, day)


def test_money_case_385():
    ops = [op("buy", sept(1), "32", "12", "1")]
    assert replay(ops)[1] == Position(D("32"), D("385"))
    assert cash_effect(ops) == D("-385")
    assert line_value(D("32"), D("12")) == D("384.00")


def buy_and_sell():
    return [op("buy", sept(2), "100", "10", "2"), op("sell", sept(5), "11", "12", "3")]


def test_sale_reduces_cost_pro_rata():
    ops = buy_and_sell()
    assert replay(ops)[1] == Position(D("89"), D("891.78"))
    assert cash_effect(ops) == D("-873")


def test_selling_everything_leaves_no_cost():
    ops = [op("buy", sept(2), "3", "10", "1"), op("sell", sept(3), "3", "12")]
    assert replay(ops)[1] == Position(D("0"), D("0"))


def test_statement_replaces_quantity_and_keeps_cost():
    ops = [*buy_and_sell(), op("statement", sept(6), "94")]
    assert replay(ops)[1] == Position(D("94"), D("891.78"))
    assert cash_effect(ops) == D("-873")


def test_statement_with_cost():
    assert replay([*buy_and_sell(), op("statement", sept(6), "90", cost="868.78")])[1] == Position(D("90"), D("868.78"))


def test_statement_zero_clears_cost():
    assert replay([*buy_and_sell(), op("statement", sept(6), "0")])[1] == Position(D("0"), D("0"))


def test_statement_wins_over_earlier_buy_added_later():
    ops = [op("statement", sept(10), "94", cost="900"), op("buy", sept(1), "50", "10")]
    assert replay(ops)[1].quantity == D("94")


def test_same_day_order_is_buy_sell_statement():
    ops = [op("statement", sept(1), "7"), op("sell", sept(1), "2", "10"), op("buy", sept(1), "5", "10")]
    assert replay(ops)[1].quantity == D("7")


def test_last_statement_of_the_day_wins():
    assert replay([op("statement", sept(1), "7"), op("statement", sept(1), "8")])[1].quantity == D("8")


def test_sale_before_buy_raises():
    with pytest.raises(NegativeQuantity) as error:
        replay([op("buy", sept(5), "10", "1"), op("sell", sept(4), "1", "1")])
    assert (error.value.instrument_id, error.value.date) == (1, sept(4))


def test_as_of_ignores_later_operations():
    ops = buy_and_sell()
    assert replay(ops, sept(4))[1].quantity == D("100")
    assert cash_effect(ops, sept(4)) == D("-1002")
    assert replay(ops, sept(1)) == {}


def test_instruments_do_not_mix():
    result = replay([op("buy", sept(1), "1", "10"), op("buy", sept(1), "2", "10", instrument=2)])
    assert (result[1].quantity, result[2].quantity) == (D("1"), D("2"))


def test_fractional_value():
    assert line_value(D("12.3456"), D("50")) == D("617.28")
    assert line_value(D("1"), D("0.005")) == D("0.01")


def test_entered_price_beats_operation_price_same_day():
    ops = [op("buy", sept(1), "1", "10")]
    prices = [InstrumentPrice(id=1, instrument_id=1, date=sept(1), price=D("11"))]
    assert price_at(1, prices, ops) == (sept(1), D("11"))


def test_latest_price_up_to_the_date():
    ops = [op("sell", sept(5), "1", "12")]
    prices = [InstrumentPrice(id=1, instrument_id=1, date=sept(1), price=D("11"))]
    assert price_at(1, prices, ops) == (sept(5), D("12"))
    assert price_at(1, prices, ops, sept(4)) == (sept(1), D("11"))


def test_last_operation_of_the_day_gives_the_price():
    assert price_at(1, [], [op("buy", sept(1), "1", "10"), op("buy", sept(1), "1", "11")]) == (sept(1), D("11"))


def test_no_price_returns_none():
    assert price_at(1, [], [op("statement", sept(1), "5")]) is None
    assert price_at(2, [], [op("buy", sept(1), "5", "1")]) is None


def test_replay_at_dates_matches_replay_in_any_order():
    ops = [*buy_and_sell(), op("statement", sept(6), "90")]
    dates = [None, sept(1), sept(6), sept(4), sept(4)]
    assert replay_at_dates(ops, dates) == [(replay(ops, day), cash_effect(ops, day)) for day in dates]


def test_holding_value_rules():
    held = Position(D("10"), D("95"))
    assert holding_value(held, "action", D("12")) == D("120.00")
    assert holding_value(held, "action", None) == D("95.00")
    assert holding_value(Position(D("1234.56"), D("1000")), "fonds_euros", D("9")) == D("1234.56")
    assert holding_value(held, "action", D("0")) == D("0.00")
