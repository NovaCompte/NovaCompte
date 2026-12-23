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
    response = client.post("/categories", json={"name": "Assurance", "kind": "depense"})
    return response.json()["id"]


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


def test_create_list_update_delete_rule(client: TestClient, category_id: int):
    create_response = client.post(
        "/rules",
        json={
            "field": "payee",
            "match_type": "contient",
            "pattern": "AXA",
            "category_id": category_id,
            "priority": 0,
            "scope_account_id": None,
            "enabled": True,
        },
    )
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["pattern"] == "AXA"

    list_response = client.get("/rules")
    assert [r["id"] for r in list_response.json()] == [created["id"]]

    update_response = client.put(
        f"/rules/{created['id']}",
        json={
            "field": "payee",
            "match_type": "exact",
            "pattern": "AXA ASSURANCES",
            "category_id": category_id,
            "priority": 2,
            "scope_account_id": None,
            "enabled": False,
        },
    )
    assert update_response.status_code == 200
    updated = update_response.json()
    assert updated["match_type"] == "exact"
    assert updated["enabled"] is False

    delete_response = client.delete(f"/rules/{created['id']}")
    assert delete_response.status_code == 204

    list_after_delete = client.get("/rules")
    assert list_after_delete.json() == []


def test_update_and_delete_unknown_rule_return_404(client: TestClient, category_id: int):
    payload = {
        "field": "payee",
        "match_type": "contient",
        "pattern": "X",
        "category_id": category_id,
        "priority": 0,
        "scope_account_id": None,
        "enabled": True,
    }
    update_response = client.put("/rules/9999", json=payload)
    assert update_response.status_code == 404

    delete_response = client.delete("/rules/9999")
    assert delete_response.status_code == 404


def test_apply_rules_categorizes_matching_uncategorized_transactions(
    client: TestClient, account_id: int, category_id: int
):
    txn_response = client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-01-05", "amount": -9.64, "payee": "PRLV SEPA AXA ASSURANCES"},
    )
    transaction_id = txn_response.json()["id"]

    client.post(
        "/rules",
        json={
            "field": "payee",
            "match_type": "contient",
            "pattern": "AXA",
            "category_id": category_id,
            "priority": 0,
            "scope_account_id": None,
            "enabled": True,
        },
    )

    apply_response = client.post("/rules/apply")
    assert apply_response.status_code == 200
    assert apply_response.json() == {"updated": 1, "remaining_uncategorized": 0}

    transactions = client.get(f"/accounts/{account_id}/transactions").json()
    updated = next(t for t in transactions if t["id"] == transaction_id)
    assert updated["category_id"] == category_id


def test_apply_rules_leaves_already_categorized_transactions_untouched(
    client: TestClient, account_id: int, category_id: int
):
    other_category = client.post("/categories", json={"name": "Loisirs", "kind": "depense"}).json()["id"]
    client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "date": "2024-01-05",
            "amount": -20.0,
            "payee": "AXA CINEMA",
            "category_id": other_category,
        },
    )
    client.post(
        "/rules",
        json={
            "field": "payee",
            "match_type": "contient",
            "pattern": "AXA",
            "category_id": category_id,
            "priority": 0,
            "scope_account_id": None,
            "enabled": True,
        },
    )

    apply_response = client.post("/rules/apply")
    assert apply_response.json() == {"updated": 0, "remaining_uncategorized": 0}

    transactions = client.get(f"/accounts/{account_id}/transactions").json()
    assert transactions[0]["category_id"] == other_category


def test_apply_rules_reports_remaining_uncategorized(client: TestClient, account_id: int):
    client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-01-05", "amount": -5.0, "payee": "TOTALLY UNKNOWN"},
    )

    apply_response = client.post("/rules/apply")
    assert apply_response.json() == {"updated": 0, "remaining_uncategorized": 1}


def test_apply_rules_excludes_split_transactions(
    client: TestClient, account_id: int, category_id: int
):
    txn_response = client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-01-05", "amount": -9.64, "payee": "PRLV SEPA AXA ASSURANCES"},
    )
    transaction_id = txn_response.json()["id"]

    split_category = client.post("/categories", json={"name": "Sante", "kind": "depense"}).json()["id"]
    client.put(
        f"/transactions/{transaction_id}/splits",
        json={"splits": [{"category_id": split_category, "amount": -9.64, "memo": None}]},
    )

    client.post(
        "/rules",
        json={
            "field": "payee",
            "match_type": "contient",
            "pattern": "AXA",
            "category_id": category_id,
            "priority": 0,
            "scope_account_id": None,
            "enabled": True,
        },
    )

    apply_response = client.post("/rules/apply")
    assert apply_response.status_code == 200

    transactions = client.get(f"/accounts/{account_id}/transactions").json()
    split_transaction = next(t for t in transactions if t["id"] == transaction_id)
    assert split_transaction["category_id"] is None


