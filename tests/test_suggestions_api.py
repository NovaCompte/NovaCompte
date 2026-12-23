from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import backend.database as db_module
from backend.main import app
from backend.models import Account, Category, PayeeMemory, Transaction
from backend.services import suggestions_service


@pytest.fixture
def client():
    # conftest.py already points backend.database.engine at a temporary SQLite file.
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db(client):
    with Session(db_module.engine) as session:
        yield session


def add(session: Session, obj):
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


@pytest.fixture
def account(db) -> Account:
    return add(db, Account(name="Courant", type="courant", opening_date=date(2026, 1, 1)))


def make_category(db, name, **kwargs) -> Category:
    return add(db, Category(name=name, kind="depense", **kwargs))


def make_tx(db, account, payee="CARREFOUR MARKET", amount=-21.2) -> Transaction:
    return add(
        db,
        Transaction(
            account_id=account.id,
            date=date(2026, 10, 5),
            amount=amount,
            raw_payee=payee,
            payee=payee,
        ),
    )


def propose(db, transaction, category, reason="enseigne") -> int:
    result = suggestions_service.propose(
        db, [{"transaction_id": transaction.id, "category_id": category.id, "reason": reason}]
    )
    return result["accepted"][0]["suggestion_id"]


def reload(db, model, pk):
    db.expire_all()
    return db.get(model, pk)


def test_list_pending_empty(client):
    response = client.get("/suggestions", params={"status": "pending"})
    assert response.status_code == 200
    assert response.json() == []


def test_list_pending_defaults_to_pending(client, db, account):
    propose(db, make_tx(db, account), make_category(db, "Courses"))
    assert len(client.get("/suggestions").json()) == 1


def test_list_unsupported_status_is_422(client):
    assert client.get("/suggestions", params={"status": "accepted"}).status_code == 422


def test_list_after_propose(client, db, account):
    category = make_category(db, "Courses")
    transaction = make_tx(db, account)
    suggestion_id = propose(db, transaction, category)

    items = client.get("/suggestions", params={"status": "pending"}).json()

    assert len(items) == 1
    item = items[0]
    assert item["id"] == suggestion_id
    assert item["transaction_id"] == transaction.id
    assert item["account_name"] == "Courant"
    assert item["category_id"] == category.id
    assert item["category_path"] == "Courses"
    assert item["reason"] == "enseigne"
    assert item["amount"] == -21.2


def test_accept_categorizes_and_feeds_payee_memory(client, db, account):
    category = make_category(db, "Courses")
    transaction = make_tx(db, account)
    suggestion_id = propose(db, transaction, category)

    response = client.post(f"/suggestions/{suggestion_id}/accept")

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert reload(db, Transaction, transaction.id).category_id == category.id
    memories = db.exec(select(PayeeMemory)).all()
    assert [m.category_id for m in memories] == [category.id]
    assert client.get("/suggestions").json() == []


def test_accept_with_corrected_category(client, db, account):
    proposed = make_category(db, "Courses")
    corrected = make_category(db, "Loisirs")
    transaction = make_tx(db, account)
    suggestion_id = propose(db, transaction, proposed)

    response = client.post(
        f"/suggestions/{suggestion_id}/accept", json={"category_id": corrected.id}
    )

    assert response.status_code == 200
    assert reload(db, Transaction, transaction.id).category_id == corrected.id


def test_accept_with_null_body_category_uses_proposal(client, db, account):
    category = make_category(db, "Courses")
    transaction = make_tx(db, account)
    suggestion_id = propose(db, transaction, category)

    response = client.post(f"/suggestions/{suggestion_id}/accept", json={"category_id": None})

    assert response.status_code == 200
    assert reload(db, Transaction, transaction.id).category_id == category.id


def test_reject_leaves_transaction_uncategorized(client, db, account):
    transaction = make_tx(db, account)
    suggestion_id = propose(db, transaction, make_category(db, "Courses"))

    response = client.post(f"/suggestions/{suggestion_id}/reject")

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert reload(db, Transaction, transaction.id).category_id is None
    assert client.get("/suggestions").json() == []


def test_accept_already_decided_is_409(client, db, account):
    suggestion_id = propose(db, make_tx(db, account), make_category(db, "Courses"))
    client.post(f"/suggestions/{suggestion_id}/reject")

    response = client.post(f"/suggestions/{suggestion_id}/accept")

    assert response.status_code == 409
    assert response.json()["detail"]
    assert client.post(f"/suggestions/{suggestion_id}/reject").status_code == 409


def test_unknown_suggestion_is_404(client):
    assert client.post("/suggestions/9999/accept").status_code == 404
    assert client.post("/suggestions/9999/reject").status_code == 404


def test_accept_with_archived_category_is_422(client, db, account):
    suggestion_id = propose(db, make_tx(db, account), make_category(db, "Courses"))
    archived = make_category(db, "Ancienne", is_archived=True)

    response = client.post(
        f"/suggestions/{suggestion_id}/accept", json={"category_id": archived.id}
    )

    assert response.status_code == 422


def test_accept_all_reports_failures_and_accepts_the_rest(client, db, account):
    category = make_category(db, "Courses")
    doomed_category = make_category(db, "Bientot archivee")
    good = make_tx(db, account, payee="A")
    doomed = make_tx(db, account, payee="B")
    propose(db, good, category)
    doomed_id = propose(db, doomed, doomed_category)
    doomed_category.is_archived = True
    add(db, doomed_category)

    response = client.post("/suggestions/accept-all")

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 1
    assert [f["id"] for f in body["failed"]] == [doomed_id]
    assert body["failed"][0]["message"]
    assert reload(db, Transaction, good.id).category_id == category.id
    assert reload(db, Transaction, doomed.id).category_id is None
