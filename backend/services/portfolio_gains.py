"""Gains and losses of securities, computed from the prices and the journal; nothing is stored.

For one security in one account, the value at the end of a day d is
V(d) = holding_value(position(d), kind, PriceBook.at(security, d)). Each day on which V may change
gives an effect:

    effect(d) = V(d) - V(previous counted day) - contribution(d)

where the contribution is the money put in that day: a buy costs its amount plus fees, a sale
brings back its amount minus fees (negative contribution), a statement that starts from zero
units brings the value it creates at the day's price (so a starting position is never a gain),
and a statement on an existing position brings the cost it declares on top of the previous one
(nothing when it gives no cost, keeps the same units, or follows an unknown cost). Units held
without any price are worth their cost (0 when it is unknown) until their first price: that
first valuation is a contribution too, or a statement entered without price would turn into a
large gain or loss the day its price arrives. The one exception is a first price that is the
price of a sale of these units that day: the sale keeps its price minus cost (decision of the
user after trying both rules, I-170). What is left is a gain or a loss: a new price, fees, the
units a statement adds or removes without money.

Counted days are the operation days of the security in the account and every day of its price
series in the PriceBook. The series also holds the price of a buy or a sale made in another
account: that price changes the value here on that very day, so the day must count or its effect
would be dated later with a wrong previous price.

Events are kept one by one, never netted: a rise and buy fees in the same month give a gain and
a loss. Netting per security and month would depend on how a report groups its columns.

There is one event per security and day, so a buy and a price entered the same day share one
line, named after the buy. Two things keep that line readable (I-191): entered_price tells that
the day's value follows a price entered that day and not the price of the trade, and the effect
is split in three parts that add up to it exactly (held_effect, trade_effect, fees_effect).
"""

import calendar
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from sqlmodel import Session, func, select

from backend.models import Account, Instrument, InstrumentPrice, PortfolioOperation, Transaction
from backend.services.portfolio_engine import (
    ZERO,
    NegativeQuantity,
    Position,
    PriceBook,
    apply_operation,
    holding_value,
    line_value,
    ordered,
)

logger = logging.getLogger(__name__)

GainCause = Literal["price", "buy", "sell", "statement"]
TRADE_SOURCE = "trade"


@dataclass(frozen=True)
class GainEvent:
    """One change of value of a security in an account, not explained by money put in or taken out.

    effect is in euros (cents). previous_price is the price behind the previous value, price the
    one behind the new value, each with its own date (a statement day may reuse an older price).
    price_source is manual, yahoo or money for an entered price, trade for the price of a buy or
    a sale. operation_id is the last operation of the day (None for a price alone). unit_cost is
    the cost of one unit held before the day (None when unknown): the reference to judge a price
    that has no previous one.

    entered_price is True for a buy or a sale whose day also has an entered price (manual, yahoo
    or money): that price values the day, not the price of the trade. A statement always writes
    its own prices, so it never sets it.

    The effect is the sum of three parts: held_effect, what the units held before the day gained
    or lost from the previous price to the day's price; fees_effect, the fees of the day's buys
    and sales (negative); trade_effect, the rest, that is the gap between the day's price and the
    price paid or received for the units traded, or the units a statement adds or removes
    without money. A price alone is all held_effect.
    """

    account_id: int
    instrument_id: int
    date: date
    effect: Decimal
    cause: GainCause
    previous_price: Optional[Decimal]
    previous_price_date: Optional[date]
    price: Optional[Decimal]
    price_date: Optional[date]
    price_source: Optional[str]
    quantity_before: Decimal
    quantity_after: Decimal
    operation_id: Optional[int]
    unit_cost: Optional[Decimal] = None
    entered_price: bool = False
    held_effect: Decimal = ZERO
    trade_effect: Decimal = ZERO
    fees_effect: Decimal = ZERO


def _contribution(held: Position, after: Position, operation: PortfolioOperation, kind: str,
                  day_price: Optional[Decimal]) -> Decimal:
    """Money put in by one operation (negative for a sale), as described in the module docstring."""
    if operation.kind == "buy":
        return line_value(operation.quantity, operation.unit_price) + operation.fees
    if operation.kind == "sell":
        return -(line_value(operation.quantity, operation.unit_price) - operation.fees)
    if not held.quantity:
        return holding_value(after, kind, day_price) - holding_value(held, kind, day_price)
    # A declared cost is money put in only when units change and the previous cost was known:
    # a cost filled in or corrected for the same units changes no value, and after an unknown
    # cost the money added cannot be told, so the added units count as without cost.
    if operation.cost is None or after.quantity == held.quantity or not held.cost_known:
        return ZERO
    return operation.cost - held.cost