def test_apply_rules_skips_transfers(client: TestClient, account_id: int, category_id: int):
    transaction_id = client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-01-05", "amount": -9.64, "payee": "PRLV SEPA AXA ASSURANCES"},
    ).json()["id"]
    other_account = client.post(
        "/accounts",
        json={
            "name": "Livret", "person_id": None, "type": "epargne", "institution": None,
            "currency": "EUR", "opening_balance": 0.0, "opening_date": "2024-01-01",
            "is_closed": False, "notes": None, "sort_order": 0,
        },
    ).json()["id"]
    client.post("/transfers/assign", json={"transaction_id": transaction_id, "target_account_id": other_account})
    client.post(
        "/rules",
        json={
            "field": "payee", "match_type": "contient", "pattern": "AXA",
            "category_id": category_id, "priority": 0, "scope_account_id": None, "enabled": True,
        },
    )

    response = client.post("/rules/apply")

    assert response.json() == {"updated": 0, "remaining_uncategorized": 0}
    row = client.get(f"/accounts/{account_id}/transactions").json()[0]
    assert row["category_id"] is None and row["is_transfer"] is True


def test_rules_apply_endpoint_handles_transfer_rule(client: TestClient, account_id: int):
    livret = client.post(
        "/accounts",
        json={
            "name": "Livret", "person_id": None, "type": "epargne", "institution": None,
            "currency": "EUR", "opening_balance": 0.0, "opening_date": "2024-01-01",
            "is_closed": False, "notes": None, "sort_order": 0,
        },
    ).json()["id"]
    transaction_id = client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2024-01-05", "amount": -30.0, "payee": "VIR LIVRET A"},
    ).json()["id"]
    client.post(
        "/rules",
        json={"field": "payee", "match_type": "contient", "pattern": "LIVRET", "transfer_account_id": livret},
    )

    response = client.post("/rules/apply")

    assert response.json() == {"updated": 1, "remaining_uncategorized": 0}
    row = client.get(f"/accounts/{account_id}/transactions").json()[0]
    assert row["id"] == transaction_id
    assert row["transfer_state"] == "pending" and row["transfer_account_id"] == livret


def test_a_regex_without_a_time_bound_is_refused_in_french(client: TestClient, category_id: int):
    """C-008: back references with many repeats cannot be evaluated safely."""
    body = {"field": "payee", "match_type": "regex", "pattern": r"(\w+)\s.*\s.*\1", "category_id": category_id}
    response = client.post("/rules", json=body)
    assert response.status_code == 422
    assert "bloquer NovaCompte" in response.text

    accepted = client.post("/rules", json={**body, "pattern": r"(a|a)+$"})
    assert accepted.status_code == 201
    assert accepted.json()["problem"] is None


def test_preview_of_a_transfer_rule_leaves_out_the_target_account(client: TestClient, account_id: int):
    """I-037 (4): applying ignores the target's own operations, so the preview must too."""
    other = client.post("/accounts", json={"name": "Livret", "type": "epargne", "opening_date": "2024-01-01"}).json()["id"]
    for account in (account_id, other):
        client.post("/transactions", json={"account_id": account, "date": "2026-03-01", "amount": -10.0,
                                           "payee": "VIR EPARGNE", "memo": None, "category_id": None})
    draft = {"field": "raw_payee", "match_type": "contient", "pattern": "EPARGNE", "transfer_account_id": other}

    preview = client.post("/rules/preview", json=draft).json()
    assert (preview["match_count"], preview["uncategorized_count"]) == (1, 1)
    assert [sample["account_name"] for sample in preview["samples"]] == ["Compte courant"]

    rule_id = client.post("/rules", json=draft).json()["id"]
    category = client.post("/categories", json={"name": "Divers", "kind": "depense"}).json()["id"]
    client.post("/rules", json={"field": "raw_payee", "match_type": "contient", "pattern": "VIR",
                                "category_id": category})
    conflicts = client.get("/rules/conflicts").json()
    assert len(conflicts) == 1  # not the line of the target account: only one rule can act on it
    counted = client.get("/rules?with_counts=true").json()[0]["match_count"]
    assert counted == client.post(f"/rules/{rule_id}/apply").json()["updated"] == 1
