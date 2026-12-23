"""Tests of backend.services.market_data: Yahoo access, period mapping and cache.

No test reaches the network: market_data._TRANSPORT is replaced by an httpx.MockTransport
that serves the responses recorded in tests/fixtures/market.
"""

import json
from pathlib import Path

import httpx
import pytest

from backend.services import market_data
from backend.services.errors import ValidationError

FIXTURES = Path(__file__).parent / "fixtures" / "market"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeYahoo:
    """Serve recorded Yahoo answers and remember every request it received."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.error: Exception | None = None
        self.status: int | None = None
        self.chart_body: dict | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.status is not None:
            return httpx.Response(self.status, json={})
        path = request.url.path
        if path.endswith("/finance/search"):
            return httpx.Response(200, json=_fixture("search_air_liquide.json"))
        if self.chart_body is not None:
            return httpx.Response(200, json=self.chart_body)
        if "ZZZZ" in path:
            return httpx.Response(404, json=_fixture("chart_unknown.json"))
        if request.url.params.get("range") == "1d":
            return httpx.Response(200, json=_fixture("chart_AI.PA_1d.json"))
        return httpx.Response(200, json=_fixture("chart_AI.PA_1y.json"))


@pytest.fixture
def yahoo(monkeypatch):
    fake = FakeYahoo()
    market_data.clear_cache()
    monkeypatch.setattr(market_data, "_TRANSPORT", httpx.MockTransport(fake))
    yield fake
    market_data.clear_cache()


def test_periods_match_spec():
    assert market_data.PERIODS == {
        "1J": ("1d", "5m"), "1S": ("5d", "30m"), "1M": ("1mo", "1d"), "6M": ("6mo", "1d"),
        "1A": ("1y", "1d"), "5A": ("5y", "1wk"), "Max": ("max", "1mo"),
    }


def test_search_maps_quotes(yahoo):
    results = market_data.search("air liquide")
    assert results[0] == {
        "symbol": "AI.PA", "name": "L'Air Liquide S.A.", "quote_type": "EQUITY", "exchange": "Paris",
    }


def test_search_respects_limit(yahoo):
    results = market_data.search("air liquide", limit=2)
    assert yahoo.requests[0].url.params["quotesCount"] == "2"
    assert len(results) <= 2


def test_chart_drops_null_closes(yahoo):
    result = market_data.chart("AI.PA", "1J")
    raw = _fixture("chart_AI.PA_1d.json")["chart"]["result"][0]["indicators"]["quote"][0]["close"]
    assert None in raw
    assert all(point["c"] is not None for point in result["points"])
    assert len(result["points"]) == len([c for c in raw if c is not None])


def test_chart_change_from_previous_close(yahoo):
    result = market_data.chart("AI.PA", "1J")
    assert result["price"] == 187.58
    assert result["previous_close"] == 189.14
    assert result["change"] == pytest.approx(187.58 - 189.14, abs=0.01)
    assert result["change_pct"] == round(result["change_pct"], 2)
    assert result["change_pct"] < 0


def test_chart_period_change_from_first_point(yahoo):
    result = market_data.chart("AI.PA", "1A")
    first = result["points"][0]["c"]
    assert result["period_change_pct"] == round((result["price"] - first) / first * 100, 2)


def test_chart_sends_range_and_interval(yahoo):
    market_data.chart("AI.PA", "5A")
    params = yahoo.requests[0].url.params
    assert params["range"] == "5y" and params["interval"] == "1wk"


def test_chart_encodes_special_symbol(yahoo):
    market_data.chart("^FCHI", "1J")
    assert b"%5EFCHI" in yahoo.requests[0].url.raw_path


def test_chart_unknown_symbol_raises(yahoo):
    with pytest.raises(market_data.UnknownSymbol):
        market_data.chart("ZZZZNOTASYMBOL", "1J")


def test_chart_unknown_period_raises(yahoo):
    with pytest.raises(ValidationError):
        market_data.chart("AI.PA", "2J")


def test_network_error_raises_unavailable(yahoo):
    yahoo.error = httpx.ConnectError("no network")
    with pytest.raises(market_data.MarketDataUnavailable):
        market_data.chart("AI.PA", "1J")


def test_timeout_raises_unavailable(yahoo):
    yahoo.error = httpx.ReadTimeout("too slow")
    with pytest.raises(market_data.MarketDataUnavailable):
        market_data.search("air liquide")


def test_http_error_raises_unavailable(yahoo):
    yahoo.status = 429
    with pytest.raises(market_data.MarketDataUnavailable):
        market_data.chart("AI.PA", "1J")


def test_empty_period_gives_no_points(yahoo):
    body = _fixture("chart_AI.PA_1d.json")
    result_block = body["chart"]["result"][0]
    del result_block["timestamp"]
    result_block["indicators"]["quote"] = [{}]
    yahoo.chart_body = body
    result = market_data.chart("AI.PA", "1J")
    assert result["points"] == []
    assert result["price"] == 187.58
    assert result["period_change_pct"] is None


def test_cache_avoids_second_call(yahoo):
    market_data.chart("AI.PA", "1J")
    market_data.chart("AI.PA", "1J")
    assert len(yahoo.requests) == 1


def test_cache_expires(yahoo, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(market_data.time, "monotonic", lambda: now[0])
    market_data.chart("AI.PA", "1J")
    market_data.chart("AI.PA", "1A")
    now[0] += 121
    market_data.chart("AI.PA", "1J")
    market_data.chart("AI.PA", "1A")
    assert len(yahoo.requests) == 3


def test_chart_carries_fetch_time_kept_by_cache(yahoo, monkeypatch):
    monkeypatch.setattr(market_data.time, "time", lambda: 1_000_000)
    first = market_data.chart("AI.PA", "1A")
    monkeypatch.setattr(market_data.time, "time", lambda: 2_000_000)
    second = market_data.chart("AI.PA", "1A")
    assert first["fetched_at"] == 1_000_000
    assert second["fetched_at"] == 1_000_000


def test_outage_is_remembered_without_new_call(yahoo):
    yahoo.error = httpx.ConnectTimeout("slow")
    with pytest.raises(market_data.MarketDataUnavailable):
        market_data.chart("AI.PA", "1A")
    with pytest.raises(market_data.MarketDataUnavailable):
        market_data.chart("AI.PA", "1A")
    assert len(yahoo.requests) == 1


def test_daily_open_is_last_bar_only(yahoo):
    body = _fixture("chart_AI.PA_1y.json")
    quote_block = body["chart"]["result"][0]["indicators"]["quote"][0]
    quote_block["open"][-1] = None
    yahoo.chart_body = body
    assert market_data.chart("AI.PA", "1A")["open"] is None


def _pair(price: float) -> dict:
    return {"chart": {"result": [{"meta": {"symbol": "X", "currency": "EUR", "regularMarketPrice": price},
                                   "timestamp": [1795818540], "indicators": {"quote": [{"close": [price]}]}}],
                      "error": None}}


def test_eur_rate_reads_the_currency_pair(yahoo):
    yahoo.chart_body = _pair(0.9142)
    rate = market_data.eur_rate("USD")
    assert rate["rate"] == 0.9142 and rate["currency"] == "USD"
    assert yahoo.requests[0].url.path.endswith("/USDEUR%3DX") or yahoo.requests[0].url.path.endswith("/USDEUR=X")


def test_eur_rate_of_pence_is_divided_by_100(yahoo):
    yahoo.chart_body = _pair(1.2)
    assert market_data.eur_rate("GBp")["rate"] == pytest.approx(0.012)
    assert "GBPEUR" in str(yahoo.requests[0].url)


def test_eur_rate_of_euro_needs_no_call(yahoo):
    assert market_data.eur_rate("EUR")["rate"] == 1.0 and yahoo.requests == []


def test_eur_rate_refuses_a_code_that_is_not_a_currency(yahoo):
    with pytest.raises(ValidationError):
        market_data.eur_rate("US/D")
    assert yahoo.requests == []


def test_a_quote_yahoo_leaves_empty_gives_no_price_rather_than_an_error(yahoo):
    """Delisted or freshly listed securities come back with null blocks all over."""
    yahoo.chart_body = {"chart": {"error": None, "result": [
        {"meta": {"currency": None, "regularMarketPrice": None, "previousClose": None},
         "timestamp": None, "indicators": {"quote": [None]}}]}}
    result = market_data.chart("VIDE.PA", "1M")
    assert result["price"] is None and result["change_pct"] is None and result["points"] == []
    assert result["name"] == "VIDE.PA"


@pytest.mark.parametrize("body", [
    {"chart": []},
    {"finance": {"result": None}},
    {"chart": {"result": ["x"]}},
    {"chart": {"result": [{"meta": {"regularMarketPrice": "120.5"}, "timestamp": [1], "indicators": {}}]}},
    {"chart": {"result": [{"meta": {}, "timestamp": {"a": 1}, "indicators": {"quote": [{"close": 3}]}}]}},
    {"chart": {"result": [{"meta": {}, "indicators": {"quote": {"close": []}}}]}},
])
def test_a_changed_yahoo_format_is_a_clear_french_error_not_a_crash(yahoo, body):
    yahoo.chart_body = body
    with pytest.raises(market_data.MarketDataUnavailable) as caught:
        market_data.chart("AI.PA", "1A")
    assert caught.value.message == caught.value.message_fr
    assert "Yahoo" in caught.value.message and "format" in caught.value.message
