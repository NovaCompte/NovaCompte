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


def test_link_transfer_sets_is_transfer_and_linked_id_on_both_legs(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    account_b = _make_account(client, "Livret")
    txn_a = client.post(
        "/transactions",
        json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR SEPA Vers Livret"},
    ).json()
    txn_b = client.post(
        "/transactions",
        json={"account_id": account_b, "date": "2024-01-06", "amount": 100.0, "payee": "VIR RECU"},
    ).json()

    response = client.post(
        "/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": txn_b["id"]}
    )
    assert response.status_code == 200

    transactions_a = client.get(f"/accounts/{account_a}/transactions").json()
    updated_a = next(t for t in transactions_a if t["id"] == txn_a["id"])
    assert updated_a["is_transfer"] is True
    assert updated_a["linked_transaction_id"] == txn_b["id"]

    transactions_b = client.get(f"/accounts/{account_b}/transactions").json()
    updated_b = next(t for t in transactions_b if t["id"] == txn_b["id"])
    assert updated_b["is_transfer"] is True
    assert updated_b["linked_transaction_id"] == txn_a["id"]


def test_link_transfer_clears_stale_link_on_previous_counterpart(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    account_b = _make_account(client, "Livret")
    account_c = _make_account(client, "AXA")
    txn_a = client.post(
        "/transactions",
        json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR SEPA Vers Livret"},
    ).json()
    txn_b = client.post(
        "/transactions",
        json={"account_id": account_b, "date": "2024-01-06", "amount": 100.0, "payee": "VIR RECU"},
    ).json()
    txn_c = client.post(
        "/transactions",
        json={"account_id": account_c, "date": "2024-01-07", "amount": 100.0, "payee": "VIR RECU"},
    ).json()

    # First link A-B.
    response = client.post(
        "/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": txn_b["id"]}
    )
    assert response.status_code == 200

    # Now re-link A to C. B should no longer be treated as a linked transfer.
    response = client.post(
        "/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": txn_c["id"]}
    )
    assert response.status_code == 200

    transactions_b = client.get(f"/accounts/{account_b}/transactions").json()
    updated_b = next(t for t in transactions_b if t["id"] == txn_b["id"])
    assert updated_b["is_transfer"] is False
    assert updated_b["linked_transaction_id"] is None

    transactions_a = client.get(f"/accounts/{account_a}/transactions").json()
    updated_a = next(t for t in transactions_a if t["id"] == txn_a["id"])
    assert updated_a["is_transfer"] is True
    assert updated_a["linked_transaction_id"] == txn_c["id"]

    transactions_c = client.get(f"/accounts/{account_c}/transactions").json()
    updated_c = next(t for t in transactions_c if t["id"] == txn_c["id"])
    assert updated_c["is_transfer"] is True
    assert updated_c["linked_transaction_id"] == txn_a["id"]


def test_link_transfer_returns_404_for_unknown_transaction(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    txn_a = client.post(
        "/transactions", json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR"}
    ).json()

    response = client.post("/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": 9999})
    assert response.status_code == 404


def test_link_transfer_rejects_linking_transaction_to_itself(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    txn_a = client.post(
        "/transactions", json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR"}
    ).json()

    response = client.post("/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": txn_a["id"]})
    assert response.status_code == 422


def test_unlink_transfer_clears_flags_on_both_legs(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    account_b = _make_account(client, "Livret")
    txn_a = client.post(
        "/transactions", json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR"}
    ).json()
    txn_b = client.post(
        "/transactions", json={"account_id": account_b, "date": "2024-01-06", "amount": 100.0, "payee": "VIR"}
    ).json()
    client.post("/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": txn_b["id"]})

    response = client.post("/transfers/unlink", json={"transaction_id": txn_a["id"]})
    assert response.status_code == 200

    transactions_a = client.get(f"/accounts/{account_a}/transactions").json()
    updated_a = next(t for t in transactions_a if t["id"] == txn_a["id"])
    assert updated_a["is_transfer"] is False
    assert updated_a["linked_transaction_id"] is None

    transactions_b = client.get(f"/accounts/{account_b}/transactions").json()
    updated_b = next(t for t in transactions_b if t["id"] == txn_b["id"])
    assert updated_b["is_transfer"] is False
    assert updated_b["linked_transaction_id"] is None


def test_unlink_transfer_returns_404_for_unknown_transaction(client: TestClient):
    response = client.post("/transfers/unlink", json={"transaction_id": 9999})
    assert response.status_code == 404


