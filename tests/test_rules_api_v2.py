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
def category_id(client: TestClient) -> int:
    return client.post("/categories", json={"name": "Assurance", "kind": "depense"}).json()["id"]


@pytest.fixture
def other_category_id(client: TestClient) -> int:
    return client.post("/categories", json={"name": "Autre", "kind": "depense"}).json()["id"]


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


def _rule(category_id: int, pattern: str = "AXA", **overrides) -> dict:
    body = {
        "field": "payee",
        "match_type": "contient",
        "pattern": pattern,
        "category_id": category_id,
    }
    body.update(overrides)
    return body


def _tx(client: TestClient, account_id: int, payee: str, category_id=None, day: int = 5) -> int:
    response = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "date": f"2025-01-{day:02d}",
            "amount": -10.0,
            "payee": payee,
            "category_id": category_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_list_rules_with_counts(client: TestClient, account_id: int, category_id: int):
    rule_id = client.post("/rules", json=_rule(category_id)).json()["id"]
    _tx(client, account_id, "AXA FRANCE", day=1)
    _tx(client, account_id, "AXA ASSURANCE", day=2)
    _tx(client, account_id, "BOULANGERIE", day=3)

    plain = client.get("/rules").json()
    assert "match_count" not in plain[0]

    counted = client.get("/rules", params={"with_counts": "true"}).json()
    assert counted[0]["id"] == rule_id
    assert counted[0]["match_count"] == 2


def test_preview_returns_counts_and_samples(
    client: TestClient, account_id: int, category_id: int
):
    _tx(client, account_id, "AXA FRANCE", day=1)
    _tx(client, account_id, "BOULANGERIE", day=2)

    response = client.post("/rules/preview", json=_rule(category_id))

    assert response.status_code == 200
    body = response.json()
    assert body["match_count"] == 1
    assert body["uncategorized_count"] == 1
    assert body["would_change_count"] == 0
    assert len(body["samples"]) == 1
    assert body["samples"][0]["payee"] == "AXA FRANCE"
    assert client.get("/rules").json() == []


def test_preview_invalid_regex_422(client: TestClient, category_id: int):
    response = client.post("/rules/preview", json=_rule(category_id, "(", match_type="regex"))
    assert response.status_code == 422


def test_apply_rule_default_and_include_categorized(
    client: TestClient, account_id: int, category_id: int, other_category_id: int
):
    rule_id = client.post("/rules", json=_rule(category_id)).json()["id"]
    free = _tx(client, account_id, "AXA FRANCE", day=1)
    taken = _tx(client, account_id, "AXA AUTO", other_category_id, day=2)

    first = client.post(f"/rules/{rule_id}/apply")
    assert first.status_code == 200
    assert first.json() == {"updated": 1}

    by_id = {t["id"]: t for t in client.get(f"/accounts/{account_id}/transactions").json()}
    assert by_id[free]["category_id"] == category_id
    assert by_id[taken]["category_id"] == other_category_id

    second = client.post(f"/rules/{rule_id}/apply", json={"include_categorized": True})
    assert second.json() == {"updated": 1}
    by_id = {t["id"]: t for t in client.get(f"/accounts/{account_id}/transactions").json()}
    assert by_id[taken]["category_id"] == category_id


def test_apply_inactive_rule_409(client: TestClient, category_id: int):
    rule_id = client.post("/rules", json=_rule(category_id, enabled=False)).json()["id"]
    assert client.post(f"/rules/{rule_id}/apply").status_code == 409


def test_activate_proposed_rule(client: TestClient, category_id: int):
    rule_id = client.post("/rules", json=_rule(category_id, status="proposed")).json()["id"]

    response = client.post(f"/rules/{rule_id}/activate")

    assert response.status_code == 200
    assert response.json()["status"] == "active"
    assert response.json()["enabled"] is True


def test_disable_rule(client: TestClient, category_id: int):
    rule_id = client.post("/rules", json=_rule(category_id)).json()["id"]

    response = client.post(f"/rules/{rule_id}/disable")

    assert response.status_code == 200
    assert response.json()["status"] == "disabled"
    assert response.json()["enabled"] is False


def test_activate_unknown_rule_404(client: TestClient):
    assert client.post("/rules/999/activate").status_code == 404
    assert client.post("/rules/999/disable").status_code == 404
    assert client.post("/rules/999/apply").status_code == 404


def test_conflicts(
    client: TestClient, account_id: int, category_id: int, other_category_id: int
):
    low = client.post("/rules", json=_rule(category_id, "AXA", priority=1)).json()["id"]
    high = client.post("/rules", json=_rule(other_category_id, "FRANCE", priority=5)).json()["id"]
    tx_id = _tx(client, account_id, "AXA FRANCE")

    response = client.get("/rules/conflicts")

    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["transaction_id"] == tx_id
    assert {rule["id"] for rule in rows[0]["rules"]} == {low, high}
    assert rows[0]["winner_rule_id"] == high


def test_unrecognized_payees(client: TestClient, account_id: int):
    _tx(client, account_id, "MYSTERE SARL", day=1)
    _tx(client, account_id, "MYSTERE SARL", day=2)
    _tx(client, account_id, "AUTRE", day=3)

    response = client.get("/rules/unrecognized-payees")

    assert response.status_code == 200
    rows = response.json()
    assert rows[0]["count"] == 2
    assert rows[0]["total"] == -20.0
    assert {"normalized_payee", "last_date", "sample_transaction_id"} <= set(rows[0])

    limited = client.get("/rules/unrecognized-payees", params={"limit": 1}).json()
    assert len(limited) == 1
    assert client.get("/rules/unrecognized-payees", params={"limit": 501}).status_code == 422


def test_draft_from_transaction(client: TestClient, account_id: int, category_id: int):
    tx_id = _tx(client, account_id, "AXA FRANCE 1234", category_id)

    response = client.get(f"/rules/draft-from-transaction/{tx_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["field"] == "payee"
    assert body["match_type"] == "contient"
    assert "1234" not in body["pattern"]
    assert body["category_id"] == category_id
    assert body["scope_account_id"] is None


def test_draft_from_unknown_transaction_404(client: TestClient):
    response = client.get("/rules/draft-from-transaction/999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Transaction not found"


def test_transfer_rule_roundtrip_and_validation(client: TestClient, category_id: int, account_id: int):
    base = {"field": "payee", "match_type": "contient", "pattern": "LIVRET"}

    created = client.post("/rules", json={**base, "transfer_account_id": account_id})
    assert created.status_code == 201
    assert created.json()["category_id"] is None
    assert created.json()["transfer_account_id"] == account_id
    assert client.get("/rules").json()[0]["transfer_account_id"] == account_id

    both = client.post("/rules", json={**base, "transfer_account_id": account_id, "category_id": category_id})
    assert both.status_code == 422
    neither = client.post("/rules", json=base)
    assert neither.status_code == 422
