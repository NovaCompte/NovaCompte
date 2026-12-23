"""Online prices proposed for the securities held (lot 4): checks before anything is saved.

No test reaches the network: market_data._TRANSPORT is an httpx.MockTransport serving chart
answers built here, one per symbol.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.services import market_data

TODAY = date.today()


def _stamp(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 16, 0, tzinfo=timezone.utc).timestamp())


def _chart(symbol: str, price: float, currency: str = "EUR", day: date = TODAY) -> dict:
    return {"chart": {"result": [{
        "meta": {"symbol": symbol, "currency": currency, "regularMarketPrice": price},
        "timestamp": [_stamp(day)],
        "indicators": {"quote": [{"close": [price], "open": [price]}]},
    }], "error": None}}


class FakeYahoo:
    """Chart answers by symbol; a missing symbol is unknown, "DOWN" raises a network error."""

    def __init__(self):
        self.charts: dict[str, dict] = {}
        self.requests: list[httpx.Request] = []
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("offline")
        symbol = request.url.path.rsplit("/", 1)[-1]
        if symbol in self.charts:
            return httpx.Response(200, json=self.charts[symbol])
        return httpx.Response(404, json={"chart": {"result": None, "error": {"code": "Not Found"}}})


@pytest.fixture
def yahoo(monkeypatch):
    fake = FakeYahoo()
    market_data.clear_cache()
    monkeypatch.setattr(market_data, "_TRANSPORT", httpx.MockTransport(fake))
    yield fake
    market_data.clear_cache()


@pytest.fixture
def client(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()


def _hold(client, name, symbol=None, price="10", kind="action", percent=False, isin=None):
    """Create a portfolio account holding 10 units of a new security bought at price, a month ago."""
    accounts = client.get("/accounts").json()
    if accounts:
        account = accounts[0]["id"]
    else:
        body = {"name": "PEA", "type": "titres", "opening_date": "2020-01-01", "opening_balance": 100000, "has_portfolio": True}
        account = client.post("/accounts", json=body).json()["id"]
    body = {"name": name, "kind": kind, "symbol": symbol, "quoted_in_percent": percent, "isin": isin}
    instrument = client.post("/portfolio/instruments", json=body).json()["id"]
    day = (TODAY - timedelta(days=30)).isoformat()
    operation = {"instrument_id": instrument, "date": day, "kind": "buy", "quantity": "10", "unit_price": price}
    assert client.post(f"/portfolio/accounts/{account}/operations", json=operation).status_code == 201
    return instrument


def _quotes(client):
    response = client.post("/portfolio/online-quotes")
    assert response.status_code == 200, response.text
    return {row["instrument"]["name"]: row for row in response.json()}


def test_recent_price_in_euros_close_to_the_last_one_is_ok(client, yahoo):
    _hold(client, "Action A", "AAA.PA")
    yahoo.charts["AAA.PA"] = _chart("AAA.PA", 10.5)
    row = _quotes(client)["Action A"]
    assert row["status"] == "ok" and Decimal(row["price"]) == Decimal("10.5")
    assert row["date"] == TODAY.isoformat() and row["currency"] == "EUR"
    assert Decimal(row["last_price"]) == Decimal("10") and Decimal(row["change_pct"]) == Decimal("5.00")


def test_security_without_symbol_or_fonds_euros_is_not_asked(client, yahoo):
    _hold(client, "Sans place", None)
    _hold(client, "Fonds euros", "EUR.PA", price="1", kind="fonds_euros")
    rows = _quotes(client)
    assert list(rows) == ["Sans place"] and rows["Sans place"]["status"] == "noplace"
    assert yahoo.requests == []


def test_price_in_dollars_is_converted_at_the_rate_of_the_day(client, yahoo):
    """An American share: the dollar price times the USDEUR=X rate, the conversion told."""
    _hold(client, "Tesla", "TSLA", price="350")
    yahoo.charts["TSLA"] = _chart("TSLA", 400.0, "USD")
    yahoo.charts["USDEUR=X"] = _chart("USDEUR=X", 0.9142)
    row = _quotes(client)["Tesla"]
    assert row["status"] == "ok" and row["currency"] == "EUR"
    assert Decimal(row["price"]) == Decimal("365.68")
    assert Decimal(row["original_price"]) == Decimal("400") and row["original_currency"] == "USD"
    assert Decimal(row["rate"]) == Decimal("0.9142")
    assert row["reason"] == "Converti : 400,00 USD x 0,9142"


def test_price_in_pence_is_divided_by_100_before_the_rate(client, yahoo):
    _hold(client, "ETF", "ETF.L", price="11")
    yahoo.charts["ETF.L"] = _chart("ETF.L", 1000.0, "GBp")
    yahoo.charts["GBPEUR=X"] = _chart("GBPEUR=X", 1.2)
    row = _quotes(client)["ETF"]
    assert row["status"] == "ok" and Decimal(row["price"]) == Decimal("12.0000")


def test_converted_price_far_from_the_last_one_is_to_be_checked(client, yahoo):
    _hold(client, "Tesla", "TSLA", price="100")
    yahoo.charts["TSLA"] = _chart("TSLA", 400.0, "USD")
    yahoo.charts["USDEUR=X"] = _chart("USDEUR=X", 0.9142)
    row = _quotes(client)["Tesla"]
    assert row["status"] == "check" and row["reason"].startswith("Converti : ") and "Variation" in row["reason"]


def test_price_in_a_currency_without_rate_is_refused(client, yahoo):
    _hold(client, "Action", "XYZ")
    yahoo.charts["XYZ"] = _chart("XYZ", 10.0, "USD")
    row = _quotes(client)["Action"]
    assert row["status"] == "error" and "USD" in row["reason"] and "taux" in row["reason"]


def test_old_price_is_to_be_checked(client, yahoo):
    _hold(client, "Fonds", "FND.PA")
    old = TODAY - timedelta(days=12)
    yahoo.charts["FND.PA"] = _chart("FND.PA", 10.1, day=old)
    row = _quotes(client)["Fonds"]
    assert row["status"] == "check" and old.strftime("%d/%m/%Y") in row["reason"]


def test_large_change_is_to_be_checked(client, yahoo):
    _hold(client, "Action B", "BBB.PA")
    yahoo.charts["BBB.PA"] = _chart("BBB.PA", 13.0)
    row = _quotes(client)["Action B"]
    assert row["status"] == "check" and "30,00 %" in row["reason"]


def test_zero_price_is_refused(client, yahoo):
    _hold(client, "Action C", "CCC.PA")
    yahoo.charts["CCC.PA"] = _chart("CCC.PA", 0.0)
    assert _quotes(client)["Action C"]["status"] == "error"


def test_price_quoted_in_percent_is_divided_by_100(client, yahoo):
    _hold(client, "Obligation", "OBL.PA", price="1.02", kind="obligation", percent=True)
    yahoo.charts["OBL.PA"] = _chart("OBL.PA", 103.85)
    row = _quotes(client)["Obligation"]
    assert Decimal(row["price"]) == Decimal("1.0385") and row["status"] == "ok"


def test_unknown_symbol_is_an_error_line(client, yahoo):
    _hold(client, "Action A", "AAA.PA")
    _hold(client, "Disparue", "GONE.PA")
    yahoo.charts["AAA.PA"] = _chart("AAA.PA", 10.0)
    rows = _quotes(client)
    assert rows["Action A"]["status"] == "ok"
    assert rows["Disparue"]["status"] == "error" and rows["Disparue"]["price"] is None


def test_no_connection_at_all_is_a_503(client, yahoo):
    _hold(client, "Action A", "AAA.PA")
    yahoo.down = True
    assert client.post("/portfolio/online-quotes").status_code == 503


def test_only_the_symbol_leaves_the_machine(client, yahoo):
    _hold(client, "Action secrète", "AAA.PA", isin="FR0000120073")
    yahoo.charts["AAA.PA"] = _chart("AAA.PA", 10.0)
    _quotes(client)
    sent = " ".join(str(request.url) for request in yahoo.requests)
    assert "AAA.PA" in sent and "PEA" not in sent and "secr" not in sent and "100000" not in sent


def test_price_already_recorded_is_told(client, yahoo):
    instrument = _hold(client, "Action A", "AAA.PA")
    client.put("/portfolio/prices", json={"date": TODAY.isoformat(), "prices": {str(instrument): "10.5"}})
    yahoo.charts["AAA.PA"] = _chart("AAA.PA", 10.5)
    assert _quotes(client)["Action A"]["status"] == "same"


def _chart_at(symbol: str, price: float, curve_day: date, market_day: date) -> dict:
    body = _chart(symbol, price, day=curve_day)
    body["chart"]["result"][0]["meta"]["regularMarketTime"] = _stamp(market_day)
    return body


def test_price_date_is_the_last_trade_not_the_last_point(client, yahoo):
    """C-159: a fund priced yesterday keeps yesterday's date even if the curve has a point today."""
    _hold(client, "Fonds", "FND.PA")
    yesterday = TODAY - timedelta(days=1)
    yahoo.charts["FND.PA"] = _chart_at("FND.PA", 10.1, TODAY, yesterday)
    assert _quotes(client)["Fonds"]["date"] == yesterday.isoformat()


def test_price_older_than_the_last_recorded_is_to_be_checked(client, yahoo):
    """C-159: an online price dated before the last recorded one is unticked."""
    instrument = _hold(client, "Action A", "AAA.PA")
    client.put("/portfolio/prices", json={"date": TODAY.isoformat(), "prices": {str(instrument): "10.2"}})
    yahoo.charts["AAA.PA"] = _chart("AAA.PA", 10.3, day=TODAY - timedelta(days=2))
    row = _quotes(client)["Action A"]
    assert row["status"] == "check" and "Plus ancien" in row["reason"]


def test_manual_price_typed_in_percent_is_divided_by_100(client):
    """C-162: 103,85 typed for a bond quoted in % is saved as 1,0385."""
    instrument = _hold(client, "Obligation", None, price="1.02", kind="obligation", percent=True)
    client.put("/portfolio/prices", json={"date": TODAY.isoformat(), "prices": {str(instrument): "103.85"}})
    prices = client.get(f"/portfolio/instruments/{instrument}/prices").json()
    assert Decimal(prices[0]["price"]) == Decimal("1.0385")
