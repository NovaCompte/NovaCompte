from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.schemas import ReportParams
from backend.services.pivot import pivot_params_from_simple
from tests.pivot_helpers import data_rows


@pytest.fixture
def client(tmp_path: Path):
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


def _make_account(client: TestClient, name: str = "Compte") -> int:
    response = client.post(
        "/accounts",
        json={
            "name": name,
            "person_id": None,
            "type": "courant",
            "institution": None,
            "currency": "EUR",
            "opening_balance": 0.0,
            "opening_date": "2024-01-01",
            "is_closed": False,
            "notes": None,
            "sort_order": 0,
        },
    )
    return response.json()["id"]


def _make_category(client: TestClient, name: str) -> int:
    response = client.post("/categories", json={"name": name, "kind": "depense"})
    return response.json()["id"]


def _make_transaction(client: TestClient, account_id: int, on: str, amount: float, category_id=None):
    payload = {"account_id": account_id, "date": on, "amount": amount, "payee": "Test"}
    if category_id is not None:
        payload["category_id"] = category_id
    response = client.post("/transactions", json=payload)
    assert response.status_code == 201, response.text


CUSTOM_2024 = {"period": "custom", "date_from": "2024-01-01", "date_to": "2024-12-31"}


def test_post_pivot_returns_rows_and_columns(client: TestClient):
    account_id = _make_account(client)
    food = _make_category(client, "Alimentation")
    _make_transaction(client, account_id, "2024-03-10", -20.0, food)
    _make_transaction(client, account_id, "2024-04-10", -30.0, food)

    response = client.post("/reports/pivot", json={**CUSTOM_2024, "columns": "month"})

    assert response.status_code == 200
    body = response.json()
    assert body["grand_total"] == -50.0
    assert [row["label"] for row in data_rows(body)] == ["Alimentation"]
    assert data_rows(body)[0]["values"]["2024-03"] == -20.0
    assert body["columns"][0]["key"] == "2024-01"


def test_post_pivot_custom_without_dates_422(client: TestClient):
    response = client.post("/reports/pivot", json={"period": "custom"})

    assert response.status_code == 422


def test_post_pivot_invalid_body_422(client: TestClient):
    response = client.post("/reports/pivot", json={"rows": "nope"})

    assert response.status_code == 422


def test_post_pivot_cell(client: TestClient):
    account_id = _make_account(client)
    food = _make_category(client, "Alimentation")
    _make_transaction(client, account_id, "2024-03-10", -20.0, food)
    _make_transaction(client, account_id, "2024-04-10", -30.0, food)

    response = client.post(
        "/reports/pivot/cell",
        json={"params": CUSTOM_2024, "row_key": f"cat:{food}", "column_key": "2024-03"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == -20.0
    assert [item["amount"] for item in body["items"]] == [-20.0]

    everything = client.post("/reports/pivot/cell", json={"params": CUSTOM_2024})
    assert everything.json()["total"] == -50.0


def test_saved_pivot_roundtrip(client: TestClient):
    config = {**CUSTOM_2024, "rows": "account", "columns": "none", "compare": "previous_year"}

    created = client.post("/reports/pivot/saved", json={"name": "Mon pivot", "config": config})
    assert created.status_code == 201
    saved = created.json()
    assert saved["name"] == "Mon pivot"
    assert saved["engine"] == "pivot"
    assert saved["config"]["rows"] == "account"
    assert saved["config"]["compare"] == "previous_year"

    listed = client.get("/reports/pivot/saved").json()
    assert [item["id"] for item in listed] == [saved["id"]]
    assert listed[0]["config"] == saved["config"]

    updated = client.put(
        f"/reports/pivot/saved/{saved['id']}",
        json={"name": "Renomme", "config": {**config, "rows": "person"}},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Renomme"
    assert updated.json()["config"]["rows"] == "person"

    assert client.delete(f"/reports/saved/{saved['id']}").status_code == 204
    assert client.get("/reports/pivot/saved").json() == []


def test_put_unknown_pivot_favorite_404(client: TestClient):
    response = client.put("/reports/pivot/saved/999", json={"name": "x", "config": CUSTOM_2024})

    assert response.status_code == 404


def test_simple_favorite_listed_as_pivot(client: TestClient):
    created = client.post(
        "/reports/saved",
        json={
            "name": "Par mois",
            "config": {"period": "year", "scope": "all", "group_by": "month"},
        },
    )
    assert created.status_code == 201

    listed = client.get("/reports/pivot/saved").json()

    assert len(listed) == 1
    assert listed[0]["name"] == "Par mois"
    assert listed[0]["engine"] == "simple"
    assert listed[0]["config"]["rows"] == "category_tree"
    assert listed[0]["config"]["columns"] == "month"


def test_put_simple_favorite_becomes_pivot(client: TestClient):
    created = client.post(
        "/reports/saved",
        json={"name": "Simple", "config": {"period": "year", "group_by": "category"}},
    ).json()

    response = client.put(
        f"/reports/pivot/saved/{created['id']}",
        json={"name": "Converti", "config": {**CUSTOM_2024, "rows": "account", "columns": "none"}},
    )

    assert response.status_code == 200
    assert response.json()["engine"] == "pivot"
    listed = client.get("/reports/pivot/saved").json()
    assert [(item["name"], item["engine"]) for item in listed] == [("Converti", "pivot")]
    assert client.get("/reports/saved").json() == []


def test_legacy_saved_list_excludes_pivot(client: TestClient):
    client.post(
        "/reports/saved",
        json={"name": "Simple", "config": {"period": "year", "group_by": "category"}},
    )
    client.post("/reports/pivot/saved", json={"name": "Pivot", "config": CUSTOM_2024})

    legacy = client.get("/reports/saved").json()
    everything = client.get("/reports/pivot/saved").json()

    assert [item["name"] for item in legacy] == ["Simple"]
    assert [(item["name"], item["engine"]) for item in everything] == [
        ("Simple", "simple"),
        ("Pivot", "pivot"),
    ]


@pytest.mark.parametrize("group_by", ["category", "subcategory", "report_group", "account", "person"])
def test_pivot_params_from_simple_row_groupings(group_by: str):
    params = pivot_params_from_simple(
        ReportParams(period="year", group_by=group_by, exclude_transfers=False)
    )

    assert params.rows == group_by
    assert params.columns == "none"
    assert params.period == "year"
    assert params.exclude_transfers is False


def test_pivot_params_from_simple_scope_and_dates():
    account = pivot_params_from_simple(
        ReportParams(
            period="custom",
            date_from="2024-01-01",
            date_to="2024-02-01",
            scope="account",
            scope_id=3,
            group_by="month",
        )
    )
    person = pivot_params_from_simple(
        ReportParams(period="year", scope="person", scope_id=4, group_by="category")
    )

    assert account.account_ids == [3] and account.person_ids is None
    assert account.rows == "category_tree" and account.columns == "month"
    assert str(account.date_from) == "2024-01-01" and str(account.date_to) == "2024-02-01"
    assert person.person_ids == [4] and person.account_ids is None