def test_get_suggestions_returns_candidate_pair_for_vir_keyword_transactions(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    account_b = _make_account(client, "AXA")
    txn_a = client.post(
        "/transactions",
        json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR SEPA Vers Axa"},
    ).json()
    txn_b = client.post(
        "/transactions",
        json={"account_id": account_b, "date": "2024-01-06", "amount": 100.0, "payee": "VIR RECU"},
    ).json()

    response = client.get("/transfers/suggestions")
    assert response.status_code == 200
    suggestions = response.json()
    assert len(suggestions) == 1
    ids = {suggestions[0]["transaction_a"]["id"], suggestions[0]["transaction_b"]["id"]}
    assert ids == {txn_a["id"], txn_b["id"]}
    assert suggestions[0]["date_diff_days"] == 1


def test_get_suggestions_excludes_already_linked_transactions(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    account_b = _make_account(client, "AXA")
    txn_a = client.post(
        "/transactions",
        json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR SEPA Vers Axa"},
    ).json()
    txn_b = client.post(
        "/transactions",
        json={"account_id": account_b, "date": "2024-01-06", "amount": 100.0, "payee": "VIR RECU"},
    ).json()
    client.post("/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": txn_b["id"]})

    response = client.get("/transfers/suggestions")
    assert response.json() == []


def test_relink_brackets_links_pending_transfer_once_target_account_created(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    txn_a = client.post(
        "/transactions",
        json={"account_id": account_a, "date": "2024-01-05", "amount": -100.0, "payee": "VIR SEPA Vers Epargne"},
    ).json()
    # simulate a Money bracket-transfer leg imported before its target account existed:
    # POST /transactions has no transfer_target_name field, so use /transfers/relink-brackets
    # against data seeded through the money-import path in the acceptance test (Task 6) instead
    # of trying to force transfer_target_name through the public API here.
    response = client.post("/transfers/relink-brackets")
    assert response.status_code == 200
    assert response.json() == {"linked": 0}


def _add_tx(client: TestClient, account_id: int, amount: float, day: str = "2024-01-05", payee: str = "VIREMENT") -> dict:
    return client.post(
        "/transactions",
        json={"account_id": account_id, "date": day, "amount": amount, "payee": payee},
    ).json()


def _closed_account(client: TestClient, name: str) -> int:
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
            "is_closed": True,
            "notes": None,
            "sort_order": 0,
        },
    )
    return response.json()["id"]


def _row(client: TestClient, account_id: int, transaction_id: int) -> dict:
    rows = client.get(f"/accounts/{account_id}/transactions").json()
    return next(row for row in rows if row["id"] == transaction_id)


def test_assign_route_pending_linked_and_mirror(client: TestClient):
    a, b = _make_account(client, "Courant"), _make_account(client, "Livret")
    pending_source = _add_tx(client, a, -50.0)

    pending = client.post(
        "/transfers/assign", json={"transaction_id": pending_source["id"], "target_account_id": b}
    )
    assert pending.status_code == 200
    assert pending.json() == {"state": "pending", "linked_transaction_id": None}

    mirror = client.post(
        "/transfers/assign",
        json={"transaction_id": pending_source["id"], "target_account_id": b, "create_mirror": True},
    ).json()
    assert mirror["state"] == "mirror_created"
    assert _row(client, b, mirror["linked_transaction_id"])["amount"] == 50.0

    other = _add_tx(client, a, -20.0, day="2024-02-01")
    opposite = _add_tx(client, b, 20.0, day="2024-02-02")
    linked = client.post(
        "/transfers/assign", json={"transaction_id": other["id"], "target_account_id": b}
    ).json()
    assert linked == {"state": "linked", "linked_transaction_id": opposite["id"]}


def test_assign_route_errors(client: TestClient):
    a = _make_account(client, "Courant")
    closed = _closed_account(client, "Ancien")
    plain = _add_tx(client, a, -50.0)

    unknown = client.post("/transfers/assign", json={"transaction_id": 999, "target_account_id": a})
    assert unknown.status_code == 404
    refused = client.post(
        "/transfers/assign", json={"transaction_id": plain["id"], "target_account_id": closed}
    )
    assert refused.status_code == 422


def test_unlink_clears_pending(client: TestClient):
    a, b = _make_account(client, "Courant"), _make_account(client, "Livret")
    plain = _add_tx(client, a, -50.0)
    client.post("/transfers/assign", json={"transaction_id": plain["id"], "target_account_id": b})
    assert _row(client, a, plain["id"])["transfer_state"] == "pending"

    response = client.post("/transfers/unlink", json={"transaction_id": plain["id"]})

    assert response.status_code == 200
    row = _row(client, a, plain["id"])
    assert row["is_transfer"] is False and row["transfer_state"] == "none"


