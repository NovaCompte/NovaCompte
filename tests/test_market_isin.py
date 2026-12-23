"""ISIN of a Yahoo symbol, read from the Euronext instrument search (market_data.isin_of, GET /market/isin).

No test reaches the network: market_data._TRANSPORT is replaced by an httpx.MockTransport
that serves a recorded Euronext answer (tests/fixtures/market/euronext_asml.json).
"""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import market_data

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "market" / "euronext_asml.json").read_text(encoding="utf-8"))


class FakeEuronext:
    """Serve the recorded answer and remember the requests; error or status replace it."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.error: Exception | None = None
        self.status: int = 200
        self.body: object = FIXTURE

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return httpx.Response(self.status, json=self.body)


@pytest.fixture
def euronext(monkeypatch):
    fake = FakeEuronext()
    market_data.clear_cache()
    monkeypatch.setattr(market_data, "_TRANSPORT", httpx.MockTransport(fake))
    yield fake
    market_data.clear_cache()


def test_isin_of_a_euronext_symbol_matches_market_and_symbol(euronext):
    # The first hit (BGEM, 1ASML) and the leveraged product (XAMS, ASMY) must not be taken.
    assert market_data.isin_of("ASML.AS") == "NL0010273215"
    request = euronext.requests[0]
    assert request.url.host == "live.euronext.com"
    assert request.url.params["q"] == "ASML"


def test_isin_is_cached(euronext):
    market_data.isin_of("ASML.AS")
    market_data.isin_of("ASML.AS")
    assert len(euronext.requests) == 1


def test_no_isin_outside_euronext_or_without_a_match(euronext):
    assert market_data.isin_of("AAPL") is None
    assert market_data.isin_of("AIL.DE") is None
    assert euronext.requests == []
    # Paris is asked, but no Paris line carries the symbol ASML.
    assert market_data.isin_of("ASML.PA") is None


@pytest.mark.parametrize("problem", ["network", "status", "shape"])
def test_euronext_trouble_gives_none_never_an_error(euronext, problem):
    if problem == "network":
        euronext.error = httpx.ConnectError("down")
    elif problem == "status":
        euronext.status = 503
    else:
        euronext.body = {"unexpected": True}
    assert market_data.isin_of("ASML.AS") is None


def test_route_answers_the_isin_or_null(euronext):
    client = TestClient(app)
    assert client.get("/market/isin", params={"symbol": "ASML.AS"}).json() == {"isin": "NL0010273215"}
    assert client.get("/market/isin", params={"symbol": "AAPL"}).json() == {"isin": None}
