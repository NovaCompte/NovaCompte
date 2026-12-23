from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Transaction
from backend.services.savings import available_savings


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'savings.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _account(
    session: Session,
    name: str,
    availability: str | None,
    opening_balance: float = 0.0,
    is_closed: bool = False,
    type: str = "epargne",
) -> Account:
    account = Account(
        name=name,
        type=type,
        opening_date=date(2026, 1, 1),
        opening_balance=opening_balance,
        availability=availability,
        is_closed=is_closed,
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _tx(session: Session, account: Account, amount: float) -> None:
    session.add(
        Transaction(
            account_id=account.id,
            date=date(2026, 2, 1),
            amount=amount,
            raw_payee="X",
            payee="X",
        )
    )
    session.commit()


def test_immediate_total_sums_open_immediate_accounts(session):
    livret_a = _account(session, "Livret A", "immediate", opening_balance=1000.0)
    ldd = _account(session, "LDD", "immediate", opening_balance=500.0)
    _tx(session, livret_a, 250.504)
    _tx(session, ldd, -100.0)

    result = available_savings(session)

    assert result["immediate"]["total"] == 1650.5
    balances = {a["name"]: a["balance"] for a in result["immediate"]["accounts"]}
    assert balances == {"Livret A": 1250.5, "LDD": 400.0}
    assert {a["id"] for a in result["immediate"]["accounts"]} == {livret_a.id, ldd.id}


def test_closed_account_excluded(session):
    _account(session, "Livret A", "immediate", opening_balance=100.0)
    _account(session, "Ancien", "immediate", opening_balance=900.0, is_closed=True)
    _account(session, "Ancien sans dispo", None, opening_balance=5.0, is_closed=True)

    result = available_savings(session)

    assert result["immediate"]["total"] == 100.0
    assert [a["name"] for a in result["immediate"]["accounts"]] == ["Livret A"]
    assert result["unspecified_accounts"] == []


def test_null_availability_listed_as_unspecified(session):
    account = _account(session, "Mystere", None, opening_balance=300.0, type="courant")

    result = available_savings(session)

    assert result["unspecified_accounts"] == [
        {"id": account.id, "name": "Mystere", "type": "courant"}
    ]
    for group in ("immediate", "locked", "invested", "daily"):
        assert result[group]["total"] == 0.0


def test_no_immediate_account_gives_zero_total(session):
    _account(session, "PEL", "locked", opening_balance=2000.0)

    result = available_savings(session)

    assert result["immediate"] == {"total": 0.0, "accounts": []}
    assert result["locked"]["total"] == 2000.0


def test_each_availability_goes_to_its_group(session):
    _account(session, "Courant", "daily", opening_balance=10.0)
    _account(session, "Livret", "immediate", opening_balance=20.0)
    _account(session, "PEL", "locked", opening_balance=30.0)
    _account(session, "PEA", "invested", opening_balance=40.0)

    result = available_savings(session)

    assert result["daily"]["total"] == 10.0
    assert result["immediate"]["total"] == 20.0
    assert result["locked"]["total"] == 30.0
    assert result["invested"]["total"] == 40.0
    assert result["unspecified_accounts"] == []
