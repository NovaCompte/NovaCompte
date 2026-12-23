"""REST routes of the portfolio: exact decimals in text, statuses of refused requests."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app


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


@pytest.fixture
def account(client) -> int:
    body = {"name": "PEA", "type": "titres", "opening_date": "2026-01-01", "opening_balance": 1000, "has_portfolio": True}
    response = client.post("/accounts", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def instrument(client) -> int:
    response = client.post("/portfolio/instruments", json={"name": "Fond B", "kind": "fonds", "isin": "FR0000120073"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def buy(instrument, **changes):
    body = {"instrument_id": instrument, "date": "2026-09-03", "kind": "buy", "quantity": "12.3456", "unit_price": "50"}
    return {**body, **changes}


def test_instruments_round_trip(client, instrument):
    assert [row["isin"] for row in client.get("/portfolio/instruments").json()] == ["FR0000120073"]
    changed = client.put(f"/portfolio/instruments/{instrument}", json={"name": "Autre nom", "symbol": "B.PA"})
    assert changed.json() == {"id": instrument, "name": "Autre nom", "isin": None, "kind": "fonds", "symbol": "B.PA", "quoted_in_percent": False}
    assert client.delete(f"/portfolio/instruments/{instrument}").status_code == 204
    assert client.get("/portfolio/instruments").json() == []


def test_duplicate_and_bad_isin(client, instrument):
    assert client.post("/portfolio/instruments", json={"name": "X", "isin": "FR0000120073"}).status_code == 409
    assert client.post("/portfolio/instruments", json={"name": "X", "isin": "FR"}).status_code == 422


def test_operations_round_trip_keeps_exact_units(client, account, instrument):
    url = f"/portfolio/accounts/{account}/operations"
    created = client.post(url, json=buy(instrument))
    assert created.status_code == 201, created.text
    assert client.get(url).json()[0]["quantity"] == "12.3456"
    portfolio = client.get(f"/portfolio/accounts/{account}").json()
    assert portfolio["lines"][0]["quantity"] == "12.3456"
    assert portfolio["lines"][0]["value"] == "617.28"
    assert (portfolio["cash"], portfolio["total"]) == ("382.72", "1000.00")
    assert portfolio["lines"][0]["instrument"]["name"] == "Fond B"

    operation = f"/portfolio/operations/{created.json()['id']}"
    assert client.put(operation, json=buy(instrument, quantity="2")).json()["quantity"] == "2"
    assert client.delete(operation).status_code == 204
    assert client.get(url).json() == []


def test_portfolio_at_a_date(client, account, instrument):
    client.post(f"/portfolio/accounts/{account}/operations", json=buy(instrument))
    assert client.get(f"/portfolio/accounts/{account}?as_of=2026-09-02").json()["lines"] == []


def test_statement_prices_and_account_list(client, account, instrument):
    lines = [{"instrument_id": instrument, "quantity": "10", "price": "2", "cost": "15"}]
    saved = client.put(f"/portfolio/accounts/{account}/statement", json={"date": "2026-09-30", "lines": lines})
    assert saved.status_code == 200, saved.text
    assert saved.json()["lines"][0]["gain"] == "5.00"
    prices = {"date": "2026-10-15", "prices": {str(instrument): "3"}}
    assert client.put("/portfolio/prices", json=prices).status_code == 204
    (row,) = client.get("/portfolio/accounts").json()
    assert row == {
        "account_id": account, "account_name": "PEA", "is_closed": False, "cash": "1000.00",
        "total": "1030.00", "instrument_count": 1, "last_date": "2026-10-15",
        "plus_value": "15.00", "rt_total": "1.0000", "rt_annual": None,
    }


def test_account_list_leaves_plain_accounts_out(client):
    client.post("/accounts", json={"name": "C", "type": "courant", "opening_date": "2026-01-01"})
    assert client.get("/portfolio/accounts").json() == []


def test_closed_account_still_listed(client, account):
    body = {"name": "PEA", "type": "titres", "opening_date": "2026-01-01", "opening_balance": 1000, "is_closed": True}
    assert client.put(f"/accounts/{account}", json=body).status_code == 200
    (row,) = client.get("/portfolio/accounts").json()
    assert row["is_closed"] is True and row["last_date"] is None


def test_unknown_ids_are_404(client, account, instrument):
    assert client.get("/portfolio/accounts/999").status_code == 404
    assert client.get("/portfolio/accounts/999/operations").status_code == 404
    assert client.post("/portfolio/accounts/999/operations", json=buy(instrument)).status_code == 404
    assert client.post(f"/portfolio/accounts/{account}/operations", json=buy(999)).status_code == 404
    assert client.put("/portfolio/operations/999", json=buy(instrument)).status_code == 404
    assert client.delete("/portfolio/operations/999").status_code == 404
    assert client.put("/portfolio/instruments/999", json={"name": "X"}).status_code == 404
    assert client.delete("/portfolio/instruments/999").status_code == 404
    assert client.put("/portfolio/accounts/999/statement", json={"date": "2026-09-30", "lines": []}).status_code == 404
    assert client.put("/portfolio/prices", json={"date": "2026-09-30", "prices": {"999": "1"}}).status_code == 404


@pytest.mark.parametrize("bad", ["abc", "NaN", "-1", "Infinity", "1e30"])
def test_bad_numbers_are_422(client, account, instrument, bad):
    url = f"/portfolio/accounts/{account}/operations"
    assert client.post(url, json=buy(instrument, quantity=bad)).status_code == 422
    assert client.post(url, json=buy(instrument, unit_price=bad)).status_code == 422
    prices = {"date": "2026-09-30", "prices": {str(instrument): bad}}
    assert client.put("/portfolio/prices", json=prices).status_code == 422
    lines = [{"instrument_id": instrument, "quantity": bad}]
    body = {"date": "2026-09-30", "lines": lines}
    assert client.put(f"/portfolio/accounts/{account}/statement", json=body).status_code == 422


def test_raw_json_nan_is_422(client, account, instrument):
    raw = '{"instrument_id": %d, "date": "2026-09-03", "kind": "buy", "quantity": NaN, "unit_price": 1}' % instrument
    response = client.post(
        f"/portfolio/accounts/{account}/operations", content=raw, headers={"content-type": "application/json"}
    )
    assert response.status_code == 422

def test_prices_list_and_delete(client, instrument):
    client.put("/portfolio/prices", json={"date": "2026-09-30", "prices": {str(instrument): "3.10"}})
    url = f"/portfolio/instruments/{instrument}/prices"
    assert client.get(url).json() == [{"date": "2026-09-30", "price": "3.10", "source": "manual"}]
    assert client.delete(f"{url}/2026-09-30").status_code == 204
    assert client.delete(f"{url}/2026-09-30").status_code == 404
    assert client.get(url).json() == []
    assert client.get("/portfolio/instruments/999/prices").status_code == 404
    future = {"date": "2062-09-30", "prices": {str(instrument): "3"}}
    assert client.put("/portfolio/prices", json=future).status_code == 422


def test_quoted_in_percent_is_kept_when_not_given(client):
    """A bond quoted in % of its nominal: online prices are divided by 100 (lot 4)."""
    created = client.post("/portfolio/instruments", json={"name": "Obligation", "kind": "obligation", "quoted_in_percent": True}).json()
    assert created["quoted_in_percent"] is True
    kept = client.put(f"/portfolio/instruments/{created['id']}", json={"name": "Obligation 2030"}).json()
    assert kept["quoted_in_percent"] is True
    cleared = client.put(f"/portfolio/instruments/{created['id']}", json={"name": "Obligation 2030", "quoted_in_percent": False}).json()
    assert cleared["quoted_in_percent"] is False
    assert client.post("/portfolio/instruments", json={"name": "Action"}).json()["quoted_in_percent"] is False


def test_dated_prices_are_saved_with_their_own_date_and_source(client, instrument):
    other = client.post("/portfolio/instruments", json={"name": "Action A"}).json()["id"]
    body = {"source": "yahoo", "prices": [
        {"instrument_id": instrument, "date": "2026-09-03", "price": "50.1234"},
        {"instrument_id": other, "date": "2026-09-04", "price": "12"},
    ]}
    assert client.put("/portfolio/prices/dated", json=body).status_code == 204
    saved = client.get(f"/portfolio/instruments/{instrument}/prices").json()
    assert saved == [{"date": "2026-09-03", "price": "50.1234", "source": "yahoo"}]
    assert client.get(f"/portfolio/instruments/{other}/prices").json()[0]["date"] == "2026-09-04"


def test_one_bad_dated_price_saves_none(client, instrument):
    other = client.post("/portfolio/instruments", json={"name": "Action A"}).json()["id"]
    body = {"source": "yahoo", "prices": [
        {"instrument_id": instrument, "date": "2026-09-03", "price": "50"},
        {"instrument_id": other, "date": "2999-01-01", "price": "12"},
    ]}
    assert client.put("/portfolio/prices/dated", json=body).status_code == 422
    assert client.get(f"/portfolio/instruments/{instrument}/prices").json() == []
    body["source"] = "money"
    body["prices"].pop()
    assert client.put("/portfolio/prices/dated", json=body).status_code == 422
