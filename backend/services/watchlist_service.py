"""The list of securities followed in the Bourse tab (watchlist_items).

The list lives in the database, so it follows the backups and the full export; the quotes
do not, they come from market_data each time the tab is shown.
"""

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from backend.models import WatchlistItem
from backend.services import market_data
from backend.services.errors import ConflictError, NotFoundError, ServiceError, ValidationError

# Quotes are fetched in parallel: one Yahoo call per security would add up on a long list.
MAX_PARALLEL_QUOTES = 6


def list_items(session: Session) -> list[WatchlistItem]:
    """Every followed security, in the user's order."""
    return list(session.exec(select(WatchlistItem).order_by(WatchlistItem.sort_order, WatchlistItem.id)))


def _renumber(session: Session, items: list[WatchlistItem]) -> None:
    """Give the items the orders 0..n-1 in the order of the list."""
    for order, item in enumerate(items):
        if item.sort_order != order:
            item.sort_order = order
            session.add(item)


def add_item(
    session: Session, symbol: str, name: str, quote_type: str | None, exchange: str | None
) -> WatchlistItem:
    """Follow a security, placed last.

    The symbol is checked against Yahoo first (which also gives its currency): an unknown
    symbol raises ValidationError, an outage lets MarketDataUnavailable through, and nothing
    is stored in either case. A symbol already followed raises ConflictError.
    """
    symbol = symbol.strip().upper()
    if not symbol:
        raise ValidationError("symbol is required", "Le symbole est obligatoire.")
    if session.exec(select(WatchlistItem).where(WatchlistItem.symbol == symbol)).first():
        raise ConflictError(f"{symbol} is already followed", "Cette valeur est déjà dans la liste.")
    try:
        quote = market_data.chart(symbol, "1J")
    except market_data.UnknownSymbol as error:
        raise ValidationError(error.message, error.message_fr) from error
    item = WatchlistItem(
        symbol=symbol,
        name=(name or "").strip() or symbol,
        quote_type=quote_type,
        exchange=exchange,
        currency=quote.get("currency"),
        sort_order=len(list_items(session)),
    )
    session.add(item)
    try:
        session.commit()
    except IntegrityError as error:
        # Two simultaneous adds of the same symbol both pass the check above; the unique
        # index stops the second one, which must read as a duplicate, not as a crash.
        session.rollback()
        raise ConflictError(f"{symbol} is already followed", "Cette valeur est déjà dans la liste.") from error
    session.refresh(item)
    return item


def remove_item(session: Session, item_id: int) -> None:
    """Stop following a security; the next ones move up."""
    item = session.get(WatchlistItem, item_id)
    if item is None:
        raise NotFoundError(f"Watchlist item {item_id} not found", "Valeur introuvable dans la liste.")
    session.delete(item)
    session.flush()
    _renumber(session, list_items(session))
    session.commit()


def reorder(session: Session, item_ids: list[int]) -> list[WatchlistItem]:
    """Set the order from the complete list of item ids (same rule as the dashboard blocks)."""
    items = list_items(session)
    by_id = {item.id: item for item in items}
    if len(item_ids) != len(set(item_ids)) or set(item_ids) != set(by_id):
        raise ValidationError(
            "item_ids must list every followed security exactly once",
            "item_ids doit contenir chaque valeur suivie, une seule fois.",
        )
    _renumber(session, [by_id[item_id] for item_id in item_ids])
    session.commit()
    return list_items(session)


def item_dict(item: WatchlistItem) -> dict:
    """Public fields of a followed security, as REST returns them."""
    return {
        "id": item.id, "symbol": item.symbol, "name": item.name, "quote_type": item.quote_type,
        "exchange": item.exchange, "currency": item.currency,
    }


def _quote_or_error(symbol: str, period: str = "1J") -> tuple[dict | None, str | None, str | None]:
    """Quote of one symbol over a period, or the French error text and its kind when it cannot be read.

    change_pct is the day change (from yesterday's close) on 1J and the change from the first
    point of the period otherwise, so that it always matches the small curve drawn from spark.
    The kind is "unknown" (Yahoo no longer knows the symbol, e.g. delisted) or "unavailable"
    (no connection, Yahoo down): only the second one deserves the "no connection" banner.
    """
    try:
        chart = market_data.chart(symbol, period)
    except market_data.UnknownSymbol as error:
        return None, error.message_fr or error.message, "unknown"
    except ServiceError as error:
        return None, error.message_fr or error.message, "unavailable"
    return {
        "price": chart.get("price"),
        "change_pct": chart.get("change_pct") if period == "1J" else chart.get("period_change_pct"),
        "spark": [point["c"] for point in chart.get("points") or []],
        "fetched_at": chart.get("fetched_at"),
    }, None, None


def watchlist_with_quotes(session: Session, period: str = "1J") -> list[dict]:
    """The list with each security's quote over `period` (a key of market_data.PERIODS, 1J by
    default); a security in error carries its error and error_kind ("unknown" or
    "unavailable"), the others still show.

    An unknown period raises ValidationError up front: inside the per-symbol calls it would
    read as an outage of every security.
    """
    if period not in market_data.PERIODS:
        raise ValidationError(f"Unknown period: {period}", f"Période inconnue : {period}.")
    items = list_items(session)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_QUOTES, len(items))) as pool:
        quotes = list(pool.map(lambda symbol: _quote_or_error(symbol, period), [item.symbol for item in items]))
    rows = []
    for item, (quote, error, kind) in zip(items, quotes):
        row = item_dict(item)
        row["quote"] = quote
        row["error"] = error
        row["error_kind"] = kind
        rows.append(row)
    return rows
