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


def test_create_list_update_delete_category(client: TestClient):
    create_response = client.post(
        "/categories",
        json={"name": "Loisirs", "kind": "depense", "parent_id": None, "report_group": "Loisirs"},
    )
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["name"] == "Loisirs"
    assert created["id"] is not None

    list_response = client.get("/categories")
    assert list_response.status_code == 200
    names = [c["name"] for c in list_response.json()]
    assert "Loisirs" in names

    update_response = client.put(
        f"/categories/{created['id']}",
        json={"name": "Loisirs et sorties", "kind": "depense", "parent_id": None, "report_group": "Loisirs"},
    )
    assert update_response.status_code == 200
    assert update_response.json()["name"] == "Loisirs et sorties"

    delete_response = client.delete(f"/categories/{created['id']}")
    assert delete_response.status_code == 204

    list_after_delete = client.get("/categories")
    names_after = [c["name"] for c in list_after_delete.json()]
    assert "Loisirs et sorties" not in names_after


def test_category_color_is_stored_normalized_and_validated(client: TestClient):
    created = client.post(
        "/categories", json={"name": "Maison", "kind": "depense", "color": "#AABBCC"}
    )
    assert created.status_code == 201
    assert created.json()["color"] == "#aabbcc"

    bad = client.put(
        f"/categories/{created.json()['id']}",
        json={"name": "Maison", "kind": "depense", "color": "rouge"},
    )
    assert bad.status_code == 422

    cleared = client.put(
        f"/categories/{created.json()['id']}",
        json={"name": "Maison", "kind": "depense", "color": ""},
    )
    assert cleared.status_code == 200
    assert cleared.json()["color"] is None


def test_update_and_delete_unknown_category_return_404(client: TestClient):
    update_response = client.put(
        "/categories/9999",
        json={"name": "X", "kind": "depense", "parent_id": None, "report_group": None},
    )
    assert update_response.status_code == 404

    delete_response = client.delete("/categories/9999")
    assert delete_response.status_code == 404


def test_delete_category_blocked_when_children_exist(client: TestClient):
    parent = client.post(
        "/categories", json={"name": "Habitation", "kind": "depense", "parent_id": None}
    ).json()
    client.post(
        "/categories",
        json={"name": "Eau", "kind": "depense", "parent_id": parent["id"]},
    )

    delete_response = client.delete(f"/categories/{parent['id']}")
    assert delete_response.status_code == 409

    list_response = client.get("/categories")
    names = [c["name"] for c in list_response.json()]
    assert "Habitation" in names


def test_delete_category_detaches_linked_transactions(client: TestClient):
    category = client.post(
        "/categories", json={"name": "Loisirs", "kind": "depense", "parent_id": None}
    ).json()
    account = client.post(
        "/accounts",
        json={
            "name": "Compte courant",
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
    ).json()
    transaction = client.post(
        "/transactions",
        json={
            "account_id": account["id"],
            "date": "2024-01-05",
            "amount": -10.0,
            "payee": "Cinema",
            "memo": None,
            "category_id": category["id"],
        },
    ).json()

    delete_response = client.delete(f"/categories/{category['id']}")
    assert delete_response.status_code == 204

    list_response = client.get(f"/accounts/{account['id']}/transactions")
    updated_transaction = next(t for t in list_response.json() if t["id"] == transaction["id"])
    assert updated_transaction["category_id"] is None


def test_archive_and_unarchive_category(client: TestClient):
    created = client.post(
        "/categories", json={"name": "Loisirs", "kind": "depense", "parent_id": None}
    ).json()

    archive_response = client.patch(f"/categories/{created['id']}/archive", json={"is_archived": True})
    assert archive_response.status_code == 200
    assert archive_response.json()["is_archived"] is True

    unarchive_response = client.patch(f"/categories/{created['id']}/archive", json={"is_archived": False})
    assert unarchive_response.status_code == 200
    assert unarchive_response.json()["is_archived"] is False


def test_archive_unknown_category_returns_404(client: TestClient):
    response = client.patch("/categories/9999/archive", json={"is_archived": True})
    assert response.status_code == 404


def test_seed_endpoint_populates_categories_and_is_idempotent(client: TestClient):
    first = client.post("/categories/seed")
    assert first.status_code == 200
    assert first.json() == {"created": 131, "skipped": 0, "matched": []}

    second = client.post("/categories/seed")
    assert second.status_code == 200
    assert second.json() == {"created": 0, "skipped": 103, "matched": []}

    list_response = client.get("/categories")
    assert len(list_response.json()) == 131
