"""REST routes of the dashboard and the saved-report guard."""

import pytest
from fastapi.testclient import TestClient

import backend.database as db_module
from backend.main import app

PIVOT = {"period": "year", "rows": "category_tree", "columns": "month"}


@pytest.fixture
def client():
    # The lifespan runs init_db on the isolated engine of conftest, which seeds the blocks.
    with TestClient(app) as test_client:
        yield test_client


def _report(client: TestClient, name: str = "Depenses", config: dict = PIVOT) -> int:
    response = client.post("/reports/pivot/saved", json={"name": name, "config": config})
    assert response.status_code == 201
    return response.json()["id"]


def test_blocks_are_seeded_and_listed(client):
    blocks = client.get("/dashboard/blocks").json()
    assert [block["builtin_key"] for block in blocks] == [
        "net_worth", "alerts", "balance_history", "top_categories", "by_account", "by_person",
    ]


def test_add_update_reorder_remove(client):
    report_id = _report(client)
    created = client.post(
        "/dashboard/blocks", json={"saved_report_id": report_id, "display": "area", "width": "full"}
    )
    assert created.status_code == 201
    block = created.json()
    assert block["report"]["config"]["columns"] == "month"

    patched = client.patch(f"/dashboard/blocks/{block['id']}", json={"display": "donut", "position": 0})
    assert patched.status_code == 200
    assert patched.json()["display"] == "donut"

    ids = [item["id"] for item in client.get("/dashboard/blocks").json()]
    assert ids[0] == block["id"]
    reordered = client.put("/dashboard/blocks/order", json={"block_ids": ids[1:] + ids[:1]})
    assert reordered.status_code == 200
    assert reordered.json()[-1]["id"] == block["id"]

    assert client.delete(f"/dashboard/blocks/{block['id']}?delete_report=true").status_code == 204
    assert client.get("/reports/pivot/saved").json() == []
    assert client.delete(f"/dashboard/blocks/{block['id']}").status_code == 404


def test_add_block_with_new_report(client):
    response = client.post(
        "/dashboard/blocks",
        json={"report": {"name": "Revenus", "config": {**PIVOT, "direction": "income"}}, "display": "bars"},
    )
    assert response.status_code == 201
    saved = client.get("/reports/pivot/saved").json()
    assert [(item["name"], item["on_dashboard"]) for item in saved] == [("Revenus", True)]


def test_errors(client):
    report_id = _report(client, config={**PIVOT, "columns": "none"})
    assert client.post("/dashboard/blocks", json={"saved_report_id": report_id, "display": "line"}).status_code == 422
    assert client.post("/dashboard/blocks", json={"builtin_key": "alerts"}).status_code == 409
    assert client.post("/dashboard/blocks", json={"saved_report_id": 999}).status_code == 404
    assert client.put("/dashboard/blocks/order", json={"block_ids": [1]}).status_code == 422
    assert client.patch("/dashboard/blocks/999", json={"width": "full"}).status_code == 404


def test_deleting_a_report_on_the_dashboard_needs_force(client):
    report_id = _report(client)
    client.post("/dashboard/blocks", json={"saved_report_id": report_id})
    assert client.get("/reports/pivot/saved").json()[0]["on_dashboard"] is True
    assert client.delete(f"/reports/saved/{report_id}").status_code == 409
    assert client.delete(f"/reports/saved/{report_id}?force=true").status_code == 204
    assert len(client.get("/dashboard/blocks").json()) == 6
    assert db_module.DB_PATH.exists()


def test_sankey_route(client):
    response = client.post("/reports/sankey", json={"params": PIVOT, "direction": "flow", "depth": 2})
    assert response.status_code == 200
    body = response.json()
    assert body["links"] == []
    assert body["savings_mode"] == "remainder"
    refused = client.post(
        "/reports/sankey", json={"params": {**PIVOT, "direction": "income"}, "direction": "flow"}
    )
    assert refused.status_code == 422
    assert client.post("/reports/sankey", json={"params": PIVOT, "depth": 3}).status_code == 422