def _security_events(account_id: int, instrument_id: int, operations: list[PortfolioOperation],
                     book: PriceBook, kind: str, sources: dict[tuple[int, date], str],
                     start: Optional[date], end: date) -> list[GainEvent]:
    """Events of one security in one account; operations are in replay order."""
    by_day: dict[date, list[PortfolioOperation]] = defaultdict(list)
    for operation in operations:
        by_day[operation.date].append(operation)
    first = operations[0].date
    days = sorted({*by_day, *(day for day in book.days(instrument_id) if day >= first)})

    positions: dict[int, Position] = {}
    previous_value = ZERO
    previous_day: Optional[date] = None
    previously_priced = False
    found: list[GainEvent] = []
    for day in days:
        if day > end:
            break
        known = book.at(instrument_id, day)
        day_price = known[1] if known else None
        before = positions.get(instrument_id, Position(ZERO, ZERO))
        contribution = ZERO
        first_valuation = ZERO
        fees = ZERO
        sold_today = any(operation.kind == "sell" for operation in by_day.get(day, []))
        if day_price is not None and not previously_priced and before.quantity and not (before.cost_known and sold_today):
            # Units without any price were counted at their cost (0 if unknown): their first
            # price values them, which is no gain (same as a starting statement), unless that
            # price is the one of their sale, whose result is price minus cost.
            first_valuation = holding_value(before, kind, day_price) - holding_value(before, kind, None)
            contribution += first_valuation
        previously_priced = day_price is not None
        for operation in by_day.get(day, []):
            held = positions.get(instrument_id, Position(ZERO, ZERO))
            apply_operation(positions, operation)
            contribution += _contribution(held, positions[instrument_id], operation, kind, day_price)
            if operation.kind in ("buy", "sell"):
                fees += operation.fees
        after = positions.get(instrument_id, Position(ZERO, ZERO))
        value = holding_value(after, kind, day_price)
        effect = value - previous_value - contribution
        if effect and (start is None or day >= start):
            day_operations = by_day.get(day, [])
            previous = book.at(instrument_id, previous_day) if previous_day is not None else None
            cause = day_operations[-1].kind if day_operations else "price"
            source = sources.get((instrument_id, known[0]), TRADE_SOURCE) if known else None
            # The units held before the day, valued at the day's price, against their value the
            # day before; a first valuation is money put in, not a gain (see the contribution).
            held_effect = holding_value(before, kind, day_price) - previous_value - first_valuation
            found.append(GainEvent(
                account_id=account_id,
                instrument_id=instrument_id,
                date=day,
                effect=effect,
                cause=cause,
                previous_price=previous[1] if previous else None,
                previous_price_date=previous[0] if previous else None,
                price=day_price,
                price_date=known[0] if known else None,
                price_source=source,
                quantity_before=before.quantity,
                quantity_after=after.quantity,
                operation_id=day_operations[-1].id if day_operations else None,
                unit_cost=before.cost / before.quantity if before.cost_known and before.quantity else None,
                entered_price=(cause in ("buy", "sell") and known is not None and known[0] == day
                               and source != TRADE_SOURCE),
                held_effect=held_effect,
                # The remainder, so that the three parts always add up to the effect.
                trade_effect=effect - held_effect + fees,
                fees_effect=-fees,
            ))
        previous_value = value
        previous_day = day
    return found


def account_gain_events(journal: list[PortfolioOperation], book: PriceBook, kinds: dict[int, str],
                        sources: dict[tuple[int, date], str], start: Optional[date],
                        end: date) -> list[GainEvent]:
    """Gain events of one account dated in [start, end] (start None: from the beginning).

    journal holds the operations of this account only; book sees the prices and the trades of
    every account; kinds maps instrument id to its kind; sources maps (instrument id, day) to the
    source of an entered price. Sorted by date then instrument id. Raises NegativeQuantity.
    """
    by_instrument: dict[int, list[PortfolioOperation]] = defaultdict(list)
    for operation in ordered(journal):
        by_instrument[operation.instrument_id].append(operation)
    found: list[GainEvent] = []
    for instrument_id, operations in by_instrument.items():
        found += _security_events(operations[0].account_id, instrument_id, operations, book,
                                  kinds[instrument_id], sources, start, end)
    found.sort(key=lambda event: (event.date, event.instrument_id))
    return found


def _month_end(day: date) -> date:
    """Last day of the month of a date."""
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _closed_account_ends(session: Session, account_ids: set[int]) -> dict[int, date]:
    """Last day counted for each closed account: end of the month of its last operation.

    Same rule as net worth: a closed account weighs only up to the month of its last
    transaction or securities operation, even if units are left in it.
    """
    closed = set(session.exec(select(Account.id).where(Account.is_closed.is_(True))).all()) & account_ids
    if not closed:
        return {}
    last: dict[int, date] = {}
    for model in (Transaction, PortfolioOperation):
        rows = session.exec(
            select(model.account_id, func.max(model.date)).where(model.account_id.in_(closed)).group_by(model.account_id)
        ).all()
        for account_id, day in rows:
            last[account_id] = max(last.get(account_id, day), day)
    return {account_id: _month_end(day) for account_id, day in last.items()}


@dataclass(frozen=True)
class GainData:
    """Everything the gain events are computed from, read once (see load_gain_data)."""

    operations: list[PortfolioOperation]
    book: PriceBook
    sources: dict[tuple[int, date], str]
    kinds: dict[int, str]


