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


@pytest.fixture
def account_id(client: TestClient) -> int:
    response = client.post(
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
    )
    return response.json()["id"]


def test_create_update_delete_transaction(client: TestClient, account_id: int):
    create_response = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "date": "2024-01-05",
            "amount": -42.5,
            "payee": "Carrefour",
            "memo": "courses",
            "category_id": None,
        },
    )
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["payee"] == "Carrefour"
    assert created["account_id"] == account_id
    assert created["is_split"] is False
    assert created["is_transfer"] is False

    list_response = client.get(f"/accounts/{account_id}/transactions")
    assert [t["id"] for t in list_response.json()] == [created["id"]]

    update_response = client.put(
        f"/transactions/{created['id']}",
        json={
            "date": "2024-01-06",
            "amount": -40.0,
            "payee": "Carrefour Market",
            "memo": "courses semaine",
            "category_id": None,
        },
    )
    assert update_response.status_code == 200
    updated = update_response.json()
    assert updated["payee"] == "Carrefour Market"
    assert updated["amount"] == -40.0

    delete_response = client.delete(f"/transactions/{created['id']}")
    assert delete_response.status_code == 204

    list_after_delete = client.get(f"/accounts/{account_id}/transactions")
    assert list_after_delete.json() == []


def test_create_transaction_sets_raw_payee_to_payee(client: TestClient, account_id: int):
    from sqlmodel import Session, select

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import Transaction

    create_response = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "date": "2024-01-05",
            "amount": -10.0,
            "payee": "Boulangerie",
        },
    )
    transaction_id = create_response.json()["id"]

    override = app.dependency_overrides[get_db_session]
    session_gen = override()
    session = next(session_gen)
    stored = session.exec(select(Transaction).where(Transaction.id == transaction_id)).one()
    assert stored.raw_payee == "Boulangerie"


def test_update_and_delete_unknown_transaction_return_404(client: TestClient):
    payload = {
        "date": "2024-01-05",
        "amount": -10.0,
        "payee": "X",
        "memo": None,
        "category_id": None,
    }
    update_response = client.put("/transactions/9999", json=payload)
    assert update_response.status_code == 404

    delete_response = client.delete("/transactions/9999")
    assert delete_response.status_code == 404


@pytest.fixture
def category_id(client: TestClient) -> int:
    response = client.post("/categories", json={"name": "Alimentation", "kind": "depense"})
    return response.json()["id"]


@pytest.fixture
def transaction_id(client: TestClient, account_id: int) -> int:
    response = client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-01-05", "amount": -50.0, "payee": "Supermarche"},
    )
    return response.json()["id"]


def test_set_and_get_splits_matching_transaction_amount(
    client: TestClient, transaction_id: int, category_id: int
):
    second_category = client.post("/categories", json={"name": "Loisirs", "kind": "depense"}).json()["id"]

    set_response = client.put(
        f"/transactions/{transaction_id}/splits",
        json={
            "splits": [
                {"category_id": category_id, "amount": -35.0, "memo": "courses"},
                {"category_id": second_category, "amount": -15.0, "memo": None},
            ]
        },
    )
    assert set_response.status_code == 200
    splits = set_response.json()
    assert len(splits) == 2
    assert sum(s["amount"] for s in splits) == -50.0

    get_response = client.get(f"/transactions/{transaction_id}/splits")
    assert get_response.status_code == 200
    assert len(get_response.json()) == 2


def test_set_splits_rejects_sum_mismatch(client: TestClient, transaction_id: int, category_id: int):
    response = client.put(
        f"/transactions/{transaction_id}/splits",
        json={"splits": [{"category_id": category_id, "amount": -30.0, "memo": None}]},
    )
    assert response.status_code == 422
    assert "somme" in response.json()["detail"].lower()


def test_set_splits_marks_transaction_as_split(
    client: TestClient, transaction_id: int, category_id: int
):
    client.put(
        f"/transactions/{transaction_id}/splits",
        json={"splits": [{"category_id": category_id, "amount": -50.0, "memo": None}]},
    )

    from sqlmodel import Session, select

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import Transaction

    override = app.dependency_overrides[get_db_session]
    session_gen = override()
    session = next(session_gen)
    stored = session.exec(select(Transaction).where(Transaction.id == transaction_id)).one()
    assert stored.is_split is True


def test_set_splits_replaces_previous_splits(
    client: TestClient, transaction_id: int, category_id: int
):
    client.put(
        f"/transactions/{transaction_id}/splits",
        json={"splits": [{"category_id": category_id, "amount": -50.0, "memo": None}]},
    )
    replace_response = client.put(
        f"/transactions/{transaction_id}/splits",
        json={"splits": [{"category_id": category_id, "amount": -20.0, "memo": None},
                          {"category_id": category_id, "amount": -30.0, "memo": None}]},
    )
    assert len(replace_response.json()) == 2

    get_response = client.get(f"/transactions/{transaction_id}/splits")
    assert len(get_response.json()) == 2


