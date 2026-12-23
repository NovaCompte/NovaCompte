"""Sorting of transaction lists and the running balance of an account register."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Category, Transaction


@pytest.fixture
def setup(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        account = Account(name="Courant", type="courant", opening_balance=100.0, opening_date=date(2024, 1, 1))
        other = Account(name="Livret", type="epargne", opening_balance=0.0, opening_date=date(2024, 1, 1))
        food = Category(name="Alimentation", kind="expense")
        car = Category(name="Automobile", kind="expense")
        session.add_all([account, other, food, car])
        session.commit()
        rows = [
            # Two operations the same day: the id (entry order) decides which comes first.
            (date(2024, 1, 10), -30.0, "Zara", car.id),
            (date(2024, 1, 5), 200.0, "employeur", None),
            (date(2024, 1, 10), -20.0, "Auchan", food.id),
            (date(2024, 1, 20), -5.0, "boulangerie", food.id),
        ]
        ids = []
        for day, amount, payee, category_id in rows:
            transaction = Transaction(account_id=account.id, date=day, amount=amount, raw_payee=payee,
                                      payee=payee, category_id=category_id)
            session.add(transaction)
            session.commit()
            ids.append(transaction.id)
        session.add(Transaction(account_id=other.id, date=date(2024, 1, 7), amount=999.0, raw_payee="X", payee="X"))
        session.commit()
        account_id = account.id

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override
    yield TestClient(app), account_id, ids
    app.dependency_overrides.clear()


def _payees(response):
    return [row["payee"] for row in response.json()]


def test_default_order_is_newest_first_with_running_balance(setup):
    client, account_id, ids = setup
    response = client.get(f"/accounts/{account_id}/transactions")
    assert _payees(response) == ["boulangerie", "Auchan", "Zara", "employeur"]
    # 100 opening, +200 = 300, -30 (Zara, entered first on the 10th) = 270, -20 = 250, -5 = 245.
    assert [row["running_balance"] for row in response.json()] == [245.0, 250.0, 270.0, 300.0]


def test_running_balance_ignores_filters_and_paging(setup):
    """A filtered or paged list still shows the real account balance at each line."""
    client, account_id, _ = setup
    filtered = client.get(f"/accounts/{account_id}/transactions", params={"q": "auchan"}).json()
    assert [(row["payee"], row["running_balance"]) for row in filtered] == [("Auchan", 250.0)]
    second_page = client.get(f"/accounts/{account_id}/transactions", params={"limit": 2, "offset": 2}).json()
    assert [row["running_balance"] for row in second_page] == [270.0, 300.0]


@pytest.mark.parametrize(
    "sort, order, expected",
    [
        ("date", "asc", ["employeur", "Zara", "Auchan", "boulangerie"]),
        ("payee", "asc", ["Auchan", "boulangerie", "employeur", "Zara"]),
        ("payee", "desc", ["Zara", "employeur", "boulangerie", "Auchan"]),
        ("amount", "asc", ["Zara", "Auchan", "boulangerie", "employeur"]),
        ("amount", "desc", ["employeur", "boulangerie", "Auchan", "Zara"]),
        # Uncategorized first in ascending order; equal categories keep newest first.
        ("category", "asc", ["employeur", "boulangerie", "Auchan", "Zara"]),
    ],
)
def test_account_list_sorts_before_paging(setup, sort, order, expected):
    client, account_id, _ = setup
    response = client.get(f"/accounts/{account_id}/transactions", params={"sort": sort, "order": order})
    assert response.status_code == 200
    assert _payees(response) == expected
    first_two = client.get(
        f"/accounts/{account_id}/transactions", params={"sort": sort, "order": order, "limit": 2}
    )
    assert _payees(first_two) == expected[:2]


def test_unknown_sort_key_is_rejected(setup):
    client, account_id, _ = setup
    assert client.get(f"/accounts/{account_id}/transactions", params={"sort": "id; drop"}).status_code == 422


def test_cross_account_search_sorts_too(setup):
    client, _, _ = setup
    response = client.get("/transactions/search", params={"sort": "amount", "order": "desc"})
    assert [item["payee"] for item in response.json()["items"]] == [
        "X", "employeur", "boulangerie", "Auchan", "Zara"
    ]
    response = client.get("/transactions/search", params={"sort": "payee", "order": "asc"})
    assert [item["payee"] for item in response.json()["items"]] == [
        "Auchan", "boulangerie", "employeur", "X", "Zara"
    ]
