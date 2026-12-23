"""GET /portfolio/gains: the journal of value changes behind the securities gains rows."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app

JAN_FEB = {"date_from": "2026-01-01", "date_to": "2026-02-28"}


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


def created(response):
    assert response.status_code in (200, 201, 204), response.text
    return response.json() if response.status_code != 204 else None


@pytest.fixture
def ids(client):
    """A: X bought 10 @100 on 10/01, priced 121 (+21 %) on 31/01, 145.20 (+20 %) on 28/02. B: Y 1 @50, 55 on 15/02."""
    accounts = {name: created(client.post("/accounts", json={
        "name": name, "type": "titres", "opening_date": "2026-01-01", "has_portfolio": True}))["id"] for name in ("A", "B")}
    x = created(client.post("/portfolio/instruments", json={"name": "Action X", "symbol": "X.PA"}))["id"]
    y = created(client.post("/portfolio/instruments", json={"name": "Action Y"}))["id"]
    for account, body in ((accounts["A"], {"instrument_id": x, "date": "2026-01-10", "kind": "buy", "quantity": "10", "unit_price": "100"}),
                          (accounts["B"], {"instrument_id": y, "date": "2026-01-12", "kind": "buy", "quantity": "1", "unit_price": "50"})):
        created(client.post(f"/portfolio/accounts/{account}/operations", json=body))
    created(client.put("/portfolio/prices/dated", json={"prices": [
        {"instrument_id": x, "date": "2026-01-31", "price": "121"},
        {"instrument_id": x, "date": "2026-02-28", "price": "145.2"},
        {"instrument_id": y, "date": "2026-02-15", "price": "55"}]}))
    return {"accounts": accounts, "x": x, "y": y}


def journal(client, **query):
    response = client.get("/portfolio/gains", params=query)
    assert response.status_code == 200, response.text
    return response.json()


def test_sorted_by_date_descending(client, ids):
    rows = journal(client, **JAN_FEB)
    assert [(row["date"], row["instrument"]["name"], row["effect"]) for row in rows] == [
        ("2026-02-28", "Action X", "242.00"), ("2026-02-15", "Action Y", "5.00"), ("2026-01-31", "Action X", "210.00")]
    first = rows[-1]
    assert (first["account_id"], first["account_name"], first["cause"], first["operation_id"]) == (ids["accounts"]["A"], "A", "price", None)
    assert (first["previous_price"], first["previous_price_date"], first["price"], first["price_date"], first["price_source"]) == (
        "100", "2026-01-10", "121", "2026-01-31", "manual")
    assert first["quantity"] == "10" and first["instrument"]["symbol"] == "X.PA"
    # A price alone: no trade that day, the whole effect comes from the units held.
    assert (first["entered_price"], first["held_effect"], first["trade_effect"], first["fees_effect"]) == (
        False, "210.00", "0.00", "0")


def test_buy_with_a_price_entered_the_same_day(client, ids):
    """I-191: the line of the buy tells that a price was entered that day, and splits its effect."""
    account = ids["accounts"]["A"]
    created(client.post(f"/portfolio/accounts/{account}/operations", json={
        "instrument_id": ids["x"], "date": "2026-03-10", "kind": "buy", "quantity": "6", "unit_price": "150", "fees": "2"}))
    created(client.put("/portfolio/prices/dated", json={"prices": [{"instrument_id": ids["x"], "date": "2026-03-10", "price": "151"}]}))
    [row] = journal(client, date_from="2026-03-01", date_to="2026-03-31")
    assert (row["cause"], row["entered_price"], row["price_source"]) == ("buy", True, "manual")
    # 10 held from 145.2 to 151, 6 bought at 150 worth 151, 2 of fees.
    assert (row["held_effect"], row["trade_effect"], row["fees_effect"], row["effect"]) == ("58.00", "6.00", "-2", "62.00")


def test_account_filter_repeats(client, ids):
    a, b = ids["accounts"]["A"], ids["accounts"]["B"]
    assert {row["account_id"] for row in journal(client, account_id=a, **JAN_FEB)} == {a}
    assert {row["account_id"] for row in journal(client, account_id=[a, b], **JAN_FEB)} == {a, b}


def test_unusual_above_twenty_percent(client, ids):
    by_date = {row["date"]: row for row in journal(client, **JAN_FEB)}
    assert (by_date["2026-01-31"]["change_pct"], by_date["2026-01-31"]["unusual"]) == ("0.21", True)
    assert (by_date["2026-02-28"]["change_pct"], by_date["2026-02-28"]["unusual"]) == ("0.2", False)


def test_dates_default_to_the_whole_history(client, ids):
    assert len(journal(client)) == 3


def test_totals_equal_the_pivot(client, ids):
    rows = journal(client, **JAN_FEB)
    gains = sum(float(row["effect"]) for row in rows if float(row["effect"]) > 0)
    losses = -sum(float(row["effect"]) for row in rows if float(row["effect"]) < 0)
    pivot = client.post("/reports/pivot", json={"period": "custom", **JAN_FEB, "rows": "category", "columns": "none",
                                                "include_securities_gains": True}).json()
    totals = {row["key"]: row["total"] for section in pivot["sections"] for row in section["rows"]}
    assert totals.get("gains:plus", 0) == pytest.approx(gains) and totals.get("gains:minus", 0) == pytest.approx(losses)


def test_empty_period_gives_an_empty_list(client, ids):
    assert journal(client, date_from="2025-01-01", date_to="2025-12-31") == []
