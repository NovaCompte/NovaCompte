"""Stock market data for the Bourse tab, read from Yahoo Finance (and ISINs from Euronext).

This is the only module of the application that reaches the internet, and the only place
that knows Yahoo and Euronext. Yahoo never gives an ISIN: isin_of() reads it from the
instrument search of Euronext, for the symbols of a Euronext market. Yahoo's endpoints are unofficial and may change without notice: keeping all
of it here means a breakage, or a switch to another provider, touches one file. Callers get
a neutral format (search results and chart dicts) and two errors, never raw Yahoo fields.

Only the symbols the user follows and the text they search leave the machine: no account,
amount or personal data is ever sent.

Answers are kept in a small in-memory cache so that switching periods or tabs does not
query Yahoo on every click: 120 s for the intraday period, 900 s for the others. A failed
call (outage, timeout) is remembered for FAILURE_TTL seconds too, so that a slow or absent
Yahoo costs one timeout per symbol and period, not one per click.
"""

import re
import threading
import time
from typing import Any
from urllib.parse import quote

import httpx

from backend.services.errors import NotFoundError, ServiceError, ValidationError

SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
# Instrument search of the Euronext site (unofficial, like Yahoo's): a list of
# {isin, mic, label, ...}, the trading symbol inside the label's <span class='symbol'>.
EURONEXT_SEARCH_URL = "https://live.euronext.com/en/instrumentSearch/searchJSON"
# Yahoo suffix -> Euronext market (MIC) whose lines carry the same trading symbol.
EURONEXT_MICS = {".PA": "XPAR", ".AS": "XAMS", ".BR": "XBRU", ".LS": "XLIS", ".OL": "XOSL"}
ISIN_TTL = 86400
ISIN_PATTERN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
# Yahoo refuses requests without a browser-like User-Agent.
HEADERS = {"User-Agent": "Mozilla/5.0"}
TIMEOUT_SECONDS = 8

# Period shown in the tab -> (Yahoo range, Yahoo interval), each checked against Yahoo.
PERIODS: dict[str, tuple[str, str]] = {
    "1J": ("1d", "5m"),
    "1S": ("5d", "30m"),
    "1M": ("1mo", "1d"),
    "6M": ("6mo", "1d"),
    "1A": ("1y", "1d"),
    "5A": ("5y", "1wk"),
    "Max": ("max", "1mo"),
}
INTRADAY_TTL = 120
DEFAULT_TTL = 900
FAILURE_TTL = 60

# Replaced by an httpx.MockTransport in the tests, so that no test reaches the network.
_TRANSPORT: httpx.BaseTransport | None = None

_cache: dict[tuple[str, str], tuple[float, dict]] = {}
# (symbol, period) -> (expiry, error): outages remembered for FAILURE_TTL seconds.
_failures: dict[tuple[str, str], tuple[float, Exception]] = {}
_cache_lock = threading.Lock()


class MarketDataUnavailable(ServiceError):
    """Yahoo could not be reached or refused the request (HTTP 503)."""

    status_code = 503

    def __init__(self, detail: str = "") -> None:
        super().__init__(
            f"Market data unavailable{': ' + detail if detail else ''}",
            "Cours indisponibles : pas de connexion ou service Yahoo injoignable.",
        )


class MarketDataFormatError(MarketDataUnavailable):
    """Yahoo answered in a shape this module does not read (HTTP 503).

    Its endpoints are unofficial and may change without notice: a clear message, in French
    for the screen too, rather than a crash (HTTP 500).
    """

    def __init__(self) -> None:
        message = ("Cours indisponibles : la réponse de Yahoo n'a pas le format attendu. "
                   "Yahoo a peut-être changé son service.")
        ServiceError.__init__(self, message, message)


# What reading an answer of an unexpected shape raises.
_FORMAT_ERRORS = (AttributeError, TypeError, ValueError, KeyError, IndexError, OverflowError)


class UnknownSymbol(NotFoundError):
    """Yahoo knows no quote for this symbol (HTTP 404)."""

    def __init__(self, symbol: str) -> None:
        super().__init__(f"Unknown symbol: {symbol}", f"Symbole inconnu : {symbol}.")
        self.symbol = symbol


def clear_cache() -> None:
    """Forget every cached chart (used by the tests)."""
    with _cache_lock:
        _cache.clear()
        _failures.clear()


