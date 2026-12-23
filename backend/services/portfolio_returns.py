"""Returns of the securities (lot 5), without any database access.

The money of a security is a list of dated flows: what was put in is negative (buys, fees
included, and the cost of a starting position), what came out is positive (sales net of fees,
incomes). From those flows and the value at the end:

- total return = (value + everything that came out - everything put in) / everything put in;
- annual return = internal rate of return of the flows and of the final value (365-day years),
  only for a history of at least one year: annualizing a few weeks would show absurd rates.

Both formulas give the figures of Money's portfolio screens, checked on real data outside the
repository. Units given or taken without money (free units, management fees paid in units) are
no flow: they show in the value. A statement without cost makes the money unknown: no return.

Fees paid in cash and tied to the security (a bank transaction naming it) lower the result but
are not money put in: 1 000 bought, 50 of such fees and a value of 1 000 give -5 %, not
-50 / 1 050 (decision of the user, C-158). Fees of a buy itself stay part of what it cost.
"""

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from backend.models import PortfolioOperation
from backend.services.portfolio_engine import ZERO, Position, apply_operation, line_value, ordered

MIN_ANNUAL_DAYS = 365
RATE_PLACES = Decimal("0.0001")


@dataclass(frozen=True)
class Flow:
    """Money of a security on one day: negative put in, positive taken out.

    put_in is False for the cash incomes and expenses of the security (dividends, fees paid in
    cash): they count in the result and in the annual rate, never in the money put in.
    """

    day: date
    amount: Decimal
    put_in: bool = True


def instrument_flows(
    operations: list[PortfolioOperation], incomes: list[Flow], end: date
) -> list[Flow] | None:
    """Dated flows of one security in one account up to end, in date order.

    operations: the journal of that security in that account; incomes: its incomes and expenses
    (dividends, interest, fees paid in cash). Returns None when the cost of the units held at end
    is unknown, since the money put in is then unknown too.

    Units held at an unknown cost make everything before them unknown: when they are all sold,
    or a statement gives their cost, the history starts again from that day (the sale of units
    whose cost nobody knows would otherwise show as pure gain).
    """
    flows: list[Flow] = []
    since: date | None = None
    positions: dict[int, Position] = {}
    for operation in ordered(operations, end):
        before = positions.get(operation.instrument_id, Position(ZERO, ZERO))
        apply_operation(positions, operation)
        if before.quantity and not before.cost_known and positions[operation.instrument_id].cost_known:
            flows.clear()
            since = operation.date
            if operation.kind == "sell":
                continue
            before = Position(ZERO, ZERO)
        if operation.kind == "buy":
            flows.append(Flow(operation.date, -(line_value(operation.quantity, operation.unit_price) + operation.fees)))
        elif operation.kind == "sell":
            flows.append(Flow(operation.date, line_value(operation.quantity, operation.unit_price) - operation.fees))
        elif operation.cost is not None:
            put_in = operation.cost - (before.cost if before.cost_known else ZERO)
            if put_in:
                flows.append(Flow(operation.date, -put_in))
    if any(not position.cost_known for position in positions.values() if position.quantity):
        return None
    flows.extend(flow for flow in incomes if flow.day <= end and (since is None or flow.day > since))
    return sorted(flows, key=lambda flow: flow.day)


def _put_in(flows: list[Flow]) -> Decimal:
    """Money put in: the negative flows of buys and costs, cash fees left out (see the module)."""
    return -sum((flow.amount for flow in flows if flow.amount < 0 and flow.put_in), ZERO)


def total_return(flows: list[Flow] | None, value: Decimal) -> Decimal | None:
    """(value + flows out - flows in) / flows in, as a fraction rounded to 0.01 % (0.15 = 15 %); None without money put in."""
    if flows is None:
        return None
    put_in = _put_in(flows)
    if not put_in:
        return None
    return ((value + sum((flow.amount for flow in flows), ZERO)) / put_in).quantize(RATE_PLACES)


def annual_return(flows: list[Flow] | None, value: Decimal, end: date) -> Decimal | None:
    """Internal rate of return of the flows plus the value at end, as a fraction rounded to 0.01 %.

    None without money put in, for less than a year of history, or when no rate solves it.
    Solved by bisection in floats: the result is shown with one decimal of percent.
    """
    if flows is None or not _put_in(flows):
        return None
    start = flows[0].day
    if (end - start).days < MIN_ANNUAL_DAYS:
        return None
    points = [((flow.day - start).days / 365, float(flow.amount)) for flow in flows]
    points.append(((end - start).days / 365, float(value)))

    span = points[-1][0]

    def present_value(rate: float) -> float:
        # Below zero the flows are compounded to the end instead of discounted to the start: the
        # same sign (one positive factor apart) without dividing by a power that underflows to 0
        # on a long history (a year typed 1925 for 2025 broke every securities screen).
        reference = span if rate < 0 else 0.0
        return sum(amount * math.pow(1 + rate, reference - years) for years, amount in points)

    def same_side(first: float, second: float) -> bool:
        # Signs compared rather than a product, which would underflow to 0 on tiny values.
        return (first > 0 and second > 0) or (first < 0 and second < 0)

    low, high = -0.9999, 10.0
    if same_side(present_value(low), present_value(high)):
        return None
    for _ in range(200):
        middle = (low + high) / 2
        if not same_side(present_value(low), present_value(middle)):
            high = middle
        else:
            low = middle
    return Decimal(str((low + high) / 2)).quantize(RATE_PLACES)


def price_performance(start_price: Decimal | None, end_price: Decimal | None) -> Decimal | None:
    """Change of a price over a period, as a fraction rounded to 0.01 %; None without a usable starting price."""
    if start_price is None or end_price is None or not start_price:
        return None
    return (end_price / start_price - 1).quantize(RATE_PLACES)