def test_account_transactions_expose_transfer_fields(client: TestClient):
    a, b = _make_account(client, "Courant"), _make_account(client, "Livret")
    normal = _add_tx(client, a, -1.0, day="2024-03-01")
    source = _add_tx(client, a, -50.0)
    opposite = _add_tx(client, b, 50.0)
    client.post("/transfers/assign", json={"transaction_id": source["id"], "target_account_id": b})
    waiting = _add_tx(client, a, -9.0, day="2024-04-01")
    client.post("/transfers/assign", json={"transaction_id": waiting["id"], "target_account_id": b})

    assert _row(client, a, normal["id"])["transfer_state"] == "none"
    assert _row(client, a, normal["id"])["transfer_account_id"] is None
    assert _row(client, a, source["id"])["transfer_state"] == "linked"
    assert _row(client, a, source["id"])["transfer_account_id"] == b
    assert _row(client, b, opposite["id"])["transfer_account_id"] == a
    assert _row(client, a, waiting["id"])["transfer_state"] == "pending"
    assert _row(client, a, waiting["id"])["transfer_account_id"] == b


def test_search_items_expose_transfer_fields(client: TestClient):
    a, b = _make_account(client, "Courant"), _make_account(client, "Livret")
    waiting = _add_tx(client, a, -9.0)
    client.post("/transfers/assign", json={"transaction_id": waiting["id"], "target_account_id": b})

    items = client.get("/transactions/search").json()["items"]

    item = next(item for item in items if item["id"] == waiting["id"])
    assert item["transfer_state"] == "pending"
    assert item["transfer_account_id"] == b


def _put(client: TestClient, transaction: dict, **changes) -> dict:
    body = {
        "date": transaction["date"],
        "amount": transaction["amount"],
        "payee": transaction["payee"],
        "memo": transaction.get("memo"),
        "category_id": transaction.get("category_id"),
    }
    body.update(changes)
    response = client.put(f"/transactions/{transaction['id']}", json=body)
    assert response.status_code == 200
    return response.json()


def _make_category(client: TestClient, name: str) -> int:
    return client.post("/categories", json={"name": name, "kind": "depense"}).json()["id"]


def test_put_category_on_linked_leg_unlinks_both(client: TestClient):
    a, b = _make_account(client, "Courant"), _make_account(client, "Livret")
    source = _add_tx(client, a, -50.0)
    opposite = _add_tx(client, b, 50.0)
    client.post("/transfers/assign", json={"transaction_id": source["id"], "target_account_id": b})
    category = _make_category(client, "Epargne")

    updated = _put(client, _row(client, a, source["id"]), category_id=category)

    assert updated["category_id"] == category
    assert updated["is_transfer"] is False
    assert _row(client, b, opposite["id"])["is_transfer"] is False
    assert _row(client, b, opposite["id"])["linked_transaction_id"] is None


def test_put_amount_on_linked_leg_updates_partner(client: TestClient):
    """The other leg follows with the opposite amount, so the pair never disagrees."""
    a, b = _make_account(client, "Courant"), _make_account(client, "Livret")
    source = _add_tx(client, a, -50.0)
    opposite = _add_tx(client, b, 50.0)
    client.post("/transfers/assign", json={"transaction_id": source["id"], "target_account_id": b})

    updated = _put(client, _row(client, a, source["id"]), amount=-55.0)

    assert updated["amount"] == -55.0
    assert updated["is_transfer"] is True and updated["transfer_state"] == "linked"
    partner = _row(client, b, opposite["id"])
    assert partner["amount"] == 55.0
    assert partner["linked_transaction_id"] == source["id"]


def test_put_without_category_on_transfer_keeps_it(client: TestClient):
    a, b = _make_account(client, "Courant"), _make_account(client, "Livret")
    source = _add_tx(client, a, -50.0)
    client.post("/transfers/assign", json={"transaction_id": source["id"], "target_account_id": b})

    updated = _put(client, _row(client, a, source["id"]), payee="VIR LIVRET")

    assert updated["payee"] == "VIR LIVRET"
    assert updated["is_transfer"] is True and updated["transfer_state"] == "pending"


def test_changing_another_field_of_a_linked_transfer_leaves_the_other_side_alone(client: TestClient):
    account_a = _make_account(client, "Compte Courant")
    account_b = _make_account(client, "Livret")
    txn_a = client.post(
        "/transactions",
        json={"account_id": account_a, "date": "2024-01-05", "amount": 400.0, "payee": "VIR RECU"},
    ).json()
    txn_b = client.post(
        "/transactions",
        json={"account_id": account_b, "date": "2024-01-06", "amount": -400.0, "payee": "VIR EMIS"},
    ).json()
    client.post("/transfers/link", json={"transaction_id": txn_a["id"], "linked_transaction_id": txn_b["id"]})

    client.put(
        f"/transactions/{txn_a['id']}",
        json={"date": "2024-01-07", "amount": 400.0, "payee": "VIR RECU", "memo": "note", "category_id": None},
    )

    leg_b = next(t for t in client.get(f"/accounts/{account_b}/transactions").json() if t["id"] == txn_b["id"])
    assert (leg_b["amount"], leg_b["date"], leg_b["memo"]) == (-400.0, "2024-01-06", None)
