"""Performance of each security over a period, against a reference (Bilan view, Placements zone).

The performance of a security is chained day by day: on each day its value moves without money put in or taken out
(the gain events of portfolio_gains, plus the dividends of the day), the growth is multiplied by

    1 + (effect + dividends) / value at stake.

A day with an operation makes two steps: the units held the evening before move first (held_effect), over their own value;
then the operation does (fees, gap between its price and the price of the day, units added or removed), over the value once it
is done. Without that, a large buy on the day of a rise would dilute the rise.

Money added during the year therefore weighs nothing in it, which makes it comparable with an index or with
another security, unlike a gain divided by a cost. A split of the shares or fees taken in units read right too,
since the effects come from the values and not from the price alone.

The reference is measured over the days the security was held, not over the whole period: a share sold in March is
judged on what the reference did until March. It is either the average of the securities of the review (the same chain, over
all of them together) or one security chosen by the user.

A fonds en euros has no price, one unit is worth one euro: it only grows by its interest, entered as an income or as
units. It is listed like the others once its interest of the period is known, and never weighs in the average, which
would drop each time that interest is entered late.
"""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from backend.models import Instrument, PortfolioOperation, Transaction
from backend.services.portfolio_engine import FIXED_PRICE_KIND, NegativeQuantity, PriceBook, apply_operation, ordered
from backend.services.portfolio_gains import GainData, GainEvent

ONE_DAY = timedelta(days=1)
STALE_DAYS = 31
"""Beyond this age, the price that opens or closes the period says little about it: the title is pointed out."""


@dataclass
class _Track:
    """Growth since a day: factor[i] is the growth up to days[i] included."""

    days: list[date] = field(default_factory=list)
    factors: list[float] = field(default_factory=list)

    def add(self, day: date, change: float, stake: float) -> None:
        """Chain one day; without anything at stake the day says nothing."""
        if stake > 0:
            self.factors.append(self.at(day) * (1 + change / stake))
            self.days.append(day)

    def at(self, day: date) -> float:
        """Growth at the end of a day, 1 before the first one."""
        index = bisect_right(self.days, day)
        return self.factors[index - 1] if index else 1.0

    def between(self, start: date, end: date) -> float | None:
        """Growth from the evening of start to the evening of end; None after a total loss."""
        return self.at(end) / self.at(start) if self.at(start) else None


@dataclass
class _Held:
    """Units of a security over time, all the accounts together, and its days in the period."""

    days: list[date]
    units: list[float]
    first: date
    last: date

    def at(self, day: date) -> float:
        """Units held at the end of a day."""
        index = bisect_right(self.days, day)
        return self.units[index - 1] if index else 0.0


def _held(journal: list[PortfolioOperation], start: date, end: date) -> _Held | None:
    """When a security was held during the period; None when it was not. journal: its operations in the accounts of the review.

    first is the evening before the period for units held already, else the day of the first ones. last is the day
    the last units left, or the end.
    """
    by_account: dict[int, list[PortfolioOperation]] = defaultdict(list)
    for operation in ordered(journal, end):
        by_account[operation.account_id].append(operation)
    moves: dict[date, float] = defaultdict(float)
    for operations in by_account.values():
        positions: dict = {}
        steps: dict[date, float] = defaultdict(float)
        try:
            for operation in operations:
                before = positions[operation.instrument_id].quantity if positions else 0
                apply_operation(positions, operation)
                steps[operation.date] += float(positions[operation.instrument_id].quantity - before)
        except NegativeQuantity:
            continue  # left out and logged by load_gain_events too
        for day, step in steps.items():
            moves[day] += step
    days, units, total = sorted(moves), [], 0.0
    for day in days:
        total = round(total + moves[day], 8)
        units.append(total)
    held = _Held(days, units, start - ONE_DAY, end)
    if not held.at(held.first):
        inside = [day for day, count in zip(days, units) if day >= start and count]
        if not inside:
            return None
        held.first = inside[0]
    if not held.at(end):
        held.last = days[-1]
    return held


def _price_growth(book: PriceBook, instrument_id: int, start: date, end: date) -> float | None:
    """Growth of the price alone, for a reference that was not held all along; None without a price on both sides."""
    before, after = book.at(instrument_id, start), book.at(instrument_id, end)
    if before is None or not before[1] or after[0] <= start:
        return None
    return float(after[1] / before[1])


def _percent(growth: float | None) -> float | None:
    return None if growth is None else round((growth - 1) * 100, 1)


