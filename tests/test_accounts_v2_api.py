from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Transaction


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'accounts_v2.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine) -> Session:
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _account(session: Session, name: str) -> int:
    account = Account(name=name, type="courant", opening_balance=0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _tx(
    session: Session,
    account_id: int,
    payee: str,
    amount: float = -10.0,
    day: date = date(2024, 1, 5),
) -> int:
    transaction = Transaction(
        account_id=account_id, date=day, amount=amount, raw_payee=payee, payee=payee
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction.id


def test_search_route_all_accounts(client: TestClient, session: Session):
    first = _account(session, "Courant")
    second = _account(session, "Livret")
    _tx(session, first, "Boulangerie", -5.0, date(2024, 1, 1))
    _tx(session, second, "Salaire", 100.0, date(2024, 1, 2))

    response = client.get("/transactions/search")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {item["account_name"] for item in body["items"]} == {"Courant", "Livret"}
    assert set(body["items"][0]) >= {
        "id",
        "date",
        "amount",
        "account_id",
        "account_name",
        "payee",
        "memo",
        "category_path",
        "is_transfer",
        "is_split",
        "pending_suggestion",
    }

    filtered = client.get("/transactions/search", params={"account_id": second})
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["payee"] == "Salaire"


def test_search_route_amount_and_text(client: TestClient, session: Session):
    account_id = _account(session, "Courant")
    _tx(session, account_id, "Café Central", -21.20)
    _tx(session, account_id, "Cafe Nord", -9.90)
    _tx(session, account_id, "Garage", -21.20)

    response = client.get(
        "/transactions/search",
        params={"amount": 21.20, "tolerance": 0.01, "direction": "expense", "text": "CAFE"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["payee"] == "Café Central"

    income = client.get("/transactions/search", params={"amount": 21.20, "direction": "income"})
    assert income.json()["total"] == 0

    bad = client.get("/transactions/search", params={"direction": "sideways"})
    assert bad.status_code == 422


def test_search_route_offset_pages(client: TestClient, session: Session):
    account_id = _account(session, "Courant")
    for day in range(1, 6):
        _tx(session, account_id, f"Achat {day}", -1.0 * day, date(2024, 1, day))

    first = client.get("/transactions/search", params={"limit": 2, "offset": 0}).json()
    second = client.get("/transactions/search", params={"limit": 2, "offset": 2}).json()
    last = client.get("/transactions/search", params={"limit": 2, "offset": 4}).json()

    assert first["total"] == second["total"] == last["total"] == 5
    assert [item["payee"] for item in first["items"]] == ["Achat 5", "Achat 4"]
    assert [item["payee"] for item in second["items"]] == ["Achat 3", "Achat 2"]
    assert [item["payee"] for item in last["items"]] == ["Achat 1"]

    assert client.get("/transactions/search", params={"offset": -1}).status_code == 422


def test_search_route_limit_capped_at_500(client: TestClient, session: Session):
    account_id = _account(session, "Courant")
    _tx(session, account_id, "Achat")

    assert client.get("/transactions/search", params={"limit": 500}).status_code == 200
    assert client.get("/transactions/search", params={"limit": 501}).status_code == 422
    assert client.get("/transactions/search", params={"limit": 0}).status_code == 422


def test_search_route_items_expose_edit_fields(client: TestClient, session: Session):
    account_id = _account(session, "Courant")
    _tx(session, account_id, "Boulangerie", -5.0, date(2024, 1, 1))

    item = client.get("/transactions/search").json()["items"][0]

    assert {"category_id", "category_source", "cleared_status"} <= set(item)
    assert item["category_id"] is None
    assert item["cleared_status"] is None
