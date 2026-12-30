"""Portfolio business rules: instruments, securities journal, prices and statements.

Every write is checked by replaying the whole journal of the account before the commit, so no
change (a late sale, a deleted buy, a corrected statement) can leave a negative holding at any
date. A refused write rolls everything back.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session, func, select

from backend.models import Account, Instrument, InstrumentPrice, PortfolioOperation, Transaction
from backend.schemas import DatedPrice, InstrumentWrite, PortfolioOperationWrite, StatementLine
from backend.services.errors import ConflictError, NotFoundError, ServiceError, ValidationError
from backend.services.portfolio_engine import (
    FIXED_PRICE_KIND,
    ZERO,
    NegativeQuantity,
    Position,
    PriceBook,
    cash_effect,
    holding_value,
    ordered,
    replay,
    round_cents,
)
from backend.services.portfolio_returns import Flow, annual_return, instrument_flows, price_performance, total_return

ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
INSTRUMENT_KINDS = ("action", "etf", "fonds", "obligation", "fonds_euros", "autre")
"""Kinds of security in the order of the screens (same order as KIND_LABELS in placements.js)."""
MAX_PRICE = Decimal("1000000000000")
PERCENT_THRESHOLD = Decimal("10")
"""A price of a security quoted in % at or above this is read as a percentage (103,85 -> 1,0385).

