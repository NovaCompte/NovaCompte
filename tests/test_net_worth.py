from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Person, Transaction
from backend.services.errors import ValidationError
from backend.services.net_worth import net_worth_series


@pytest.fixture
def engine(tmp_path: Path):
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(test_engine)
    return test_engine


@pytest.fixture
def session(engine):
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, name: str, **kwargs) -> Account:
    values = {"type": "courant", "opening_balance": 0.0, "opening_date": date(2025, 1, 1)}
    values.update(kwargs)
    account = Account(name=name, **values)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _tx(session: Session, account: Account, day: date, amount: float, **kwargs) -> None:
    session.add(
        Transaction(
            account_id=account.id, date=day, amount=amount, raw_payee="x", payee="x", **kwargs
        )
    )
    session.commit()


def test_net_worth_month_end_points(session: Session):
    _account(session, "A", opening_balance=100.0)
    result = net_worth_series(session, date(2026, 1, 15), date(2026, 3, 10), "total")
    assert [p["date"] for p in result["points"]] == ["2026-01-31", "2026-02-28", "2026-03-10"]
    assert result["series"] == [{"key": "total", "label": "Total"}]
    assert result["points"][0]["values"] == {"total": 100.0}


def test_net_worth_date_to_month_end_is_not_duplicated(session: Session):
    _account(session, "A")
    result = net_worth_series(session, date(2026, 1, 31), date(2026, 2, 28), "total")
    assert [p["date"] for p in result["points"]] == ["2026-01-31", "2026-02-28"]


def test_net_worth_includes_opening_and_transfers(session: Session):
    checking = _account(session, "Courant", opening_balance=1000.0)
    savings = _account(session, "Livret", opening_balance=500.0)
    _tx(session, checking, date(2025, 12, 20), -50.0)
    _tx(session, checking, date(2026, 1, 10), -200.0, is_transfer=True)
    _tx(session, savings, date(2026, 1, 10), 200.0, is_transfer=True)
    _tx(session, checking, date(2026, 2, 5), -30.0)
    _tx(session, checking, date(2026, 3, 20), -999.0)  # after date_to

    result = net_worth_series(session, date(2026, 1, 1), date(2026, 2, 28), "account")
    january, february = result["points"]
    assert january["values"] == {f"acct:{checking.id}": 750.0, f"acct:{savings.id}": 700.0}
    assert january["total"] == 1450.0
    assert february["values"][f"acct:{checking.id}"] == 720.0
    assert february["total"] == 1420.0
    assert result["series"] == [
        {"key": f"acct:{checking.id}", "label": "Courant"},
        {"key": f"acct:{savings.id}", "label": "Livret"},
    ]


def test_account_opened_later_absent_before(session: Session):
    early = _account(session, "Early", opening_balance=10.0)
    late = _account(session, "Late", opening_balance=90.0, opening_date=date(2026, 3, 15))

    result = net_worth_series(session, date(2026, 1, 1), date(2026, 3, 31), "account")
    january, february, march = result["points"]
    assert january["values"] == {f"acct:{early.id}": 10.0}
    assert january["total"] == 10.0
    assert f"acct:{late.id}" not in february["values"]
    assert march["values"][f"acct:{late.id}"] == 90.0
    assert march["total"] == 100.0


def test_group_by_availability(session: Session):
    _account(session, "Courant", opening_balance=100.0, availability="daily")
    _account(session, "Livret", opening_balance=200.0, availability="immediate")
    _account(session, "Livret B", opening_balance=50.0, availability="immediate")
    _account(session, "PEL", opening_balance=300.0, availability="locked")
    _account(session, "PEA", opening_balance=400.0, availability="invested")
    _account(session, "Autre", opening_balance=5.0, availability=None)

    result = net_worth_series(session, date(2026, 1, 1), date(2026, 1, 31), "availability")
    assert result["points"][0]["values"] == {
        "avail:daily": 100.0,
        "avail:immediate": 250.0,
        "avail:locked": 300.0,
        "avail:invested": 400.0,
        "avail:none": 5.0,
    }
    assert result["points"][0]["total"] == 1055.0
    assert {s["key"]: s["label"] for s in result["series"]} == {
        "avail:daily": "Compte courant",
        "avail:immediate": "Épargne disponible",
        "avail:locked": "Épargne bloquée",
        "avail:invested": "Investissements",
        "avail:none": "Non renseigné",
    }
    assert [s["label"] for s in result["series"]] == sorted(s["label"] for s in result["series"])


