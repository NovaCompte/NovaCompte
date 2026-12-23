"""REST tests of the /market routes (Bourse tab), with Yahoo replaced by recorded answers."""

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.services import market_data
from tests.test_market_data import FakeYahoo


@pytest.fixture
def yahoo(monkeypatch):
    fake = FakeYahoo()
    market_data.clear_cache()
    monkeypatch.setattr(market_data, "_TRANSPORT", httpx.MockTransport(fake))
    yield fake
    market_data.clear_cache()


@pytest.fixture
def client(tmp_path: Path, yahoo):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)

    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _add(client, symbol, name="Air Liquide"):
    return client.post("/market/watchlist", json={"symbol": symbol, "name": name, "quote_type": "EQUITY", "exchange": "Paris"})


def test_add_list_reorder_delete_cycle(client):
    first = _add(client, "AI.PA")
    second = _add(client, "MC.PA", "LVMH")
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["currency"] == "EUR"
    rows = client.get("/market/watchlist").json()
    assert [row["symbol"] for row in rows] == ["AI.PA", "MC.PA"]
    assert rows[0]["quote"]["price"] == 187.58 and rows[0]["error"] is None
    ids = [row["id"] for row in rows]
    reordered = client.put("/market/watchlist/order", json={"item_ids": ids[::-1]})
    assert [row["symbol"] for row in reordered.json()] == ["MC.PA", "AI.PA"]
    assert client.delete(f"/market/watchlist/{ids[0]}").status_code == 204
    assert [row["symbol"] for row in client.get("/market/watchlist").json()] == ["MC.PA"]


def test_watchlist_period_changes_the_small_curves(client, yahoo):
    _add(client, "AI.PA")
    yahoo.requests.clear()
    rows = client.get("/market/watchlist", params={"period": "1A"}).json()
    assert yahoo.requests[0].url.params["range"] == "1y"
    assert len(rows[0]["quote"]["spark"]) > 2
    assert client.get("/market/watchlist", params={"period": "2J"}).status_code == 422


def test_add_duplicate_returns_409(client):
    _add(client, "AI.PA")
    assert _add(client, "AI.PA").status_code == 409


def test_add_unknown_returns_422(client):
    assert _add(client, "ZZZZNOTASYMBOL").status_code == 422


def test_search_returns_results(client):
    response = client.get("/market/search", params={"q": "air liquide"})
    assert response.status_code == 200
    assert response.json()[0]["symbol"] == "AI.PA"


def test_search_requires_query(client):
    assert client.get("/market/search", params={"q": ""}).status_code == 422


def test_chart_with_special_symbol(client, yahoo):
    response = client.get("/market/chart", params={"symbol": "^FCHI", "period": "1J"})
    assert response.status_code == 200
    assert b"%5EFCHI" in yahoo.requests[-1].url.raw_path
    assert response.json()["points"]


def test_chart_default_period_is_1a(client, yahoo):
    client.get("/market/chart", params={"symbol": "AI.PA"})
    assert yahoo.requests[-1].url.params["range"] == "1y"


def test_chart_bad_period_returns_422(client):
    assert client.get("/market/chart", params={"symbol": "AI.PA", "period": "2J"}).status_code == 422


def test_chart_offline_returns_503(client, yahoo):
    yahoo.error = httpx.ConnectError("no network")
    assert client.get("/market/chart", params={"symbol": "AI.PA", "period": "1J"}).status_code == 503


def test_watchlist_offline_still_200(client, yahoo):
    _add(client, "AI.PA")
    market_data.clear_cache()
    yahoo.error = httpx.ConnectError("no network")
    response = client.get("/market/watchlist")
    assert response.status_code == 200
    row = response.json()[0]
    assert row["quote"] is None and row["error"]


def test_chart_symbol_is_upper_cased(client, yahoo):
    client.get("/market/chart", params={"symbol": "ai.pa", "period": "1A"})
    assert yahoo.requests[-1].url.path.endswith("/AI.PA")


def test_watchlist_without_quotes_does_not_reach_yahoo(client, yahoo):
    client.post("/market/watchlist", json={"symbol": "AI.PA", "name": "Air Liquide"})
    before = len(yahoo.requests)
    rows = client.get("/market/watchlist", params={"quotes": "false"}).json()
    assert [row["symbol"] for row in rows] == ["AI.PA"] and "quote" not in rows[0]
    assert len(yahoo.requests) == before


def test_eur_rate_route(client, yahoo):
    response = client.get("/market/eur-rate", params={"currency": "USD"})
    assert response.status_code == 200 and response.json()["rate"] > 0
    assert b"USDEUR%3DX" in yahoo.requests[-1].url.raw_path


def test_eur_rate_route_refuses_a_bad_code(client):
    assert client.get("/market/eur-rate", params={"currency": "1$"}).status_code == 422
