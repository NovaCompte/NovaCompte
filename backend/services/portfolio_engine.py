"""Portfolio arithmetic: replays the securities journal of one account, without any database access.

Everything is computed in Decimal: fund units are fractional and floats would drift. The order of
replay is fixed (date, then buy, sell, statement, then id): a statement is the count read on a
paper statement, so it holds at the end of its day whatever else happened that day.
"""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from backend.models import InstrumentPrice, PortfolioOperation

ZERO = Decimal("0")
CENT = Decimal("0.01")
FIXED_PRICE_KIND = "fonds_euros"
KIND_ORDER = {"buy": 0, "sell": 1, "statement": 2}


@dataclass(frozen=True)
class Position:
    """Units held of one instrument and what they cost (buy fees included).

    cost_known is False when the units come from a statement that gave no cost: cost then only
    counts what was bought since, and no gain can be told from it.
    """

    quantity: Decimal
    cost: Decimal
    cost_known: bool = True


class NegativeQuantity(Exception):
    """A sale asks for more units than are held at its date."""

    def __init__(self, instrument_id: int, on: date) -> None:
        super().__init__(f"Instrument {instrument_id} would be negative on {on.isoformat()}")
        self.instrument_id = instrument_id
        self.date = on


def _ordered(operations: Iterable[PortfolioOperation], as_of: date | None) -> list[PortfolioOperation]:
    """Operations up to as_of (all of them when None) in replay order; an unsaved one comes last."""
    kept = [operation for operation in operations if as_of is None or operation.date <= as_of]
    return sorted(
        kept,
        key=lambda operation: (
            operation.date,
            KIND_ORDER[operation.kind],
            operation.id is None,
            operation.id or 0,
        ),
    )


def ordered(operations: Iterable[PortfolioOperation], as_of: date | None = None) -> list[PortfolioOperation]:
    """Operations up to as_of in replay order (see _ordered), for the returns module."""
    return _ordered(operations, as_of)


def round_cents(amount: Decimal) -> Decimal:
    """Amount rounded to the cent, halves away from zero as on a statement."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def line_value(quantity: Decimal, price: Decimal) -> Decimal:
    """Value of a holding, rounded to the cent."""
    return round_cents(quantity * price)


def apply_operation(positions: dict[int, Position], operation: PortfolioOperation) -> None:
    """Apply one operation to the positions (in place). See replay for the rules."""
    held = positions.get(operation.instrument_id, Position(ZERO, ZERO))
    if operation.kind == "buy":
        spent = line_value(operation.quantity, operation.unit_price) + operation.fees
        position = Position(held.quantity + operation.quantity, held.cost + spent, held.cost_known)
    elif operation.kind == "sell":
        left = held.quantity - operation.quantity
        if left < 0:
            raise NegativeQuantity(operation.instrument_id, operation.date)
        # Cents on purpose: the kept cost is an amount of money, shown as such.
        kept = round_cents(held.cost * left / held.quantity) if left else ZERO
        position = Position(left, kept, held.cost_known or not left)
    else:
        cost = held.cost if operation.cost is None else operation.cost
        known = operation.cost is not None or (held.cost_known and bool(held.quantity)) or not operation.quantity
        position = Position(operation.quantity, cost if operation.quantity else ZERO, known)
    positions[operation.instrument_id] = position


def replay(operations: Iterable[PortfolioOperation], as_of: date | None = None) -> dict[int, Position]:
    """Position of every instrument ever touched, at the end of as_of (or of the journal).

    A sale lowers the cost pro rata of the units sold (weighted average cost). A statement
    replaces the units and keeps the cost, unless it carries its own. Raises NegativeQuantity.
    """
    positions: dict[int, Position] = {}
    for operation in _ordered(operations, as_of):
        apply_operation(positions, operation)
    return positions


def replay_at_dates(
    operations: Iterable[PortfolioOperation], dates: list[date | None]
) -> list[tuple[dict[int, Position], Decimal]]:
    """(positions, cash effect) at each date, in the order given, in a single pass over the journal.

    None means the whole journal. Net worth asks for every month of a history: replaying from
    the start each time would be quadratic.
    """
    journal = _ordered(operations, None)
    results: dict[date | None, tuple[dict[int, Position], Decimal]] = {}
    positions: dict[int, Position] = {}
    cash, index = ZERO, 0
    for day in sorted(set(dates), key=lambda value: (value is None, value or date.min)):
        while index < len(journal) and (day is None or journal[index].date <= day):
            apply_operation(positions, journal[index])
            cash += operation_cash(journal[index])
            index += 1
        results[day] = (dict(positions), cash)
    return [results[day] for day in dates]


def operation_cash(operation: PortfolioOperation) -> Decimal:
    """Effect of one operation on the cash of its account (a statement has none)."""
    if operation.kind == "statement":
        return ZERO
    amount = line_value(operation.quantity, operation.unit_price)
    return -amount - operation.fees if operation.kind == "buy" else amount - operation.fees


def cash_effect(operations: Iterable[PortfolioOperation], as_of: date | None = None) -> Decimal:
    """Total effect of buys and sales on the cash of the account, up to as_of."""
    return sum((operation_cash(operation) for operation in _ordered(operations, as_of)), ZERO)


class PriceBook:
    """Known prices of the instruments, searchable by date.

    The price of a buy or a sale counts on its day (last id wins); a price entered the same day
    is preferred, since it is the one the user checked. A trade at 0 (free units) says nothing
    of the price; a price entered as 0 (worthless security) counts.
    """

    def __init__(self, prices: Iterable[InstrumentPrice], operations: Iterable[PortfolioOperation]) -> None:
        by_day: dict[int, dict[date, Decimal]] = {}
        for operation in sorted(operations, key=lambda row: row.id or 0):
            if operation.kind != "statement" and operation.unit_price:
                by_day.setdefault(operation.instrument_id, {})[operation.date] = operation.unit_price
        for price in prices:
            by_day.setdefault(price.instrument_id, {})[price.date] = price.price
        self._series = {key: sorted(days.items()) for key, days in by_day.items()}

    def at(self, instrument_id: int, as_of: date | None = None) -> tuple[date, Decimal] | None:
        """Latest price at as_of (or ever) with its date, or None when none is known."""
        series = self._series.get(instrument_id, [])
        index = len(series) if as_of is None else bisect_right(series, as_of, key=lambda item: item[0])
        return series[index - 1] if index else None

    def days(self, instrument_id: int) -> list[date]:
        """Every day on which the price of the instrument may change, in date order."""
        return [day for day, _ in self._series.get(instrument_id, [])]


def price_at(
    instrument_id: int,
    prices: Iterable[InstrumentPrice],
    operations: Iterable[PortfolioOperation],
    as_of: date | None = None,
) -> tuple[date, Decimal] | None:
    """Latest known price of one instrument (see PriceBook, better for several lookups)."""
    return PriceBook(prices, operations).at(instrument_id, as_of)


def holding_value(position: Position, kind: str, price: Decimal | None) -> Decimal:
    """Value of a holding: units times price, 1.00 a unit for a fonds en euros.

    Without any known price the holding is worth what it cost, rather than nothing.
    """
    if kind == FIXED_PRICE_KIND:
        return round_cents(position.quantity)
    return round_cents(position.cost) if price is None else line_value(position.quantity, price)
