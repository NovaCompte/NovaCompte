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


def test_get_unknown_setting_returns_null_value(client: TestClient):
    response = client.get("/settings/theme")
    assert response.status_code == 200
    assert response.json() == {"key": "theme", "value": None}


def test_put_then_get_setting_roundtrips(client: TestClient):
    put_response = client.put("/settings/theme", json={"value": "dark"})
    assert put_response.status_code == 200
    assert put_response.json() == {"key": "theme", "value": "dark"}

    get_response = client.get("/settings/theme")
    assert get_response.status_code == 200
    assert get_response.json() == {"key": "theme", "value": "dark"}


def test_put_setting_twice_overwrites_value(client: TestClient):
    client.put("/settings/theme", json={"value": "dark"})
    client.put("/settings/theme", json={"value": "light"})

    response = client.get("/settings/theme")
    assert response.json()["value"] == "light"