def _get_json(url: str, params: dict[str, Any]) -> dict:
    """GET a Yahoo URL and return its JSON body.

    A body carrying chart.error is returned whatever the status: Yahoo answers an unknown
    symbol with HTTP 404 and that error, which must read as "unknown symbol", not as an outage.
    Raises MarketDataUnavailable on a network error, a timeout or any other non-200 answer.
    """
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, headers=HEADERS, transport=_TRANSPORT) as client:
            response = client.get(url, params=params)
    except httpx.HTTPError as error:
        raise MarketDataUnavailable(type(error).__name__) from error
    try:
        body = response.json()
    except ValueError:
        body = None
    chart_block = body.get("chart") if isinstance(body, dict) else None
    if isinstance(chart_block, dict) and chart_block.get("error"):
        return body
    if response.status_code != 200 or not isinstance(body, dict):
        raise MarketDataUnavailable(f"HTTP {response.status_code}")
    return body


def isin_of(symbol: str) -> str | None:
    """ISIN of a Yahoo symbol of a Euronext market (SU.PA -> FR0000121972), else None.

    Only the base symbol is sent to Euronext. The line kept is the one of the same market
    and the same trading symbol: a search also returns options, leveraged products and
    other venues of the security. Never raises: an ISIN is a help, its absence is not an
    error (offline, Euronext down or changed). Answers, empty ones too, are kept a day.
    """
    suffix = next((key for key in EURONEXT_MICS if symbol.upper().endswith(key)), None)
    if suffix is None:
        return None
    base, mic = symbol[: -len(suffix)].upper(), EURONEXT_MICS[suffix]
    key = ("isin", symbol.upper())
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
    if cached and cached[0] > now:
        return cached[1]["isin"]
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, headers=HEADERS, transport=_TRANSPORT) as client:
            response = client.get(EURONEXT_SEARCH_URL, params={"q": base})
        hits = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(hits, list):
        return None
    isin = None
    for hit in hits:
        if not isinstance(hit, dict) or hit.get("mic") != mic:
            continue
        found = re.search(r"class='symbol'>([^<]*)<", str(hit.get("label") or ""))
        candidate = str(hit.get("isin") or "").upper()
        if found and found.group(1).strip().upper() == base and ISIN_PATTERN.match(candidate):
            isin = candidate
            break
    with _cache_lock:
        _cache[key] = (now + ISIN_TTL, {"isin": isin})
    return isin


def search(query: str, limit: int = 8) -> list[dict]:
    """Securities matching a name or a symbol: [{symbol, name, quote_type, exchange}]."""
    body = _get_json(SEARCH_URL, {"q": query, "quotesCount": limit, "newsCount": 0})
    results = []
    try:
        for item in body.get("quotes") or []:
            symbol = item.get("symbol")
            if not symbol:
                continue
            results.append({
                "symbol": symbol,
                "name": item.get("longname") or item.get("shortname") or symbol,
                "quote_type": item.get("quoteType"),
                "exchange": item.get("exchDisp") or item.get("exchange"),
            })
    except _FORMAT_ERRORS as error:
        raise MarketDataFormatError() from error
    return results[:limit]


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _first(values: list) -> Any:
    return next((value for value in values if value is not None), None)


