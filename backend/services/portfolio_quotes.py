"""Online prices proposed for the securities held (lot 4), checked before the user saves any.

Prices are read through market_data, the only module that reaches the internet: only the
symbol of each security leaves the machine, never an account, a quantity or an amount. Nothing
is saved here: the screen shows the list and the user saves the lines they keep.

Each line gets a status:
- "ok": a price in euros, recent, close to the last one known;
  a price in another currency (an American share in dollars) is converted at the last rate
  Yahoo knows (pair "<CUR>EUR=X"), approximate, and the line tells the original price and rate;
- "check": to look at before saving (old price, older than the last price recorded, large
  change), unticked on the screen;
- "same": the very price of that day is already recorded;
- "error": nothing usable (unknown symbol, currency without a rate, zero price, no date);
- "noplace": a security held without a symbol, listed so that the screen needs no second call.

The prices are asked in parallel (MAX_PARALLEL like the Bourse tab): one at a time, a Yahoo that
does not answer cost 8 seconds per security before the screen could say so.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlmodel import Session, select

from backend.models import Instrument
from backend.services import market_data, portfolio_service
from backend.services.errors import ValidationError

STALE_DAYS = 7
"""A price older than this many days is shown as to be checked (a fund may be quoted weekly)."""
LARGE_CHANGE = Decimal("0.20")
"""A change larger than this since the last known price is shown as to be checked."""
HUNDRED = Decimal("100")
MAX_PARALLEL = 6


def _quote_date(chart: dict, today: date) -> date | None:
    """Day of the price (UTC), never after today: the time of the last trade, else the last point of the curve."""
    stamp = chart.get("market_time")
    if stamp is None:
        points = chart.get("points") or []
        if not points:
            return None
        stamp = points[-1]["t"]
    return min(datetime.fromtimestamp(stamp, timezone.utc).date(), today)


def _french(value: Decimal, places: str = "0.01") -> str:
    """A number written the French way (comma), for the remarks."""
    return str(value.quantize(Decimal(places))).replace(".", ",")


def _check(row: dict, instrument: Instrument, chart: dict, today: date, rates: dict) -> None:
    """Fill price, currency, date, change and status of one line from its chart (in place).

    rates maps each currency met to its euro rate (dict of market_data.eur_rate) or to the
    error that stopped it. A converted price is rounded to 4 places, like a typed price.
    """
    row["currency"] = chart.get("currency")
    if chart.get("price") is None:
        row["reason"] = "Pas de cours"
        return
    price = Decimal(str(chart["price"]))
    if instrument.quoted_in_percent:
        price = price / HUNDRED
    row["date"] = day = _quote_date(chart, today)
    conversion = None
    if row["currency"] != "EUR":
        rate = rates.get(row["currency"])
        if not isinstance(rate, dict):
            row["price"] = price
            row["reason"] = f"Cours en {row['currency'] or 'devise inconnue'}, taux de change vers l'euro introuvable"
            return
        factor = Decimal(str(rate["rate"]))
        conversion = f"Converti : {_french(price)} {row['currency']} x {_french(factor, '0.0001')}"
        row["original_price"], row["original_currency"], row["rate"] = price, row["currency"], factor
        price = (price * factor).quantize(Decimal("0.0001"))
        row["currency"] = "EUR"
    row["price"] = price
    if price <= 0 or day is None:
        row["reason"] = "Cours nul" if price <= 0 else "Date du cours inconnue"
        return
    last = row["last_price"]
    if last:
        row["change_pct"] = ((price / last - 1) * HUNDRED).quantize(Decimal("0.01"))
    if last == price and row["last_date"] == day:
        row["status"], row["reason"] = "same", "Déjà enregistré"
        return
    # A conversion is always told, first; alone it does not make the line "to check".
    reasons = [conversion] if conversion else []
    if row["last_date"] and day < row["last_date"]:
        # Saving it would not replace the later price, but would add a stale point in the past.
        reasons.append(f"Plus ancien que le dernier cours enregistré ({row['last_date']:%d/%m/%Y})")
    elif (today - day).days > STALE_DAYS:
        reasons.append(f"Cours du {day:%d/%m/%Y}")
    to_check = len(reasons) > (1 if conversion else 0)
    if last and abs(price / last - 1) > LARGE_CHANGE:
        reasons.append(f"Variation de {str(row['change_pct']).replace('.', ',')} % depuis le dernier cours")
        to_check = True
    row["status"] = "check" if to_check else "ok"
    row["reason"] = ", ".join(reasons) or None


def _read(symbol: str) -> dict | Exception:
    """The 1M chart of a symbol, or the error that stopped it (kept to be told per line)."""
    try:
        return market_data.chart(symbol, "1M")
    except (market_data.UnknownSymbol, market_data.MarketDataUnavailable) as error:
        return error


def _rate(currency: str | None) -> dict | Exception:
    """Euro rate of a currency, or the error that stopped it (the line then stays an error)."""
    try:
        return market_data.eur_rate(currency or "")
    except (market_data.UnknownSymbol, market_data.MarketDataUnavailable, ValidationError) as error:
        return error


def online_quotes(session: Session, today: date) -> list[dict]:
    """Proposed price of every security held in an open account that has a symbol.

    Fonds en euros (price always 1.00) are left out. Securities without a symbol come last with
    the status "noplace", so the screen lists them for the user to choose their place. Raises
    MarketDataUnavailable (503) when not a single price could be asked, so the screen tells
    "no connection" rather than a list of errors.
    """
    instruments = {row.id: row for row in session.exec(select(Instrument)).all()}
    rows, without_place = [], []
    for held in portfolio_service.held_quotes(session):
        instrument = instruments[held["instrument"]["id"]]
        row = {
            "instrument": held["instrument"], "symbol": instrument.symbol or "", "price": None, "currency": None,
            "date": None, "last_price": held["price"], "last_date": held["price_date"], "change_pct": None,
            "status": "error", "reason": None, "original_price": None, "original_currency": None, "rate": None,
        }
        if not instrument.symbol:
            row["status"] = "noplace"
            without_place.append(row)
            continue
        rows.append(row)
    if rows:
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(rows))) as pool:
            charts = list(pool.map(_read, [row["symbol"] for row in rows]))
    else:
        charts = []
    currencies = {chart.get("currency") for chart in charts if isinstance(chart, dict) and chart.get("currency") != "EUR"}
    rates = {currency: _rate(currency) for currency in currencies}
    unreachable = 0
    for row, chart in zip(rows, charts):
        if isinstance(chart, market_data.UnknownSymbol):
            row["reason"] = "Symbole inconnu de Yahoo"
        elif isinstance(chart, market_data.MarketDataUnavailable):
            unreachable += 1
            row["reason"] = "Service injoignable"
        else:
            _check(row, instruments[row["instrument"]["id"]], chart, today, rates)
    if rows and unreachable == len(rows):
        raise market_data.MarketDataUnavailable("every quote failed")
    return rows + without_place