def performances(
    data: GainData,
    events: list[GainEvent],
    incomes: list[Transaction],
    instruments: dict[int, Instrument],
    account_ids: set[int],
    start: date,
    end: date,
    reference_id: int | None = None,
) -> dict:
    """Every security held during the period, the best first, and the reference they are compared with.

    events and incomes are those of the accounts and of the period. Returns {titles, reference, references}:

    - titles: {instrument_id, name, kind, gain, income, performance, reference, gap, start, end, sold, price_date,
      stale}. Percentages have one decimal; performance is None when no price was entered since the start, and
      reference and gap when they cannot be told (gap is also None for the reference itself). sold tells that no unit
      is left at the end.
    - reference: {instrument_id, name, performance} over the period; instrument_id and name are None for the average.
    - references: the securities that can be chosen, {instrument_id, name}. An unknown reference_id gives the average.
    """
    book, eve = data.book, start - ONE_DAY
    journals: dict[int, list[PortfolioOperation]] = defaultdict(list)
    for operation in data.operations:
        if operation.account_id in account_ids:
            journals[operation.instrument_id].append(operation)
    holdings = {key: held for key, journal in journals.items() if (held := _held(journal, start, end)) is not None}

    # What the units already held gained or lost on each day, dividends included, then what the operations did.
    moved_by_price: dict[int, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    moved_by_trade: dict[int, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    gains: dict[int, float] = defaultdict(float)
    received: dict[int, float] = defaultdict(float)
    for event in events:
        gains[event.instrument_id] += float(event.effect)
        moved_by_price[event.instrument_id][event.date] += float(event.held_effect)
        moved_by_trade[event.instrument_id][event.date] += float(event.trade_effect + event.fees_effect)
    for row in incomes:
        received[row.instrument_id] += row.amount
        moved_by_price[row.instrument_id][row.date] += row.amount

    def fixed(key: int) -> bool:
        return data.kinds.get(key) == FIXED_PRICE_KIND

    def value(key: int, day: date) -> float:
        """Value of the units held at the end of a day, 0 without a known price."""
        latest = book.at(key, day)
        return holdings[key].at(day) * (1.0 if fixed(key) else float(latest[1]) if latest else 0.0)

    def chain(keys: list[int]) -> _Track:
        """Growth of these securities taken together."""
        track = _Track()
        for day in sorted({day for key in keys for moves in (moved_by_price, moved_by_trade) for day in moves[key]}):
            before = sum(value(key, day - ONE_DAY) for key in keys)
            by_price = sum(moved_by_price[key].get(day, 0.0) for key in keys)
            by_trade = sum(moved_by_trade[key].get(day, 0.0) for key in keys)
            track.add(day, by_price, before)
            if by_trade:
                track.add(day, by_trade, max(before + by_price, sum(value(key, day) for key in keys) - by_trade))
        return track

    tracks = {key: chain([key]) for key in holdings}
    priced = [key for key in holdings if not fixed(key)]
    average = chain(priced)

    def known(key: int) -> bool:
        latest = book.at(key, end)
        return book.at(key, eve) is not None and latest[0] > eve

    references = sorted(
        ({"instrument_id": key, "name": row.name} for key, row in instruments.items() if row.kind != FIXED_PRICE_KIND and known(key)),
        key=lambda row: row["name"].casefold())
    if reference_id not in {row["instrument_id"] for row in references}:
        reference_id = None

    def reference_growth(first: date, last: date) -> float | None:
        if reference_id is None:
            return average.between(first, last)
        held = holdings.get(reference_id)
        if held is not None and held.first <= first and held.last >= last:
            return tracks[reference_id].between(first, last)
        return _price_growth(book, reference_id, first, last)

    titles = []
    for key, held in holdings.items():
        first, opening, closing = held.first, book.at(key, held.first), book.at(key, held.last)
        if opening is None and closing is not None:
            # Units entered without a price: they are only followed from their first one.
            first = min(day for day in book.days(key) if day > held.first)
        moved = bool(tracks[key].days) if fixed(key) else closing is not None and closing[0] > first
        performance = _percent(tracks[key].between(first, held.last)) if moved else None
        against = _percent(reference_growth(first, held.last)) if moved else None
        sold = held.last < end or not held.at(end)
        titles.append({
            "instrument_id": key, "name": instruments[key].name, "kind": instruments[key].kind,
            "gain": round(gains.get(key, 0.0), 2), "income": round(received.get(key, 0.0), 2),
            "performance": performance, "reference": against,
            "gap": None if performance is None or against is None or key == reference_id else round(performance - against, 1),
            "start": first.isoformat(), "end": held.last.isoformat(), "sold": sold,
            "price_date": closing[0].isoformat() if closing else None,
            "stale": not fixed(key) and (closing is None or (not sold and (end - closing[0]).days > STALE_DAYS)
                                         or (opening is not None and (first - opening[0]).days > STALE_DAYS)),
        })
    titles.sort(key=lambda row: (row["performance"] is None, -(row["performance"] or 0), row["name"].casefold()))
    whole = reference_growth(eve, end) if priced or reference_id else None
    return {
        "titles": titles,
        "reference": {"instrument_id": reference_id, "name": instruments[reference_id].name if reference_id else None,
                      "performance": _percent(whole)},
        "references": references,
    }
