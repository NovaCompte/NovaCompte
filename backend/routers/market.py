"""REST routes of the Bourse tab (/market): the watchlist, the security search and the charts.

Thin wrappers around watchlist_service and market_data. Yahoo outages surface as 503,
unknown symbols as 404 (chart) or 422 (add), duplicates as 409.
"""

from fastapi import APIRouter, Depends, Query, Response
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import WatchlistAdd, WatchlistOrder
from backend.services import market_data, watchlist_service

router = APIRouter(prefix="/market", tags=["market"])


@router.get("/watchlist")
def get_watchlist(
    quotes: bool = True, period: str = "1J", session: Session = Depends(get_db_session)
) -> list[dict]:
    """Followed securities with their quote; a security Yahoo cannot give carries `error`.

    period (1J by default, a key of market_data.PERIODS) is the span of the small curve of
    each row and of its change: the day change on 1J, the change over the period otherwise.
    quotes=false returns the list alone, without reaching Yahoo (the security sheet of the
    Placements tab only needs to know whether a symbol is already followed).
    """
    if not quotes:
        return [watchlist_service.item_dict(item) for item in watchlist_service.list_items(session)]
    return watchlist_service.watchlist_with_quotes(session, period)


@router.post("/watchlist", status_code=201)
def add_to_watchlist(payload: WatchlistAdd, session: Session = Depends(get_db_session)) -> dict:
    """Follow a security chosen in the search results."""
    item = watchlist_service.add_item(
        session, payload.symbol, payload.name, payload.quote_type, payload.exchange
    )
    return watchlist_service.item_dict(item)


@router.delete("/watchlist/{item_id}", status_code=204)
def remove_from_watchlist(item_id: int, session: Session = Depends(get_db_session)) -> Response:
    """Stop following a security."""
    watchlist_service.remove_item(session, item_id)
    return Response(status_code=204)


@router.put("/watchlist/order")
def reorder_watchlist(payload: WatchlistOrder, session: Session = Depends(get_db_session)) -> list[dict]:
    """Set the order of the list from the complete list of ids (without quotes)."""
    return [watchlist_service.item_dict(item) for item in watchlist_service.reorder(session, payload.item_ids)]


@router.get("/search")
def search_securities(q: str = Query(..., min_length=1, max_length=100)) -> list[dict]:
    """Securities matching a name or a symbol, read from Yahoo."""
    return market_data.search(q)


@router.get("/isin")
def get_isin(symbol: str = Query(..., min_length=1, max_length=40)) -> dict:
    """ISIN of a symbol of a Euronext market, read from Euronext; null when unknown or unreachable."""
    return {"isin": market_data.isin_of(symbol)}


@router.get("/chart")
def get_chart(
    symbol: str = Query(..., min_length=1, max_length=40),
    period: str = "1A",
) -> dict:
    """Quote and curve of one security over a period (1J, 1S, 1M, 6M, 1A, 5A or Max).

    The symbol is a query parameter rather than a path segment: symbols such as ^FCHI or
    EURUSD=X do not travel well in a path. It is upper-cased like the watchlist symbols, so
    that "ai.pa" and "AI.PA" share one cache entry.
    """
    return market_data.chart(symbol.strip().upper(), period)


@router.get("/eur-rate")
def get_eur_rate(currency: str = Query(..., min_length=1, max_length=8)) -> dict:
    """Value in euros of one unit of a currency ({currency, rate, market_time}), read from Yahoo.

    Used to value in euros a security quoted in another currency (an American share): only
    the currency code leaves the machine.
    """
    return market_data.eur_rate(currency.strip())
