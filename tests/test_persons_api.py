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


def test_create_list_update_delete_person(client: TestClient):
    create_response = client.post("/persons", json={"name": "Gaspard", "color": "#3366ff"})
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["name"] == "Gaspard"
    assert created["id"] is not None

    list_response = client.get("/persons")
    assert list_response.status_code == 200
    names = [p["name"] for p in list_response.json()]
    assert "Gaspard" in names

    update_response = client.put(
        f"/persons/{created['id']}",
        json={"name": "Gaspard B.", "color": "#3366ff", "sort_order": 1},
    )
    assert update_response.status_code == 200
    assert update_response.json()["name"] == "Gaspard B."

    delete_response = client.delete(f"/persons/{created['id']}")
    assert delete_response.status_code == 204

    list_after_delete = client.get("/persons")
    names_after = [p["name"] for p in list_after_delete.json()]
    assert "Gaspard B." not in names_after


def test_update_and_delete_unknown_person_return_404(client: TestClient):
    update_response = client.put("/persons/9999", json={"name": "X", "color": None, "sort_order": 0})
    assert update_response.status_code == 404

    delete_response = client.delete("/persons/9999")
    assert delete_response.status_code == 404
