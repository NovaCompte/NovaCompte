from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.models import Category


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    return engine


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _create(client: TestClient, name: str, kind: str = "depense", parent_id: int | None = None) -> dict:
    response = client.post(
        "/categories", json={"name": name, "kind": kind, "parent_id": parent_id}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _put(client: TestClient, category: dict, **changes):
    body = {
        "name": category["name"],
        "kind": category["kind"],
        "parent_id": category["parent_id"],
        "report_group": category["report_group"],
        "color": category["color"],
        "icon": category["icon"],
    }
    body.update(changes)
    return client.put(f"/categories/{category['id']}", json=body)


def _assert_conflict(response) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["detail"]


def test_subcategory_of_subcategory_rejected(client: TestClient):
    root = _create(client, "Alimentation")
    child = _create(client, "Restaurant", parent_id=root["id"])
    response = client.post(
        "/categories",
        json={"name": "Fast food", "kind": "depense", "parent_id": child["id"]},
    )
    _assert_conflict(response)


def test_subcategory_kind_must_match_parent(client: TestClient):
    root = _create(client, "Alimentation", kind="depense")
    response = client.post(
        "/categories",
        json={"name": "Primes", "kind": "revenu", "parent_id": root["id"]},
    )
    _assert_conflict(response)


def test_parent_cycle_rejected(client: TestClient):
    root = _create(client, "Alimentation")
    child = _create(client, "Restaurant", parent_id=root["id"])

    _assert_conflict(_put(client, root, parent_id=child["id"]))
    _assert_conflict(_put(client, root, parent_id=root["id"]))


def test_duplicate_name_under_same_parent_rejected(client: TestClient):
    root = _create(client, "Alimentation")
    _create(client, "Restaurant", parent_id=root["id"])

    response = client.post(
        "/categories",
        json={"name": "  restaurant ", "kind": "depense", "parent_id": root["id"]},
    )
    _assert_conflict(response)

    response = client.post(
        "/categories", json={"name": "ALIMENTATION", "kind": "depense", "parent_id": None}
    )
    _assert_conflict(response)


def test_same_name_under_different_parents_allowed(client: TestClient):
    first = _create(client, "Alimentation")
    second = _create(client, "Transport")
    _create(client, "Divers", parent_id=first["id"])
    response = client.post(
        "/categories",
        json={"name": "Divers", "kind": "depense", "parent_id": second["id"]},
    )
    assert response.status_code == 201


def test_rename_to_own_name_is_not_a_duplicate(client: TestClient):
    root = _create(client, "Alimentation")
    child = _create(client, "Restaurant", parent_id=root["id"])

    response = _put(client, child, report_group="Vie quotidienne")
    assert response.status_code == 200
    assert response.json()["name"] == "Restaurant"


def test_move_root_with_children_under_another_root_rejected(client: TestClient):
    first = _create(client, "Alimentation")
    second = _create(client, "Transport")
    _create(client, "Restaurant", parent_id=first["id"])

    _assert_conflict(_put(client, first, parent_id=second["id"]))


def test_change_kind_of_parent_with_children_rejected(client: TestClient):
    root = _create(client, "Alimentation", kind="depense")
    _create(client, "Restaurant", parent_id=root["id"])

    _assert_conflict(_put(client, root, kind="revenu"))


def test_nonexistent_parent_rejected(client: TestClient):
    response = client.post(
        "/categories",
        json={"name": "Orpheline", "kind": "depense", "parent_id": 9999},
    )
    _assert_conflict(response)


def test_preexisting_loop_in_data_does_not_hang(client: TestClient, engine):
    with Session(engine) as session:
        a = Category(name="A", kind="depense")
        session.add(a)
        session.commit()
        b = Category(name="B", kind="depense", parent_id=a.id)
        session.add(b)
        session.commit()
        a.parent_id = b.id
        session.add(a)
        session.commit()
        loop_id = a.id

    other = _create(client, "C")
    _assert_conflict(_put(client, other, parent_id=loop_id))
