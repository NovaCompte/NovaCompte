"""Hostile or mistaken inputs sent to the MCP tools: nothing corrupt may be stored, nothing silently dropped."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend import database
from backend.main import app
from backend.models import Account, Category, Person, Transaction
from tests.test_mcp_tools_write import add, call, db, fails, make_account, make_category, ok  # noqa: F401


def transactions(session: Session) -> list[Transaction]:
    """Every stored transaction, read afresh."""
    session.expire_all()
    return list(session.exec(select(Transaction)).all())


# ---- Amounts that are not a number a balance can hold. ----


@pytest.mark.parametrize("value", ["inf", "-inf", "nan", 1e308])
def test_an_unusable_amount_is_refused_by_the_tools_and_the_api(db, value):
    """One infinite amount makes a balance infinite, which no screen can then encode (HTTP 500 everywhere)."""
    account = make_account(db)
    fails("create_transaction", {"account_id": account.id, "date": "2026-03-01", "amount": value, "payee": "a"})
    fails("create_account", {"name": "N", "type": "courant", "opening_date": "2026-01-01", "opening_balance": value})
    fails("update_account", {"account_id": account.id, "opening_balance": value})
    with TestClient(app) as client:
        body = {"account_id": account.id, "date": "2026-03-01", "amount": str(value), "payee": "a"}
        assert client.post("/transactions", json=body).status_code == 422

    db.expire_all()
    assert transactions(db) == []
    assert [a.opening_balance for a in db.exec(select(Account)).all()] == [0.0]


# ---- Ids that point at nothing. ----


def test_create_transaction_refuses_an_unknown_or_archived_category(db):
    """A category merged away keeps its id in Claude's context: the line must not point at nothing."""
    account = make_account(db)
    archived = make_category(db, "Vieux", is_archived=True)
    line = {"account_id": account.id, "date": "2026-03-01", "amount": -5, "payee": "a"}

    assert "introuvable" in fails("create_transaction", {**line, "category_id": 999})
    assert "archivée" in fails("create_transaction", {**line, "category_id": archived.id})
    assert transactions(db) == []


def test_api_refuses_to_store_an_unknown_category(db):
    """The REST create and edit routes apply the same existence check."""
    account = make_account(db)
    with TestClient(app) as client:
        body = {"account_id": account.id, "date": "2026-03-01", "amount": -5, "payee": "a"}
        assert client.post("/transactions", json={**body, "category_id": 999}).status_code == 422
        created = client.post("/transactions", json=body).json()
        edit = {"date": "2026-03-01", "amount": -5, "payee": "a", "category_id": 999}
        assert client.put(f"/transactions/{created['id']}", json=edit).status_code == 422

    assert [t.category_id for t in transactions(db)] == [None]


# ---- Parameters the tool does not know. ----


@pytest.mark.parametrize(
    "name, arguments, unknown",
    [
        ("update_account", {"account_id": 1, "closed": True}, "closed"),
        ("update_transaction", {"transaction_id": 1, "memo": "m", "category": 2}, "category"),
        ("run_pivot", {"params": {"account_id": 1}}, "params.account_id"),
        ("run_pivot", {"params": '{"account_id": 1}'}, "params.account_id"),
        (
            "propose_categories",
            {"suggestions": [{"transaction_id": 1, "category_id": 1, "why": "x"}]},
            "suggestions.0.why",
        ),
    ],
)
def test_an_unknown_parameter_is_refused_and_named(db, name, arguments, unknown):
    """Silently dropped, the parameter made Claude report a change never made or figures never filtered."""
    account = make_account(db)
    add(db, Transaction(account_id=account.id, date=date(2026, 3, 1), amount=-10, payee="X", raw_payee="X", normalized_payee="x"))

    message = fails(name, arguments)

    assert unknown in message
    db.expire_all()
    assert db.get(Account, account.id).is_closed is False
    assert transactions(db)[0].memo is None


# ---- Names. ----


def test_blank_names_are_refused(db):
    """A nameless account, person or category cannot be picked from any list."""
    for name, arguments in (
        ("create_account", {"name": "  ", "type": "courant", "opening_date": "2026-01-01"}),
        ("create_person", {"name": ""}),
        ("create_category", {"name": " ", "kind": "depense"}),
        ("create_loan", {"name": " ", "kind": "autre", "principal": 1000, "nominal_rate": 3,
                         "first_due_date": "2026-02-01", "term_months": 12}),
    ):
        assert "nom" in fails(name, arguments), name

    assert db.exec(select(Account)).all() == []
    assert db.exec(select(Person)).all() == []
    assert db.exec(select(Category)).all() == []


# ---- Errors Claude can act on. ----


def test_a_lock_during_a_call_is_explained(db, monkeypatch):
    monkeypatch.setattr(database, "engine", None)
    assert "verrouillé" in fails("list_accounts")


def test_unreadable_portfolio_numbers_are_explained(db):
    """Portfolio tools read numbers like the loan tools: a decimal comma works, garbage is named."""
    instrument = ok("create_security", {"name": "S"})
    message = fails("set_security_prices", {"date": "2026-01-02", "prices": [{"instrument_id": instrument["id"], "price": "abc"}]})
    assert "Nombre illisible" in message and "abc" in message

    ok("set_security_prices", {"date": "2026-01-02", "prices": [{"instrument_id": instrument["id"], "price": "33,77"}]})
    assert ok("list_security_prices", {"instrument_id": instrument["id"]})["result"][0]["price"] == 33.77


def test_a_malformed_loan_payment_link_is_explained(db):
    message = fails("link_loan_payments", {"loan_id": 1, "links": [{"transaction": 1}]})
    assert "transaction_id" in message or "links.0.transaction" in message