def _parse_chart(symbol: str, period: str, body: dict) -> dict:
    """Turn a Yahoo chart answer into the neutral chart dict described in chart()."""
    chart_block = body["chart"]
    results = chart_block.get("result") or []
    if chart_block.get("error") or not results:
        raise UnknownSymbol(symbol)
    result = results[0]
    meta = result.get("meta") or {}
    quote_block = ((result.get("indicators") or {}).get("quote") or [{}])[0] or {}
    timestamps = result.get("timestamp") or []
    closes = quote_block.get("close") or []
    opens = quote_block.get("open") or []
    points = [
        {"t": int(stamp), "c": float(close)}
        for stamp, close in zip(timestamps, closes)
        if close is not None
    ]

    price = meta.get("regularMarketPrice")
    if price is None and points:
        price = points[-1]["c"]
    change_pct = meta.get("regularMarketChangePercent")
    # Outside the intraday range, chartPreviousClose is the start of the range, not yesterday.
    previous_close = meta.get("previousClose")
    if previous_close is None and period == "1J":
        previous_close = meta.get("chartPreviousClose")
    if previous_close is None and price is not None and change_pct is not None:
        previous_close = price / (1 + change_pct / 100)
    if change_pct is None and price is not None and previous_close:
        change_pct = (price - previous_close) / previous_close * 100
    change = price - previous_close if price is not None and previous_close is not None else None

    first_close = points[0]["c"] if points else None
    period_change_pct = (
        (price - first_close) / first_close * 100 if price is not None and first_close else None
    )
    interval = PERIODS[period][1]
    if period == "1J":
        day_open = _first(opens)
    elif interval == "1d":
        # The open of the last bar only: when today's bar has no open yet, an earlier day's
        # open would be shown as today's.
        day_open = opens[-1] if opens else None
    else:
        day_open = None  # weekly or monthly bars have no meaningful day open

    return {
        "symbol": meta.get("symbol") or symbol,
        "name": meta.get("longName") or meta.get("shortName") or symbol,
        "currency": meta.get("currency"),
        "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
        "quote_type": meta.get("instrumentType"),
        "price": _round(price, 4),
        "previous_close": _round(previous_close, 4),
        "change": _round(change, 4),
        "change_pct": _round(change_pct),
        "period_change_pct": _round(period_change_pct),
        "open": _round(day_open, 4),
        "day_high": _round(meta.get("regularMarketDayHigh"), 4),
        "day_low": _round(meta.get("regularMarketDayLow"), 4),
        "year_high": _round(meta.get("fiftyTwoWeekHigh"), 4),
        "year_low": _round(meta.get("fiftyTwoWeekLow"), 4),
        "points": points,
        # Epoch seconds of the last trade (regularMarketTime): the true day of price. The last
        # point of a daily curve may be a day off for a fund priced once a day.
        "market_time": meta.get("regularMarketTime") if isinstance(meta.get("regularMarketTime"), (int, float)) else None,
        # Wall-clock time of the Yahoo call, so that a cached answer shows its real age.
        "fetched_at": int(time.time()),
    }


def chart(symbol: str, period: str) -> dict:
    """Quote and price curve of one symbol over a period of PERIODS.

    Returns {symbol, name, currency, exchange, quote_type, price, previous_close, change,
    change_pct, period_change_pct, open, day_high, day_low, year_high, year_low, points,
    market_time, fetched_at}, market_time being the epoch seconds of the last trade (None when
    Yahoo does not give it), points being [{"t": epoch seconds, "c": close}] without Yahoo's null gaps and
    fetched_at the epoch seconds of the Yahoo call (older than now when the answer is cached).
    Raises ValidationError (unknown period), UnknownSymbol or MarketDataUnavailable; an outage
    is raised again from memory for FAILURE_TTL seconds without calling Yahoo.
    """
    if period not in PERIODS:
        raise ValidationError(f"Unknown period: {period}", f"Période inconnue : {period}.")
    key = (symbol, period)
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]
        failed = _failures.get(key)
        if failed is not None and failed[0] > now:
            raise failed[1]
    yahoo_range, interval = PERIODS[period]
    try:
        body = _get_json(CHART_URL + quote(symbol, safe=""), {"range": yahoo_range, "interval": interval})
    except MarketDataUnavailable as error:
        with _cache_lock:
            _failures[key] = (time.monotonic() + FAILURE_TTL, error)
        raise
    try:
        value = _parse_chart(symbol, period, body)
    except _FORMAT_ERRORS as error:
        raise MarketDataFormatError() from error
    ttl = INTRADAY_TTL if period == "1J" else DEFAULT_TTL
    with _cache_lock:
        _cache[key] = (now + ttl, value)
        _failures.pop(key, None)
    return value


# Yahoo gives some prices in a minor unit (pence, cents): code -> (major currency, divisor).
MINOR_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}
CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")


def eur_rate(currency: str) -> dict:
    """Value in euros of one unit of a currency, read from the Yahoo pair "<CUR>EUR=X".

    Returns {"currency", "rate", "market_time"}; EUR gives 1.0 without any call. A minor unit
    (GBp, pence) is divided by 100. Lets a security quoted in dollars be valued in euros: the
    rate is the last one Yahoo knows (delayed, approximate), never a bank's rate. Raises
    ValidationError for a code that is not a currency, UnknownSymbol or MarketDataUnavailable.
    """
    major, divisor = MINOR_UNITS.get(currency, (currency, 1))
    if major == "EUR":
        return {"currency": currency, "rate": 1.0 / divisor, "market_time": None}
    if not CURRENCY_PATTERN.match(major or ""):
        raise ValidationError(f"Unknown currency: {currency}", f"Devise inconnue : {currency}.")
    pair = chart(f"{major}EUR=X", "1M")
    if not pair.get("price"):
        raise UnknownSymbol(f"{major}EUR=X")
    return {"currency": currency, "rate": pair["price"] / divisor, "market_time": pair.get("market_time")}
