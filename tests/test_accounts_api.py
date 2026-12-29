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


def test_create_list_update_delete_account(client: TestClient):
    person_response = client.post("/persons", json={"name": "Gaspard"})
    person_id = person_response.json()["id"]

    create_response = client.post(
        "/accounts",
        json={
            "name": "Compte courant",
            "person_id": person_id,
            "type": "courant",
            "institution": "Boursorama",
            "currency": "EUR",
            "opening_balance": 500.0,
            "opening_date": "2024-01-01",
            "is_closed": False,
            "notes": None,
            "sort_order": 0,
        },
    )
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["name"] == "Compte courant"
    assert created["person_id"] == person_id
    assert created["id"] is not None

    list_response = client.get("/accounts")
    assert list_response.status_code == 200
    names = [a["name"] for a in list_response.json()]
    assert "Compte courant" in names

    update_response = client.put(
        f"/accounts/{created['id']}",
        json={
            "name": "Compte courant BoursoBank",
            "person_id": person_id,
            "type": "courant",
            "institution": "BoursoBank",
            "currency": "EUR",
            "opening_balance": 500.0,
            "opening_date": "2024-01-01",
            "is_closed": False,
            "notes": None,
            "sort_order": 0,
        },
    )
    assert update_response.status_code == 200
    assert update_response.json()["institution"] == "BoursoBank"

    delete_response = client.delete(f"/accounts/{created['id']}")
    assert delete_response.status_code == 204

    list_after_delete = client.get("/accounts")
    names_after = [a["name"] for a in list_after_delete.json()]
    assert "Compte courant BoursoBank" not in names_after


def test_update_and_delete_unknown_account_return_404(client: TestClient):
    payload = {
        "name": "X",
        "person_id": None,
        "type": "courant",
        "institution": None,
        "currency": "EUR",
        "opening_balance": 0.0,
        "opening_date": "2024-01-01",
        "is_closed": False,
        "notes": None,
        "sort_order": 0,
    }
    update_response = client.put("/accounts/9999", json=payload)
    assert update_response.status_code == 404

    delete_response = client.delete("/accounts/9999")
    assert delete_response.status_code == 404


def test_account_balance_is_opening_balance_when_no_transactions(client: TestClient):
    create_response = client.post(
        "/accounts",
        json={
            "name": "Livret",
            "person_id": None,
            "type": "epargne",
            "institution": None,
            "currency": "EUR",
            "opening_balance": 1000.0,
            "opening_date": "2024-01-01",
            "is_closed": False,
            "notes": None,
            "sort_order": 0,
        },
    )
    account_id = create_response.json()["id"]

    balance_response = client.get(f"/accounts/{account_id}/balance")
    assert balance_response.status_code == 200
    assert balance_response.json() == {"account_id": account_id, "balance": 1000.0}


def test_account_balance_sums_transactions_on_top_of_opening_balance(client: TestClient, tmp_path: Path):
    from datetime import date as date_type

    from sqlmodel import Session, create_engine

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import Transaction

    create_response = client.post(
        "/accounts",
        json={
            "name": "Compte courant",
            "person_id": None,
            "type": "courant",
            "institution": None,
            "currency": "EUR",
            "opening_balance": 100.0,
            "opening_date": "2024-01-01",
            "is_closed": False,
            "notes": None,
            "sort_order": 0,
        },
    )
    account_id = create_response.json()["id"]

    override = app.dependency_overrides[get_db_session]
    session_gen = override()
    session = next(session_gen)
    session.add(
        Transaction(account_id=account_id, date=date_type(2024, 1, 5), amount=-30.0, raw_payee="X", payee="X")
    )
    session.add(
        Transaction(account_id=account_id, date=date_type(2024, 1, 6), amount=15.5, raw_payee="Y", payee="Y")
    )
    session.commit()

    balance_response = client.get(f"/accounts/{account_id}/balance")
    assert balance_response.status_code == 200
    assert balance_response.json() == {"account_id": account_id, "balance": 85.5}


def test_account_balance_for_unknown_account_returns_404(client: TestClient):
    balance_response = client.get("/accounts/9999/balance")
    assert balance_response.status_code == 404