def load_gain_data(session: Session) -> GainData:
    """Read the journal, the prices and the kinds of every security in three queries.

    A report that needs the events of two ranges (a comparison) reads them once and passes the
    result to both load_gain_events calls (I-169).
    """
    operations = session.exec(select(PortfolioOperation)).all()
    prices = session.exec(select(InstrumentPrice)).all()
    return GainData(
        operations=list(operations),
        book=PriceBook(prices, operations),
        sources={(row.instrument_id, row.date): row.source for row in prices},
        kinds=dict(session.exec(select(Instrument.id, Instrument.kind)).all()),
    )


def first_operation_date(session: Session) -> Optional[date]:
    """Day of the first securities operation, None without any."""
    return session.exec(select(func.min(PortfolioOperation.date))).one()


def load_gain_events(session: Session, start: Optional[date], end: date,
                     account_ids: Optional[list[int]] = None, data: Optional[GainData] = None) -> list[GainEvent]:
    """Gain events of every account with securities (or of account_ids; [] means none) in [start, end].

    Operations, prices and instruments are read once, whatever the number of accounts, or
    taken from data when the caller already read them. A closed account stops at the end of
    the month of its last activity. An account whose journal cannot be replayed (a sale beyond
    the units held, refused on entry) is left out and logged, so that one bad journal never
    breaks a report.
    """
    if account_ids is not None and not account_ids:
        return []
    data = data or load_gain_data(session)
    if not data.operations:
        return []
    journals: dict[int, list[PortfolioOperation]] = defaultdict(list)
    for operation in data.operations:
        if account_ids is None or operation.account_id in account_ids:
            journals[operation.account_id].append(operation)
    book, sources, kinds = data.book, data.sources, data.kinds
    closed_ends = _closed_account_ends(session, set(journals))

    found: list[GainEvent] = []
    for account_id, journal in journals.items():
        account_end = min(end, closed_ends.get(account_id, end))
        try:
            found += account_gain_events(journal, book, kinds, sources, start, account_end)
        except NegativeQuantity as exc:
            logger.warning("Securities gains of account %s left out: %s", account_id, exc)
    found.sort(key=lambda event: (event.date, event.account_id, event.instrument_id))
    return found


RATE_STEP = Decimal("0.0001")


def _rate(previous: Optional[Decimal], price: Optional[Decimal]) -> Optional[Decimal]:
    """Change of price as a fraction rounded to 0.0001, without trailing zeros; None without a base."""
    if previous is None or price is None or not previous:
        return None
    text = format(((price - previous) / previous).quantize(RATE_STEP), "f")
    return Decimal(text.rstrip("0").rstrip(".") if "." in text else text)


def gains_journal(session: Session, account_ids: Optional[list[int]], date_from: Optional[date],
                  date_to: Optional[date]) -> list[dict]:
    """The journal of value changes (GET /portfolio/gains): every gain event, newest first.

    account_ids None means every account that holds securities; date_from None means from the
    beginning, date_to None means today. A change of price above portfolio_quotes.LARGE_CHANGE
    (20 %) is flagged unusual, the same threshold as the online prices and the entry screens.
    A price without a previous one is judged against the unit cost of the units held instead,
    so that a mistyped first price is flagged too (change_pct stays None: it is no price change).
    entered_price and the three parts of the effect (held_effect, trade_effect, fees_effect) are
    those of GainEvent.
    """
    # Imported here: portfolio_quotes reaches the network layer, which this module must not need.
    from backend.services.portfolio_quotes import LARGE_CHANGE

    statement = select(Account).where(Account.has_portfolio.is_(True))
    if account_ids is not None:
        statement = statement.where(Account.id.in_(account_ids))
    accounts = {account.id: account for account in session.exec(statement).all()}
    instruments = {row.id: row for row in session.exec(select(Instrument)).all()}
    events = load_gain_events(session, date_from, date_to or date.today(), list(accounts))
    rows = []
    for event in events:
        change = _rate(event.previous_price, event.price)
        against_cost = _rate(event.unit_cost, event.price) if event.previous_price is None else None
        unusual = any(rate is not None and abs(rate) > LARGE_CHANGE for rate in (change, against_cost))
        rows.append({
            "date": event.date,
            "account_id": event.account_id,
            "account_name": accounts[event.account_id].name,
            "instrument": instruments[event.instrument_id],
            "cause": event.cause,
            "operation_id": event.operation_id,
            "previous_price": event.previous_price,
            "previous_price_date": event.previous_price_date,
            "price": event.price,
            "price_date": event.price_date,
            "price_source": event.price_source,
            "entered_price": event.entered_price,
            "quantity": event.quantity_after,
            "effect": event.effect,
            "held_effect": event.held_effect,
            "trade_effect": event.trade_effect,
            "fees_effect": event.fees_effect,
            "change_pct": change,
            "unusual": unusual,
        })
    rows.sort(key=lambda row: row["instrument"].name)
    rows.sort(key=lambda row: row["date"], reverse=True)
    return rows
