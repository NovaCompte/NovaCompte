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


def test_get_summary_returns_expected_shape(client: TestClient):
    response = client.get("/summary")
    assert response.status_code == 200
    body = response.json()
    assert "total_net_worth" in body
    assert "by_person" in body
    assert "by_account" in body
    assert "balance_history" in body
    assert "top_categories" in body
    assert "uncategorized_count" in body
    assert "transfer_suggestions_count" in body