Prices of such securities are kept per unit of nominal (around 1); no bond trades at ten times
its nominal, so 10 or more can only be the percentage read on a statement (C-162).
"""


def _error(kind: type[ServiceError], message: str) -> ServiceError:
    """Domain error with the same French text for the screen and for Claude."""
    return kind(message, message)


def _account(session: Session, account_id: int) -> Account:
    """Load an account or raise NotFoundError."""
    account = session.get(Account, account_id)
    if account is None:
        raise NotFoundError("Account not found", "Compte introuvable")
    return account


def _portfolio_account(session: Session, account_id: int) -> Account:
    """Load an account that holds securities; ValidationError when it does not or is closed."""
    account = _account(session, account_id)
    if not account.has_portfolio:
        raise _error(ValidationError, f"Le compte \"{account.name}\" ne gère pas de titres.")
    if account.is_closed:
        # As for bank operations: the history of a closed account is corrected, not extended.
        raise _error(ValidationError, f"Le compte \"{account.name}\" est clos : on ne peut plus y ajouter de mouvement.")
    return account


def _instrument(session: Session, instrument_id: int) -> Instrument:
    """Load an instrument or raise NotFoundError."""
    instrument = session.get(Instrument, instrument_id)
    if instrument is None:
        raise _error(NotFoundError, "Titre introuvable")
    return instrument


def _check_journal(session: Session, account_id: int) -> None:
    """Replay the pending journal of the account; roll back and raise ValidationError if impossible."""
    session.flush()
    operations = session.exec(select(PortfolioOperation).where(PortfolioOperation.account_id == account_id)).all()
    try:
        replay(operations)
    except NegativeQuantity as exc:
        session.rollback()
        name = _instrument(session, exc.instrument_id).name
        raise _error(
            ValidationError,
            f"{name} : plus de parts vendues que détenues le {exc.date.strftime('%d/%m/%Y')}. Rien n'a été enregistré.",
        ) from exc


def _instrument_values(session: Session, payload: InstrumentWrite, instrument_id: int | None) -> dict:
    """Cleaned fields of an instrument: name and symbol trimmed, ISIN normalized and unique."""
    name = payload.name.strip()
    if not name:
        raise _error(ValidationError, "Le nom du titre est obligatoire.")
    isin = re.sub(r"\s", "", payload.isin or "").upper() or None
    if isin is not None:
        if not ISIN.fullmatch(isin):
            raise _error(ValidationError, "Code ISIN invalide : 2 lettres, 9 lettres ou chiffres, puis 1 chiffre.")
        twin = session.exec(select(Instrument).where(Instrument.isin == isin)).first()
        if twin is not None and twin.id != instrument_id:
            raise _error(ConflictError, f"Ce code ISIN est déjà celui de {twin.name}.")
    return {"name": name, "isin": isin, "symbol": (payload.symbol or "").strip() or None}


def list_instruments(session: Session) -> list[Instrument]:
    """Every instrument, by name (case ignored)."""
    return sorted(session.exec(select(Instrument)).all(), key=lambda row: (row.name.casefold(), row.id))


def instruments_overview(session: Session) -> list[dict]:
    """Every security with the accounts that use it and its counts, by name (I-164).

    A security created but absent from any statement had no screen of its own: this list gives
    access to its sheet, and tells which ones can be deleted (nothing uses them).
    """
    names = dict(session.exec(select(Account.id, Account.name)).all())
    used_in: dict[int, set[int]] = {}
    operations: dict[int, int] = {}
    for instrument_id, account_id in session.exec(select(PortfolioOperation.instrument_id, PortfolioOperation.account_id)).all():
        operations[instrument_id] = operations.get(instrument_id, 0) + 1
        used_in.setdefault(instrument_id, set()).add(account_id)
    incomes: dict[int, int] = {}
    for instrument_id, account_id in session.exec(
        select(Transaction.instrument_id, Transaction.account_id).where(Transaction.instrument_id.is_not(None))
    ).all():
        incomes[instrument_id] = incomes.get(instrument_id, 0) + 1
        used_in.setdefault(instrument_id, set()).add(account_id)
    prices = dict(
        session.exec(select(InstrumentPrice.instrument_id, func.count()).group_by(InstrumentPrice.instrument_id)).all()
    )
    result = []
    for instrument in list_instruments(session):
        accounts = sorted((names.get(account_id, "(compte inconnu)") for account_id in used_in.get(instrument.id, ())), key=str.casefold)
        result.append({
            "instrument": instrument,
            "accounts": accounts,
            "operation_count": operations.get(instrument.id, 0),
            "income_count": incomes.get(instrument.id, 0),
            "price_count": prices.get(instrument.id, 0),
            "deletable": not operations.get(instrument.id) and not incomes.get(instrument.id),
        })
    return result


def create_instrument(session: Session, payload: InstrumentWrite) -> Instrument:
    """Add an instrument (409 for an ISIN already known, 422 for a malformed one)."""
    instrument = Instrument(
        **_instrument_values(session, payload, None),
        kind=payload.kind or "autre",
        quoted_in_percent=bool(payload.quoted_in_percent),
    )
    session.add(instrument)
    session.commit()
    session.refresh(instrument)
    return instrument


def update_instrument(session: Session, instrument_id: int, payload: InstrumentWrite) -> Instrument:
    """Replace the fields of an instrument (its kind is kept when not given).

    A used instrument can neither become nor stop being a fonds en euros: its units would
    suddenly be worth 1.00, or lose that price, which would rewrite every past balance.
    """
    instrument = _instrument(session, instrument_id)
    values = _instrument_values(session, payload, instrument_id)
    kind = payload.kind or instrument.kind
    if kind != instrument.kind and FIXED_PRICE_KIND in (kind, instrument.kind):
        used = session.exec(
            select(func.count()).select_from(PortfolioOperation).where(PortfolioOperation.instrument_id == instrument_id)
        ).one()
        if used:
            raise _error(
                ConflictError,
                f"{instrument.name} a déjà des mouvements : il ne peut pas devenir ou cesser d'être un fonds en euros.",
            )
    if payload.quoted_in_percent is not None:
        values["quoted_in_percent"] = payload.quoted_in_percent
    for field, value in {**values, "kind": kind}.items():
        setattr(instrument, field, value)
    session.add(instrument)
    session.commit()
    session.refresh(instrument)
    return instrument


def delete_instrument(session: Session, instrument_id: int) -> None:
    """Delete an instrument and its prices, unless an operation or an income still uses it."""
    instrument = _instrument(session, instrument_id)
    for model in (PortfolioOperation, Transaction):
        uses = session.exec(select(func.count()).select_from(model).where(model.instrument_id == instrument_id)).one()
        if uses:
            raise _error(ConflictError, f"{instrument.name} est encore utilisé : supprimez d'abord ses mouvements et ses revenus.")
    for price in session.exec(select(InstrumentPrice).where(InstrumentPrice.instrument_id == instrument_id)).all():
        session.delete(price)
    session.delete(instrument)
    session.commit()


def list_operations(session: Session, account_id: int) -> list[PortfolioOperation]:
    """Journal of an account, most recent first."""
    _account(session, account_id)
    return list(
        session.exec(
            select(PortfolioOperation)
            .where(PortfolioOperation.account_id == account_id)
            .order_by(PortfolioOperation.date.desc(), PortfolioOperation.id.desc())
        ).all()
    )


def _check_fixed_price(instrument: Instrument, price: Decimal | None) -> None:
    """A fonds en euros is counted in euros: any other unit price would silently be ignored."""
    if instrument.kind == FIXED_PRICE_KIND and price is not None and price != 1:
        raise _error(ValidationError, f"{instrument.name} est un fonds en euros : son cours est toujours 1,00.")


def _per_unit_price(instrument: Instrument, price: Decimal | None) -> Decimal | None:
    """A price as typed, brought back per unit of nominal for a security quoted in % (103,85 -> 1,0385).

    Applied to what the user enters only (prices, statements, buys and sales): a stored
    operation is never converted, its amount must not change.
    """
    if price is not None and instrument.quoted_in_percent and price >= PERCENT_THRESHOLD:
        return price / 100
    return price


def add_operation(session: Session, account_id: int, payload: PortfolioOperationWrite) -> PortfolioOperation:
    """Add a buy, a sale or a statement to the journal of an account."""
    _portfolio_account(session, account_id)
    instrument = _instrument(session, payload.instrument_id)
    _check_fixed_price(instrument, payload.unit_price)
    operation = PortfolioOperation(account_id=account_id, **payload.model_dump())
    operation.unit_price = _per_unit_price(instrument, payload.unit_price)
    session.add(operation)
    _check_journal(session, account_id)
    session.commit()
    session.refresh(operation)
    return operation


def opens_position(session: Session, operation: PortfolioOperation) -> bool:
    """True for a statement that gives units to a security not held just before it.

    Such units are a starting position: they add to the net worth, but are neither money spent
    nor a gain (portfolio_gains), so whoever records them is told (I-333).
    """
    if operation.kind != "statement" or not operation.quantity:
        return False
    journal = ordered(
        session.exec(
            select(PortfolioOperation).where(
                PortfolioOperation.account_id == operation.account_id,
                PortfolioOperation.instrument_id == operation.instrument_id,
            )
        ).all()
    )
    before = journal[:next(index for index, row in enumerate(journal) if row.id == operation.id)]
    return not replay(before).get(operation.instrument_id, Position(ZERO, ZERO)).quantity


def _operation(session: Session, operation_id: int) -> PortfolioOperation:
    """Load an operation of the journal or raise NotFoundError."""
    operation = session.get(PortfolioOperation, operation_id)
    if operation is None:
        raise _error(NotFoundError, "Mouvement introuvable")
    return operation


def update_operation(session: Session, operation_id: int, payload: PortfolioOperationWrite) -> PortfolioOperation:
    """Replace an operation; it stays in its account.

    A price resent as stored is kept as it is (see _per_unit_price): editing the date of an
    old operation must not change its amount.
    """
    operation = _operation(session, operation_id)
    instrument = _instrument(session, payload.instrument_id)
    _check_fixed_price(instrument, payload.unit_price)
    price = payload.unit_price
    if (payload.instrument_id, price) != (operation.instrument_id, operation.unit_price):
        price = _per_unit_price(instrument, price)
    for field, value in payload.model_dump().items():
        setattr(operation, field, value)
    operation.unit_price = price
    session.add(operation)
    _check_journal(session, operation.account_id)
    session.commit()
    session.refresh(operation)
    return operation


def delete_operation(session: Session, operation_id: int) -> None:
    """Delete an operation, unless a later sale needs it."""
    operation = _operation(session, operation_id)
    account_id = operation.account_id
    session.delete(operation)
    _check_journal(session, account_id)
    session.commit()


def delete_operations(session: Session, operation_ids: list[int]) -> dict:
    """Delete several journal lines at once after a backup of the database (MCP tool).

    All or nothing: an unknown id refuses the call before anything is written, and a deletion
    that would leave a later sale without its units rolls everything back. The backup is taken
    once every id is known, as transactions_service.delete_transactions does.
    Returns {deleted, deleted_ids, backup} (backup None when the database file does not exist).
    """
    from backend import database
    from backend.services.backup import create_backup

    operations = session.exec(select(PortfolioOperation).where(PortfolioOperation.id.in_(operation_ids))).all()
    missing = sorted(set(operation_ids) - {row.id for row in operations})
    if missing:
        listed = ", ".join(str(operation_id) for operation_id in missing)
        raise _error(NotFoundError, f"Mouvement introuvable (id {listed}) : rien n'a été supprimé.")
    backup = None
    if database.DB_PATH is not None and database.DB_PATH.exists():
        backup = create_backup(database.DB_PATH, database.BACKUPS_DIR).name
    accounts = {row.account_id for row in operations}
    for row in operations:
        session.delete(row)
    for account_id in sorted(accounts):
        _check_journal(session, account_id)
    session.commit()
    return {"deleted": len(operations), "deleted_ids": sorted(row.id for row in operations), "backup": backup}


def _put_price(session: Session, instrument: Instrument, on: date, price: Decimal, source: str) -> None:
    """Set the price of one instrument on one day, without commit."""
    if not price.is_finite() or price < 0 or price > MAX_PRICE:
        raise _error(ValidationError, f"{instrument.name} : cours invalide.")
    if on > date.today():
        # It would stay the latest price and hide every correct one entered before that day.
        raise _error(ValidationError, "La date d'un cours ne peut pas être dans le futur.")
    _check_fixed_price(instrument, price)
    if instrument.kind == FIXED_PRICE_KIND:
        return
    price = _per_unit_price(instrument, price)
    row = session.exec(
        select(InstrumentPrice).where(InstrumentPrice.instrument_id == instrument.id, InstrumentPrice.date == on)
    ).first()
    if row is None:
        row = InstrumentPrice(instrument_id=instrument.id, date=on, price=price)
    row.price, row.source = price, source
    session.add(row)


def list_prices(session: Session, instrument_id: int) -> list[InstrumentPrice]:
    """Recorded prices of an instrument, most recent first (prices of trades are in the journal)."""
    _instrument(session, instrument_id)
    return list(
        session.exec(
            select(InstrumentPrice)
            .where(InstrumentPrice.instrument_id == instrument_id)
            .order_by(InstrumentPrice.date.desc())
        ).all()
    )


def delete_price(session: Session, instrument_id: int, on: date) -> None:
    """Delete the price of an instrument on one day."""
    row = session.exec(
        select(InstrumentPrice).where(InstrumentPrice.instrument_id == instrument_id, InstrumentPrice.date == on)
    ).first()
    if row is None:
        raise _error(NotFoundError, "Cours introuvable")
    session.delete(row)
    session.commit()


def set_prices(session: Session, on: date, prices: dict[int, Decimal], source: str = "manual") -> None:
    """Set the prices of several instruments on one day, replacing those of that day; all or nothing."""
    try:
        for instrument_id, price in prices.items():
            _put_price(session, _instrument(session, instrument_id), on, price, source)
    except ServiceError:
        session.rollback()
        raise
    session.commit()


def set_dated_prices(session: Session, items: list[DatedPrice], source: str) -> None:
    """Set prices each on its own day (online prices are dated by their market); all or nothing."""
    try:
        for item in items:
            _put_price(session, _instrument(session, item.instrument_id), item.date, item.price, source)
    except ServiceError:
        session.rollback()
        raise
    session.commit()


def save_statement(session: Session, account_id: int, on: date, lines: list[StatementLine]) -> list[str]:
    """Record what a paper statement says: units, price and optionally cost of each instrument.

    Only what differs is written: units already right at that date create no operation. A
    statement already saved that day is corrected rather than doubled, and keeps its cost when
    the line gives none. All or nothing.
    Returns the names of the securities not held until then (see opens_position).
    """
    _portfolio_account(session, account_id)
    if len({line.instrument_id for line in lines}) != len(lines):
        raise _error(ValidationError, "Un titre figure deux fois dans le relevé.")
    operations = session.exec(
        select(PortfolioOperation).where(PortfolioOperation.account_id == account_id).order_by(PortfolioOperation.id)
    ).all()
    positions = replay(operations, on)
    same_day = {row.instrument_id: row for row in operations if row.kind == "statement" and row.date == on}
    opened: list[str] = []
    try:
        for line in lines:
            instrument = _instrument(session, line.instrument_id)
            if line.price is not None:
                _put_price(session, instrument, on, line.price, "manual")
            held = positions.get(instrument.id, Position(ZERO, ZERO))
            quantity = held.quantity if line.quantity is None else line.quantity
            if quantity == held.quantity and (line.cost is None or (held.cost_known and line.cost == held.cost)):
                continue
            row = same_day.get(instrument.id) or PortfolioOperation(
                account_id=account_id, instrument_id=instrument.id, date=on, kind="statement", quantity=quantity
            )
            row.quantity = quantity
            if line.cost is not None:
                row.cost = line.cost
            session.add(row)
            if quantity and not held.quantity:
                opened.append(instrument.name)
    except ServiceError:
        session.rollback()
        raise
    _check_journal(session, account_id)
    session.commit()
    return opened


PERIODS = {
    # key: start of the period from its end
    "week": lambda end: end - timedelta(days=7),
    "weeks4": lambda end: end - timedelta(days=28),
    "months3": lambda end: _months_before(end, 3),
    "ytd": lambda end: date(end.year - 1, 12, 31),
    "year1": lambda end: _months_before(end, 12),
    "years3": lambda end: _months_before(end, 36),
}
"""Periods of the returns screen (Money's RT semaine to RT 3 ans).

The starting price of a period is the last price known at or before its start, however old
(C-173): prices are entered about every 15 days, so a recent one is often missing, and Money
does the same. The period stays empty only when the security has no price before its start.
"""


def _months_before(day: date, months: int) -> date:
    """Same day some months earlier, the last day of the month when it does not exist (31 -> 30)."""
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    for last in (day.day, 30, 29, 28):
        try:
            return date(year, month + 1, min(day.day, last))
        except ValueError:
            continue
    raise AssertionError("unreachable")


def _period_prices(book: PriceBook, instrument_id: int, end: date) -> dict[str, Decimal | None]:
    """Starting price of every period (last price known at or before its start), None when there is none."""
    prices: dict[str, Decimal | None] = {}
    for key, start_of in PERIODS.items():
        known = book.at(instrument_id, start_of(end))
        prices[key] = known[1] if known else None
    return prices


def _returns_totals(
    lines: list[dict], flows_by_line: list[list[Flow] | None], starts: list[dict], end: date, sold: list[tuple[Decimal, list[Flow]]]
) -> dict:
    """Totals of the securities of an account (cash left out), over the lines whose money is known.

    sold: (income, flows) of each security sold in full, worth nothing now: its result stays in
    the account's income, plus-value and returns, as in Money. A period of the account is the
    change in value of the securities held at its end, at the starting and ending prices, over
    the lines that have both.

    Income and gain are summed over the same lines as the plus-value (known money, plus the
    securities sold), so that income + gain = plus-value on the total row too (C-161): the
    income of a line at an unknown cost shows on its line, not in a total marked partial.
    """
    known = [(line, flows) for line, flows in zip(lines, flows_by_line) if flows is not None]
    flows = [flow for _, line_flows in known for flow in line_flows] + [flow for _, sold_flows in sold for flow in sold_flows]
    sold_income = sum((income for income, _ in sold), ZERO)
    # The trades alone give the gain. Taking the incomes off the sum of the flows showed them as
    # a loss when a sale restarted the history and the flows no longer held them.
    sold_gain = sum((flow.amount for _, sold_flows in sold for flow in sold_flows if flow.put_in), ZERO)
    sold_plus_value = sold_income + sold_gain
    value = sum((line["value"] for line in lines), ZERO)
    known_value = sum((line["value"] for line, _ in known), ZERO)
    periods: dict[str, Decimal | None] = {}
    for key in PERIODS:
        pairs = [(line, start[key]) for line, start in zip(lines, starts) if start[key] is not None and line["price"] is not None]
        before = sum((line["quantity"] * price for line, price in pairs), ZERO)
        after = sum((line["quantity"] * line["price"] for line, _ in pairs), ZERO)
        periods[key] = price_performance(before, after) if pairs else None
    gains = [line["plus_value"] for line, _ in known if line["plus_value"] is not None]
    some = bool(known or sold)
    return {
        "invested": sum((line["cost"] for line in lines if line["cost"] is not None), ZERO),
        "value": value,
        "income": sum((line["income"] for line, _ in known), ZERO) + sold_income,
        "gain": sum((line["gain"] for line, _ in known if line["gain"] is not None), ZERO) + sold_gain,
        "plus_value": sum(gains, ZERO) + sold_plus_value if gains or sold else None,
        "sold_income": sold_income if sold else None,
        "sold_gain": sold_gain if sold else None,
        "sold_plus_value": sold_plus_value if sold else None,
        "rt_total": total_return(flows, known_value) if some else None,
        "rt_annual": annual_return(sorted(flows, key=lambda flow: flow.day), known_value, end) if some else None,
        "periods": periods,
        "partial": len(known) != len(lines),
    }


def _kind_groups(lines: list[dict], flows_by_line: list[list[Flow] | None], starts: list[dict], end: date) -> list[dict]:
    """Subtotals of the securities held, one per kind (action, etf...), for the "Grouper par type" option.

    Computed here rather than in the browser: the annual return of a group is an internal rate of
    return over its flows, which no sum of the lines gives. The securities sold in full are left
    out of every group (they have no line); they keep their own row under the groups, so that the
    groups plus that row give the account total. Groups follow the order of INSTRUMENT_KINDS, the
    kinds not in it (none expected) last.
    """
    by_kind: dict[str, list[int]] = {}
    for index, line in enumerate(lines):
        by_kind.setdefault(line["instrument"]["kind"], []).append(index)
    rank = {kind: position for position, kind in enumerate(INSTRUMENT_KINDS)}
    groups = []
    for kind in sorted(by_kind, key=lambda key: (rank.get(key, len(rank)), key)):
        picked = by_kind[kind]
        totals = _returns_totals(
            [lines[i] for i in picked], [flows_by_line[i] for i in picked], [starts[i] for i in picked], end, [])
        groups.append({"kind": kind, "totals": totals})
    return groups


def portfolio_context(session: Session) -> dict:
    """What every account_portfolio call reads whole: the journal, the prices and the instruments.

    Loaded once by the callers that go through every account (held_quotes, the list of
    accounts) instead of once per account (C-160).
    """
    journal = session.exec(select(PortfolioOperation)).all()
    return {
        "journal": journal,
        "book": PriceBook(session.exec(select(InstrumentPrice)).all(), journal),
        "instruments": {row.id: row for row in session.exec(select(Instrument)).all()},
    }


def _holdings(session: Session, account_id: int, as_of: date | None, context: dict) -> dict:
    """Lines held by an account at a date, with what the totals need: flows, starting prices, sold securities.

    Shared by account_portfolio (one account) and returns_overview (every account together),
    which feeds the lines of all the accounts to _returns_totals at once.
    Returns own (the account's journal), lines (in journal order), flows_by_line, starts, sold
    and end (the day the flows and periods are measured at).
    """
    journal, book, instruments = context["journal"], context["book"], context["instruments"]
    own = [row for row in journal if row.account_id == account_id]
    query = select(Transaction).where(
        Transaction.account_id == account_id,
        Transaction.instrument_id.is_not(None),
        Transaction.is_transfer.is_(False),
    )
    if as_of is not None:
        query = query.where(Transaction.date <= as_of)
    income_rows = session.exec(query).all()
    # Without a date the value counts every operation, future ones included: so do the flows.
    end = as_of or max([date.today()] + [row.date for row in own] + [row.date for row in income_rows])
    incomes: dict[int, list[Flow]] = {}
    for row in income_rows:
        incomes.setdefault(row.instrument_id, []).append(Flow(row.date, Decimal(str(row.amount)), put_in=False))

    lines, flows_by_line, starts, sold = [], [], [], []
    for instrument_id, position in replay(own, as_of).items():
        if not position.quantity:
            sold_flows = instrument_flows([row for row in own if row.instrument_id == instrument_id], incomes.get(instrument_id, []), end)
            income = sum((flow.amount for flow in incomes.get(instrument_id, [])), ZERO)
            sold.append((income, sold_flows or []))
            continue
        instrument = instruments[instrument_id]
        fixed = instrument.kind == FIXED_PRICE_KIND
        known = None if fixed else book.at(instrument_id, as_of)
        price = Decimal("1") if fixed else (known[1] if known else None)
        value = holding_value(position, instrument.kind, price)
        gain = value - position.cost if position.cost_known else None
        income = sum((flow.amount for flow in incomes.get(instrument_id, [])), ZERO)
        flows = instrument_flows([row for row in own if row.instrument_id == instrument_id], incomes.get(instrument_id, []), end)
        start = {key: None for key in PERIODS} if fixed else _period_prices(book, instrument_id, end)
        flows_by_line.append(flows)
        starts.append(start)
        lines.append({
            "instrument": instrument.model_dump(),
            "quantity": position.quantity,
            "price": price,
            "price_date": known[0] if known else None,
            "priced": price is not None,
            "value": value,
            "cost": position.cost if position.cost_known else None,
            "gain": gain,
            "income": income,
            "plus_value": gain + income if gain is not None and flows is not None else None,
            "rt_total": total_return(flows, value),
            "rt_annual": annual_return(flows, value, end),
            "periods": {key: price_performance(start[key], price) for key in PERIODS},
        })
    return {"own": own, "lines": lines, "flows_by_line": flows_by_line, "starts": starts, "sold": sold, "end": end}


def account_portfolio(session: Session, account_id: int, as_of: date | None = None, context: dict | None = None) -> dict:
    """Holdings of an account at a date: one line per instrument held, cash and total.

    as_of None means everything recorded, future operations included, like account balances.
    context: the result of portfolio_context(), to share between the accounts of one request.
    """
    account = _account(session, account_id)
    held = _holdings(session, account_id, as_of, context or portfolio_context(session))
    own, lines, flows_by_line, starts, sold, end = (
        held["own"], held["lines"], held["flows_by_line"], held["starts"], held["sold"], held["end"])
    totals = _returns_totals(lines, flows_by_line, starts, end, sold)
    groups = _kind_groups(lines, flows_by_line, starts, end)
    order = sorted(range(len(lines)), key=lambda index: (lines[index]["instrument"]["name"].casefold(), lines[index]["instrument"]["id"]))
    lines = [lines[index] for index in order]

    query = select(func.sum(Transaction.amount)).where(Transaction.account_id == account_id)
    if as_of is not None:
        query = query.where(Transaction.date <= as_of)
    bank = Decimal(str(account.opening_balance + (session.exec(query).one() or 0.0)))
    cash = round_cents(bank + cash_effect(own, as_of))
    return {
        "account_id": account.id,
        "account_name": account.name,
        "as_of": as_of,
        "lines": lines,
        "cash": cash,
        "total": cash + sum((row["value"] for row in lines), ZERO),
        "totals": totals,
        "groups": groups,
    }


def held_quotes(session: Session) -> list[dict]:
    """Securities held in open portfolio accounts, with their latest price and the names of the accounts.

    Fonds en euros are left out: their price is always 1.00.
    """
    accounts = session.exec(
        select(Account)
        .where(Account.has_portfolio.is_(True), Account.is_closed.is_(False))
        .order_by(Account.sort_order, Account.id)
    ).all()
    quotes: dict[int, dict] = {}
    context = portfolio_context(session)
    for account in accounts:
        for line in account_portfolio(session, account.id, context=context)["lines"]:
            if line["instrument"]["kind"] == FIXED_PRICE_KIND:
                continue
            quote = quotes.setdefault(
                line["instrument"]["id"],
                {"instrument": line["instrument"], "price": line["price"], "price_date": line["price_date"], "accounts": []},
            )
            quote["accounts"].append(account.name)
    return sorted(quotes.values(), key=lambda row: (row["instrument"]["name"].casefold(), row["instrument"]["id"]))


def list_portfolio_accounts(session: Session) -> list[dict]:
    """Accounts that hold securities, closed ones included, in the order of the account list.

    last_date is the latest statement of the account or price of a security it holds: the
    screen uses it to point at accounts not updated for a while.
    """
    accounts = session.exec(
        select(Account).where(Account.has_portfolio.is_(True)).order_by(Account.sort_order, Account.id)
    ).all()
    statements = dict(
        session.exec(
            select(PortfolioOperation.account_id, func.max(PortfolioOperation.date))
            .where(PortfolioOperation.kind == "statement")
            .group_by(PortfolioOperation.account_id)
        ).all()
    )
    result = []
    context = portfolio_context(session)
    for account in accounts:
        portfolio = account_portfolio(session, account.id, context=context)
        dates = [row["price_date"] for row in portfolio["lines"]] + [statements.get(account.id)]
        result.append({
            "account_id": account.id,
            "account_name": account.name,
            "is_closed": account.is_closed,
            "cash": portfolio["cash"],
            "total": portfolio["total"],
            "instrument_count": len(portfolio["lines"]),
            "plus_value": portfolio["totals"]["plus_value"],
            "rt_total": portfolio["totals"]["rt_total"],
            "rt_annual": portfolio["totals"]["rt_annual"],
            "last_date": max((day for day in dates if day is not None), default=None),
        })
    return result


def returns_overview(session: Session, as_of: date | None = None) -> dict:
    """Returns of every open portfolio account (Rendements view of the Placements home), and their total.

    The total is not an average of the accounts: the securities of all the accounts go through
    _returns_totals together, so a period is the change in value of everything held, and the
    annual return an internal rate of return over all the flows. Securities sold in full count as
    in each account. Closed accounts are left out, like in the tiles of the home.
    as_of: as in account_portfolio (None for everything recorded).
    """
    accounts = session.exec(
        select(Account)
        .where(Account.has_portfolio.is_(True), Account.is_closed.is_(False))
        .order_by(Account.sort_order, Account.id)
    ).all()
    context = portfolio_context(session)
    rows = []
    lines, flows_by_line, starts, sold, ends = [], [], [], [], []
    for account in accounts:
        held = _holdings(session, account.id, as_of, context)
        totals = _returns_totals(held["lines"], held["flows_by_line"], held["starts"], held["end"], held["sold"])
        rows.append({"account_id": account.id, "account_name": account.name, "totals": totals})
        lines += held["lines"]
        flows_by_line += held["flows_by_line"]
        starts += held["starts"]
        sold += held["sold"]
        ends.append(held["end"])
    totals = _returns_totals(lines, flows_by_line, starts, max(ends, default=date.today()), sold)
    return {"accounts": rows, "totals": totals}