def test_get_splits_for_unknown_transaction_returns_404(client: TestClient):
    response = client.get("/transactions/9999/splits")
    assert response.status_code == 404


def test_set_splits_for_unknown_transaction_returns_404(client: TestClient, category_id: int):
    response = client.put(
        "/transactions/9999/splits",
        json={"splits": [{"category_id": category_id, "amount": -10.0, "memo": None}]},
    )
    assert response.status_code == 404


def test_create_transaction_with_category_feeds_payee_memory(client: TestClient, account_id: int, category_id: int):
    from sqlmodel import select

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import PayeeMemory

    client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "date": "2024-01-05",
            "amount": -42.5,
            "payee": "CARTE 03/01/24 Carrefour Market",
            "category_id": category_id,
        },
    )

    override = app.dependency_overrides[get_db_session]
    session = next(override())
    memory = session.exec(select(PayeeMemory)).first()
    assert memory.normalized_payee == "CARREFOUR MARKET"
    assert memory.category_id == category_id
    assert memory.hit_count == 1


def test_create_transaction_without_category_does_not_feed_payee_memory(client: TestClient, account_id: int):
    from sqlmodel import select

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import PayeeMemory

    client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-01-05", "amount": -10.0, "payee": "Boulangerie"},
    )

    override = app.dependency_overrides[get_db_session]
    session = next(override())
    assert session.exec(select(PayeeMemory)).all() == []


def test_update_transaction_category_feeds_payee_memory(
    client: TestClient, transaction_id: int, category_id: int
):
    from sqlmodel import select

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import PayeeMemory

    client.put(
        f"/transactions/{transaction_id}",
        json={
            "date": "2024-01-05",
            "amount": -50.0,
            "payee": "Supermarche",
            "memo": None,
            "category_id": category_id,
        },
    )

    override = app.dependency_overrides[get_db_session]
    session = next(override())
    memory = session.exec(select(PayeeMemory)).first()
    assert memory.normalized_payee == "SUPERMARCHE"
    assert memory.category_id == category_id


def test_create_transaction_sets_normalized_payee(client: TestClient, account_id: int):
    from sqlmodel import select

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import Transaction

    create_response = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "date": "2024-01-05",
            "amount": -10.0,
            "payee": "CARTE 03/01/24 Boulangerie CB*1234",
        },
    )
    transaction_id = create_response.json()["id"]

    override = app.dependency_overrides[get_db_session]
    session = next(override())
    stored = session.exec(select(Transaction).where(Transaction.id == transaction_id)).one()
    assert stored.normalized_payee == "BOULANGERIE"


def _closed_account(client: TestClient) -> int:
    response = client.post(
        "/accounts",
        json={"name": "Ancien compte", "type": "courant", "opening_date": "2024-01-01", "is_closed": True},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_create_transaction_refused_on_closed_account(client: TestClient):
    closed_id = _closed_account(client)

    response = client.post(
        "/transactions",
        json={"account_id": closed_id, "date": "2024-03-01", "amount": -10.0, "payee": "X"},
    )

    assert response.status_code == 422
    assert "clos" in response.json()["detail"].lower() or "closed" in response.json()["detail"].lower()
    found = client.get("/transactions/search", params={"text": "X", "account_id": closed_id}).json()
    assert found["total"] == 0 if isinstance(found, dict) else found == []


def test_create_transaction_refused_on_unknown_account(client: TestClient):
    response = client.post(
        "/transactions",
        json={"account_id": 999, "date": "2024-03-01", "amount": -10.0, "payee": "X"},
    )

    assert response.status_code == 404


def test_a_year_that_is_certainly_a_typing_mistake_is_refused(client):
    """C-280: the same bounds as the MCP tools, on creation and on edit."""
    account = client.post("/accounts", json={"name": "Dates", "type": "courant", "opening_date": "2024-01-01"}).json()
    body = {"account_id": account["id"], "date": "0001-02-03", "amount": -1.0, "payee": "X",
            "memo": None, "category_id": None}

    refused = client.post("/transactions", json=body)
    assert refused.status_code == 422 and "entre 1900 et 2200" in refused.text

    created = client.post("/transactions", json={**body, "date": "2026-02-03"}).json()
    edited = client.put(f"/transactions/{created['id']}", json={**body, "date": "0202-02-03"})
    assert edited.status_code == 422 and "entre 1900 et 2200" in edited.text