def test_group_by_person(session: Session):
    person = Person(name="Alice")
    session.add(person)
    session.commit()
    session.refresh(person)
    _account(session, "A1", opening_balance=10.0, person_id=person.id)
    _account(session, "A2", opening_balance=20.0, person_id=person.id)
    _account(session, "Solo", opening_balance=5.0)

    result = net_worth_series(session, date(2026, 1, 1), date(2026, 1, 31), "person")
    assert result["points"][0]["values"] == {f"person:{person.id}": 30.0, "person:none": 5.0}
    assert {s["label"] for s in result["series"]} == {"Alice", "(sans personne)"}


def test_closed_account_counts_until_its_last_transaction(session: Session):
    closed = _account(session, "Closed", opening_balance=42.0, is_closed=True)
    _tx(session, closed, date(2025, 2, 10), 8.0)
    result = net_worth_series(session, date(2025, 1, 1), date(2025, 3, 31), "total")
    assert [p["total"] for p in result["points"]] == [42.0, 50.0, 0.0]


def test_closed_account_without_transactions_is_ignored(session: Session):
    _account(session, "Closed", opening_balance=42.0, is_closed=True)
    _account(session, "Open", opening_balance=10.0)
    result = net_worth_series(session, date(2026, 1, 1), date(2026, 1, 31), "total")
    assert result["points"][0]["total"] == 10.0


def test_total_equals_sum_of_accounts(session: Session):
    first = _account(session, "A", opening_balance=0.1)
    second = _account(session, "B", opening_balance=0.2)
    third = _account(session, "C", opening_balance=0.0)
    _tx(session, first, date(2026, 1, 5), 0.01)
    _tx(session, second, date(2026, 1, 6), 0.01)
    _tx(session, third, date(2026, 2, 6), 1.005)

    result = net_worth_series(session, date(2026, 1, 1), date(2026, 4, 30), "account")
    for point in result["points"]:
        assert point["total"] == pytest.approx(sum(point["values"].values()), abs=0.011)
    assert result["points"][0]["total"] == 0.32


def test_total_group_matches_other_groupings(session: Session):
    _account(session, "A", opening_balance=10.0, availability="daily")
    _account(session, "B", opening_balance=20.0)
    totals = net_worth_series(session, date(2026, 1, 1), date(2026, 2, 28), "total")
    by_account = net_worth_series(session, date(2026, 1, 1), date(2026, 2, 28), "account")
    assert [p["total"] for p in totals["points"]] == [p["total"] for p in by_account["points"]]


def test_service_rejects_reversed_dates(session: Session):
    with pytest.raises(ValidationError):
        net_worth_series(session, date(2026, 3, 1), date(2026, 1, 1), "total")


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_route_returns_series(client: TestClient, session: Session):
    _account(session, "A", opening_balance=12.345)
    response = client.get(
        "/reports/net-worth", params={"date_from": "2026-01-01", "date_to": "2026-01-31"}
    )
    assert response.status_code == 200
    assert response.json()["points"] == [
        {"date": "2026-01-31", "values": {"total": 12.35}, "total": 12.35}
    ]


def test_route_rejects_reversed_dates(client: TestClient):
    response = client.get(
        "/reports/net-worth", params={"date_from": "2026-03-01", "date_to": "2026-01-01"}
    )
    assert response.status_code == 422


def test_route_rejects_invalid_group_by_and_missing_dates(client: TestClient):
    bad_group = client.get(
        "/reports/net-worth",
        params={"date_from": "2026-01-01", "date_to": "2026-01-31", "group_by": "nope"},
    )
    assert bad_group.status_code == 422
    assert client.get("/reports/net-worth").status_code == 422


def test_closed_account_never_counts_in_the_current_month(session: Session):
    """Closed this month with a leftover: the present is the open accounts only, as in the Summary."""
    today = date.today()
    closed = _account(session, "Closed", opening_balance=42.0, is_closed=True)
    _tx(session, closed, today, -2.0)
    result = net_worth_series(session, today.replace(day=1), today, "total")
    assert result["points"][-1]["total"] == 0.0


def test_accounts_in_another_currency_are_left_out_and_named(session: Session):
    _account(session, "Courant", opening_balance=100.0)
    _account(session, "Broker", opening_balance=50.0, currency="USD")

    result = net_worth_series(session, date(2025, 3, 1), date(2025, 3, 31), "account")

    assert result["points"][-1]["total"] == 100.0
    assert [serie["label"] for serie in result["series"]] == ["Courant"]
    assert result["other_currencies"] == ["USD"]
