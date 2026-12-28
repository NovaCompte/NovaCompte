from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Category, Transaction
from backend.services.errors import ValidationError
from backend.services.payees import list_payees, rename_payees, rename_preview


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    return engine


@pytest.fixture
def session(engine) -> Session:
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, name: str = "Compte") -> int:
    account = Account(name=name, type="courant", opening_balance=0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _category(session: Session, name: str, parent_id: int | None = None) -> int:
    category = Category(name=name, kind="depense", parent_id=parent_id)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category.id


def _tx(
    session: Session,
    account_id: int,
    payee: str,
    amount: float = -10.0,
    day: date = date(2024, 1, 5),
    category_id: int | None = None,
    raw_payee: str | None = None,
    normalized_payee: str | None = None,
) -> int:
    transaction = Transaction(
        account_id=account_id,
        date=day,
        amount=amount,
        raw_payee=raw_payee if raw_payee is not None else payee,
        payee=payee,
        normalized_payee=normalized_payee,
        category_id=category_id,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction.id


def test_list_groups_by_payee_with_top_category(session: Session):
    first = _account(session, "A")
    second = _account(session, "B")
    food = _category(session, "Alimentation")
    market = _category(session, "Courses", parent_id=food)
    other = _category(session, "Loisirs")
    _tx(session, first, "Carrefour", -10.0, date(2024, 1, 5), market)
    _tx(session, first, "Carrefour", -20.5, date(2024, 3, 9), market)
    _tx(session, second, "Carrefour", -5.0, date(2024, 2, 1), other)
    _tx(session, first, "Carrefour", -1.0, date(2024, 2, 2), None)
    _tx(session, first, "Netflix", -12.0, date(2024, 1, 1), None)

    rows = list_payees(session)

    assert [row["payee"] for row in rows] == ["Carrefour", "Netflix"]
    carrefour = rows[0]
    assert carrefour["count"] == 4
    assert carrefour["total"] == -36.5
    assert carrefour["last_date"] == "2024-03-09"
    assert carrefour["accounts"] == 2
    assert carrefour["top_category_path"] == "Alimentation > Courses"
    assert rows[1]["top_category_path"] is None
    assert rows[1]["accounts"] == 1


def test_list_filter_ignores_accents(session: Session):
    account_id = _account(session)
    _tx(session, account_id, "Café de la Gare")
    _tx(session, account_id, "Boulangerie")

    assert [row["payee"] for row in list_payees(session, q="CAFE")] == ["Café de la Gare"]
    assert [row["payee"] for row in list_payees(session, q="gare")] == ["Café de la Gare"]
    assert list_payees(session, q="zzz") == []


def test_list_sort_and_limit(session: Session):
    account_id = _account(session)
    _tx(session, account_id, "B")
    _tx(session, account_id, "A")
    _tx(session, account_id, "C")
    _tx(session, account_id, "C")

    assert [row["payee"] for row in list_payees(session)] == ["C", "A", "B"]
    assert [row["payee"] for row in list_payees(session, limit=2)] == ["C", "A"]


def test_rename_merges_groups(session: Session):
    account_id = _account(session)
    _tx(session, account_id, "CARREFOUR PARIS")
    _tx(session, account_id, "Carrefour Lyon")
    _tx(session, account_id, "Netflix")

    result = rename_payees(session, ["CARREFOUR PARIS", "Carrefour Lyon", "CARREFOUR PARIS"], " Carrefour ")

    assert result == {"updated": 2}
    session.expire_all()
    payees = sorted(t.payee for t in session.exec(select(Transaction)).all())
    assert payees == ["Carrefour", "Carrefour", "Netflix"]
    rows = list_payees(session)
    assert rows[0] == {**rows[0], "payee": "Carrefour", "count": 2}


def test_rename_keeps_raw_and_normalized_payee(session: Session):
    account_id = _account(session)
    tx_id = _tx(
        session, account_id, "Old", raw_payee="CB OLD 1234", normalized_payee="old"
    )

    rename_payees(session, ["Old"], "New")

    session.expire_all()
    transaction = session.get(Transaction, tx_id)
    assert transaction.payee == "New"
    assert transaction.raw_payee == "CB OLD 1234"
    assert transaction.normalized_payee == "old"


def test_rename_blank_target_422(session: Session):
    account_id = _account(session)
    _tx(session, account_id, "Old")

    with pytest.raises(ValidationError) as excinfo:
        rename_payees(session, ["Old"], "   ")
    assert excinfo.value.status_code == 422
    assert excinfo.value.message == "New payee name is required"
    assert excinfo.value.message_fr == "Le nouveau nom du bénéficiaire est obligatoire."

    with pytest.raises(ValidationError) as excinfo:
        rename_payees(session, [], "New")
    assert excinfo.value.message == "At least one payee is required"
    assert excinfo.value.message_fr == "Au moins un bénéficiaire est requis."

    with pytest.raises(ValidationError):
        rename_preview(session, [])


def test_rename_into_existing_name_merges(session: Session):
    account_id = _account(session)
    _tx(session, account_id, "Netflix")
    _tx(session, account_id, "NETFLIX.COM")
    _tx(session, account_id, "NETFLIX.COM")

    result = rename_payees(session, ["NETFLIX.COM", "Netflix"], "Netflix")

    # The transactions already named "Netflix" are untouched.
    assert result == {"updated": 2}
    rows = list_payees(session)
    assert [(row["payee"], row["count"]) for row in rows] == [("Netflix", 3)]


def test_rename_sets_updated_at_only_on_changed_rows(session: Session):
    account_id = _account(session)
    same = _tx(session, account_id, "Same")
    changed = _tx(session, account_id, "Old")
    before_same = session.get(Transaction, same).updated_at
    before_changed = session.get(Transaction, changed).updated_at

    rename_payees(session, ["Same", "Old"], "Same")

    session.expire_all()
    assert session.get(Transaction, same).updated_at == before_same
    assert session.get(Transaction, changed).updated_at > before_changed


def test_rename_preview_count(session: Session):
    account_id = _account(session)
    _tx(session, account_id, "A")
    _tx(session, account_id, "A")
    _tx(session, account_id, "B")
    _tx(session, account_id, "C")

    assert rename_preview(session, ["A", "B", "A"]) == {"transactions": 3}
    assert rename_preview(session, ["Nope"]) == {"transactions": 0}


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_routes_roundtrip(client: TestClient, session: Session):
    account_id = _account(session)
    _tx(session, account_id, "Café Un")
    _tx(session, account_id, "Cafe Deux")

    listed = client.get("/payees", params={"q": "cafe", "limit": 10})
    assert listed.status_code == 200
    assert {row["payee"] for row in listed.json()} == {"Café Un", "Cafe Deux"}

    preview = client.post("/payees/rename-preview", json={"from_names": ["Café Un", "Cafe Deux"]})
    assert preview.status_code == 200
    assert preview.json() == {"transactions": 2}

    renamed = client.post(
        "/payees/rename", json={"from_names": ["Café Un", "Cafe Deux"], "to_name": "Cafe"}
    )
    assert renamed.status_code == 200
    assert renamed.json() == {"updated": 2}

    blank = client.post("/payees/rename", json={"from_names": ["Cafe"], "to_name": " "})
    assert blank.status_code == 422
    assert blank.json() == {"detail": "New payee name is required", "detail_fr": "Le nouveau nom du bénéficiaire est obligatoire."}

    assert client.get("/payees", params={"limit": 0}).status_code == 422