def test_list_account_transactions_empty(client: TestClient):
    create_response = client.post(
        "/accounts",
        json={
            "name": "Compte vide",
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
    account_id = create_response.json()["id"]

    list_response = client.get(f"/accounts/{account_id}/transactions")
    assert list_response.status_code == 200
    assert list_response.json() == []


def test_list_account_transactions_for_unknown_account_returns_404(client: TestClient):
    list_response = client.get("/accounts/9999/transactions")
    assert list_response.status_code == 404


def test_list_account_transactions_filters_by_category_text_and_date(client: TestClient):
    from datetime import date as date_type

    from sqlmodel import Session, create_engine

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import Category, Transaction

    create_response = client.post(
        "/accounts",
        json={
            "name": "Compte filtres",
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
    account_id = create_response.json()["id"]

    override = app.dependency_overrides[get_db_session]
    session_gen = override()
    session = next(session_gen)
    food = Category(name="Alimentation", kind="depense")
    session.add(food)
    session.commit()
    session.refresh(food)

    session.add(
        Transaction(
            account_id=account_id, date=date_type(2024, 1, 5), amount=-30.0,
            raw_payee="CARREFOUR", payee="Carrefour", category_id=food.id,
        )
    )
    session.add(
        Transaction(
            account_id=account_id, date=date_type(2024, 2, 10), amount=-15.0,
            raw_payee="NETFLIX", payee="Netflix", memo="abonnement",
        )
    )
    session.commit()

    by_category = client.get(f"/accounts/{account_id}/transactions", params={"category_id": food.id})
    assert [t["payee"] for t in by_category.json()] == ["Carrefour"]

    by_text = client.get(f"/accounts/{account_id}/transactions", params={"q": "netflix"})
    assert [t["payee"] for t in by_text.json()] == ["Netflix"]

    by_memo_text = client.get(f"/accounts/{account_id}/transactions", params={"q": "abonnement"})
    assert [t["payee"] for t in by_memo_text.json()] == ["Netflix"]

    by_date_range = client.get(
        f"/accounts/{account_id}/transactions",
        params={"date_from": "2024-01-01", "date_to": "2024-01-31"},
    )
    assert [t["payee"] for t in by_date_range.json()] == ["Carrefour"]


def _account_payload(**overrides) -> dict:
    payload = {
        "name": "Livret A",
        "person_id": None,
        "type": "epargne",
        "institution": None,
        "currency": "EUR",
        "opening_balance": 0.0,
        "opening_date": "2024-01-01",
        "is_closed": False,
        "notes": None,
        "sort_order": 0,
    }
    payload.update(overrides)
    return payload


def test_account_availability_roundtrip_on_create_and_update(client: TestClient):
    created = client.post("/accounts", json=_account_payload(availability="immediate"))
    assert created.status_code == 201
    assert created.json()["availability"] == "immediate"
    account_id = created.json()["id"]

    listed = client.get("/accounts").json()
    assert [a["availability"] for a in listed] == ["immediate"]

    updated = client.put(
        f"/accounts/{account_id}", json=_account_payload(availability="locked")
    )
    assert updated.status_code == 200
    assert updated.json()["availability"] == "locked"


def test_account_availability_defaults_to_the_type(client: TestClient):
    """Without availability, a known type brings its own (I-097); free text leaves it empty."""
    created = client.post("/accounts", json=_account_payload())
    assert created.status_code == 201
    assert created.json()["availability"] == "immediate"
    free = client.post("/accounts", json=_account_payload(name="Tirelire", type="Tirelire"))
    assert (free.json()["type"], free.json()["availability"]) == ("Tirelire", None)


def test_account_invalid_availability_returns_422(client: TestClient):
    create_response = client.post("/accounts", json=_account_payload(availability="soon"))
    assert create_response.status_code == 422

    account_id = client.post("/accounts", json=_account_payload()).json()["id"]
    update_response = client.put(
        f"/accounts/{account_id}", json=_account_payload(availability="soon")
    )
    assert update_response.status_code == 422


def test_account_unknown_person_returns_422(client: TestClient):
    create_response = client.post("/accounts", json=_account_payload(person_id=999))
    assert create_response.status_code == 422
    # Both sentences: the page of a French reader shows the French one.
    assert create_response.json() == {"detail": "Person not found", "detail_fr": "Personne introuvable"}

    account_id = client.post("/accounts", json=_account_payload()).json()["id"]
    update_response = client.put(
        f"/accounts/{account_id}", json=_account_payload(person_id=999)
    )
    assert update_response.status_code == 422
    assert update_response.json() == {"detail": "Person not found", "detail_fr": "Personne introuvable"}
    assert [a["person_id"] for a in client.get("/accounts").json()] == [None]


def test_list_account_balances_returns_every_account_in_one_call(client: TestClient):
    """GET /accounts/balances gives opening balance plus transactions for each account, empty ones included."""
    from datetime import date as date_type

    from backend.database import get_db_session
    from backend.main import app
    from backend.models import Transaction

    def make(name: str, opening: float) -> int:
        response = client.post(
            "/accounts",
            json={"name": name, "type": "courant", "currency": "EUR", "opening_balance": opening,
                  "opening_date": "2024-01-01", "is_closed": False, "sort_order": 0},
        )
        return response.json()["id"]

    first, second = make("Courant", 100.0), make("Livret", 50.0)
    session = next(app.dependency_overrides[get_db_session]())
    session.add(Transaction(account_id=first, date=date_type(2024, 1, 5), amount=-30.0, raw_payee="X", payee="X"))
    session.add(Transaction(account_id=first, date=date_type(2024, 1, 6), amount=15.5, raw_payee="Y", payee="Y"))
    session.commit()

    response = client.get("/accounts/balances")

    assert response.status_code == 200
    by_id = {row["account_id"]: row["balance"] for row in response.json()}
    assert by_id == {first: 85.5, second: 50.0}


def _new_account(client: TestClient, name: str) -> int:
    response = client.post("/accounts", json={"name": name, "type": "courant", "opening_date": "2024-01-01"})
    return response.json()["id"]


def test_delete_account_with_operations_is_refused_and_keeps_everything(client: TestClient):
    """No foreign key is enforced: deleting would leave orphan operations, so it is refused."""
    account_id = _new_account(client, "Courant")
    client.post("/transactions", json={"account_id": account_id, "date": "2024-02-01", "amount": -5.0, "payee": "X"})

    response = client.delete(f"/accounts/{account_id}")

    assert response.status_code == 409
    assert "1 opération" in response.json()["detail"]
    assert "clôtur" in response.json()["detail"]
    assert any(account["id"] == account_id for account in client.get("/accounts").json())


def test_delete_account_targeted_by_a_rule_is_refused(client: TestClient):
    source = _new_account(client, "Courant")
    target = _new_account(client, "Livret")
    created = client.post(
        "/rules",
        json={"field": "payee", "match_type": "contient", "pattern": "VIR", "transfer_account_id": target},
    )
    assert created.status_code == 201

    response = client.delete(f"/accounts/{target}")

    assert response.status_code == 409
    assert "règle" in response.json()["detail"]
    assert source  # the other account is untouched


def test_delete_empty_account_still_works(client: TestClient):
    account_id = _new_account(client, "Vide")
    assert client.delete(f"/accounts/{account_id}").status_code == 204


def test_favorite_account_is_saved_and_kept_by_an_update_without_the_field(client: TestClient):
    account_id = _new_account(client, "Courant")
    assert client.get("/accounts").json()[0]["is_favorite"] is False

    body = {"name": "Courant", "type": "courant", "opening_date": "2024-01-01", "is_favorite": True}
    assert client.put(f"/accounts/{account_id}", json=body).json()["is_favorite"] is True

    # An older client sends the full body without is_favorite: the star must not be lost.
    renamed = {"name": "Compte courant", "type": "courant", "opening_date": "2024-01-01"}
    saved = client.put(f"/accounts/{account_id}", json=renamed).json()
    assert saved["name"] == "Compte courant"
    assert saved["is_favorite"] is True

    unstar = {**renamed, "is_favorite": False}
    assert client.put(f"/accounts/{account_id}", json=unstar).json()["is_favorite"] is False


def test_migration_adds_is_favorite_to_an_old_accounts_table(tmp_path: Path):
    from backend.database import migrate_accounts_favorite

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE accounts (id INTEGER PRIMARY KEY, name VARCHAR)")
        conn.exec_driver_sql("INSERT INTO accounts (name) VALUES ('A')")

    migrate_accounts_favorite(engine)
    migrate_accounts_favorite(engine)

    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT is_favorite FROM accounts").scalar_one() == 0
