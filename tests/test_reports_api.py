from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app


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


def _make_account(client: TestClient, name: str) -> int:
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


def test_run_report_returns_rows_and_total(client: TestClient):
    account_id = _make_account(client, "Compte")
    client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-06-01", "amount": -15.0, "payee": "Test"},
    )

    response = client.post(
        "/reports/run",
        json={"period": "custom", "date_from": "2024-01-01", "date_to": "2024-12-31", "group_by": "account"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == -15.0
    assert body["rows"] == [{"label": "Compte", "total": -15.0, "count": 1}]


def test_create_list_update_delete_saved_report(client: TestClient):
    config = {"period": "year", "scope": "all", "group_by": "category", "exclude_transfers": True}

    create_response = client.post(
        "/reports/saved", json={"name": "Depenses annuelles", "config": config, "is_favorite": True}
    )
    assert create_response.status_code == 201
    saved = create_response.json()
    assert saved["name"] == "Depenses annuelles"
    assert saved["config"]["group_by"] == "category"

    list_response = client.get("/reports/saved")
    assert len(list_response.json()) == 1

    update_response = client.put(
        f"/reports/saved/{saved['id']}",
        json={"name": "Depenses annuelles (renomme)", "config": config, "is_favorite": False},
    )
    assert update_response.status_code == 200
    assert update_response.json()["name"] == "Depenses annuelles (renomme)"
    assert update_response.json()["is_favorite"] is False

    delete_response = client.delete(f"/reports/saved/{saved['id']}")
    assert delete_response.status_code == 204
    assert client.get("/reports/saved").json() == []


def test_update_unknown_saved_report_returns_404(client: TestClient):
    config = {"period": "year", "scope": "all", "group_by": "category"}
    response = client.put("/reports/saved/9999", json={"name": "X", "config": config, "is_favorite": True})
    assert response.status_code == 404


def test_delete_unknown_saved_report_returns_404(client: TestClient):
    response = client.delete("/reports/saved/9999")
    assert response.status_code == 404
