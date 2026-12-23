"""Returns of a security (lot 5): dated cash flows, total return, annual return, price performance.

Figures are invented. The formulas were checked against real Money screens outside the
repository: total return and annual return (internal rate of return) gave Money's figures.
"""

from datetime import date
from decimal import Decimal

import pytest

from backend.models import PortfolioOperation
from backend.services.portfolio_returns import (
    Flow,
    annual_return,
    instrument_flows,
    price_performance,
    total_return,
)

D = Decimal


def _op(day, kind, quantity, price=None, fees="0", cost=None, op_id=None):
    return PortfolioOperation(
        id=op_id, account_id=1, instrument_id=1, date=day, kind=kind, quantity=D(quantity),
        unit_price=None if price is None else D(price), fees=D(fees), cost=None if cost is None else D(cost),
    )


def _story():
    """Buy 10 at 100 (fees 10), a dividend of 50, sell 2 at 120 (fees 5)."""
    operations = [
        _op(date(2024, 1, 1), "buy", "10", "100", "10", op_id=1),
        _op(date(2025, 1, 1), "sell", "2", "120", "5", op_id=2),
    ]
    incomes = [Flow(date(2024, 7, 1), D("50"))]
    return operations, incomes


def test_flows_of_buys_sales_and_incomes():
    operations, incomes = _story()
    flows = instrument_flows(operations, incomes, date(2026, 1, 1))
    assert flows == [Flow(date(2024, 1, 1), D("-1010")), Flow(date(2024, 7, 1), D("50")), Flow(date(2025, 1, 1), D("235"))]


def test_total_return_counts_value_sales_and_incomes_against_what_was_put_in():
    operations, incomes = _story()
    flows = instrument_flows(operations, incomes, date(2026, 1, 1))
    # (1 040 + 50 + 235 - 1 010) / 1 010
    assert total_return(flows, D("1040")).quantize(D("0.0001")) == D("0.3119")


def test_annual_return_is_the_internal_rate_of_return():
    flows = [Flow(date(2025, 1, 1), D("-1000"))]
    assert annual_return(flows, D("1100"), date(2026, 1, 1)) == D("0.1000")


def test_annual_return_with_several_flows():
    operations, incomes = _story()
    flows = instrument_flows(operations, incomes, date(2026, 1, 1))
    rate = annual_return(flows, D("1040"), date(2026, 1, 1))
    # Discounting every flow at that rate gives zero.
    t0 = date(2024, 1, 1)
    npv = sum(float(f.amount) / (1 + float(rate)) ** ((f.day - t0).days / 365) for f in flows)
    npv += 1040 / (1 + float(rate)) ** ((date(2026, 1, 1) - t0).days / 365)
    assert abs(npv) < 1 and D("0.10") < rate < D("0.20")


def test_no_annual_return_under_one_year():
    flows = [Flow(date(2025, 6, 1), D("-1000"))]
    assert annual_return(flows, D("1100"), date(2026, 1, 1)) is None


def test_statement_with_a_cost_is_money_put_in():
    operations = [_op(date(2024, 1, 1), "statement", "10", cost="900", op_id=1)]
    assert instrument_flows(operations, [], date(2026, 1, 1)) == [Flow(date(2024, 1, 1), D("-900"))]


def test_statement_without_cost_gives_no_return():
    operations = [_op(date(2024, 1, 1), "statement", "10", op_id=1)]
    assert instrument_flows(operations, [], date(2026, 1, 1)) is None


def test_free_units_and_units_taken_for_fees_are_no_flow():
    operations = [
        _op(date(2024, 1, 1), "buy", "10", "100", op_id=1),
        _op(date(2024, 6, 1), "statement", "11", op_id=2),
        _op(date(2025, 6, 1), "statement", "10.5", op_id=3),
    ]
    assert instrument_flows(operations, [], date(2026, 1, 1)) == [Flow(date(2024, 1, 1), D("-1000"))]


def test_flows_after_the_end_are_left_out():
    operations, incomes = _story()
    flows = instrument_flows(operations, incomes, date(2024, 6, 30))
    assert flows == [Flow(date(2024, 1, 1), D("-1010"))]


@pytest.mark.parametrize("flows", [[], [Flow(date(2024, 1, 1), D("50"))]])
def test_nothing_put_in_gives_no_return(flows):
    assert total_return(flows, D("100")) is None
    assert annual_return(flows, D("100"), date(2026, 1, 1)) is None


def test_all_value_lost_is_minus_100_percent():
    flows = [Flow(date(2024, 1, 1), D("-1000"))]
    assert total_return(flows, D("0")) == D("-1")


def test_price_performance():
    assert price_performance(D("100"), D("110")) == D("0.1000")
    assert price_performance(None, D("110")) is None
    assert price_performance(D("0"), D("110")) is None


def test_sale_of_units_with_unknown_cost_is_left_out_of_the_flows():
    # 100 units with no cost, all sold, then 10 bought at 100: only the new buy is money put in.
    operations = [
        _op(date(2020, 1, 1), "statement", "100", op_id=1),
        _op(date(2021, 1, 1), "sell", "100", "50", op_id=2),
        _op(date(2022, 1, 1), "buy", "10", "100", op_id=3),
    ]
    incomes = [Flow(date(2020, 6, 1), D("30")), Flow(date(2022, 6, 1), D("20"))]
    flows = instrument_flows(operations, incomes, date(2023, 1, 1))
    assert flows == [Flow(date(2022, 1, 1), D("-1000")), Flow(date(2022, 6, 1), D("20"))]
    assert total_return(flows, D("1000")) == D("0.0200")
