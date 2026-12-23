"""MCP tools of the loans (Credits tab): thin wrappers over loans_service."""

from datetime import date

import pytest
from sqlmodel import Session

import backend.database as db_module
from backend.mcp.tools import READ, TOOL_KINDS, WRITE
from backend.models import Loan, Transaction
from tests.test_mcp_tools_write import add, fails, make_account, ok, reload

LOAN_TOOLS = {
    "list_loans": READ,
    "get_loan": READ,
    "propose_loan_payments": READ,
    "search_loan_payment": READ,
    "create_loan": WRITE,
    "update_loan": WRITE,
    "set_loan_schedule": WRITE,
    "link_loan_payments": WRITE,
    "unlink_loan_payment": WRITE,
    "recalibrate_loan": WRITE,
}

TESLA = {"name": "Credit Tesla", "kind": "vehicule", "principal": "17000", "nominal_rate": "4.6",
         "first_due_date": "2023-11-03", "term_months": 48}


@pytest.fixture
def db():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        yield session


def row(day: str, payment, principal, interest, remaining, insurance=0):
    return {"due_date": day, "payment": payment, "principal": principal, "interest": interest,
            "insurance": insurance, "remaining": remaining}


def test_every_loan_tool_is_registered_with_its_kind():
    for name, kind in LOAN_TOOLS.items():
        assert TOOL_KINDS[name] == kind


def test_create_loan_accepts_text_numbers_and_returns_the_status(db):
    result = ok("create_loan", TESLA)
    assert result["loan"]["installment"] == 388.43
    assert result["status"]["name"] == "Credit Tesla"
    assert len(result["installments"]) == 48


def test_an_absurd_number_is_a_french_message(db):
    message = fails("create_loan", {**TESLA, "principal": "1e30"})
    assert "trop grand" in message and "Traceback" not in message
    assert "Nombre illisible" in fails("create_loan", {**TESLA, "principal": "abc"})


def test_list_and_get_loan(db):
    loan_id = ok("create_loan", TESLA)["loan"]["id"]
    listed = ok("list_loans")["result"]
    assert [item["loan_id"] for item in listed] == [loan_id]
    short = ok("get_loan", {"loan_id": loan_id})
    assert 0 < len(short["installments"]) <= 6
    assert short["status"]["loan_id"] == loan_id
    assert len(ok("get_loan", {"loan_id": loan_id, "include_installments": True})["installments"]) == 48
    assert "introuvable" in fails("get_loan", {"loan_id": 999})


def test_update_loan_changes_the_rate_and_the_installment(db):
    loan_id = ok("create_loan", TESLA)["loan"]["id"]
    result = ok("update_loan", {"loan_id": loan_id, "nominal_rate": "0"})
    assert result["loan"]["installment"] == 354.17


def test_set_loan_schedule_refuses_a_bad_line(db):
    loan_id = ok("create_loan", TESLA)["loan"]["id"]
    bad = [row("2023-11-03", "100", "90", "10", "910"), row("2023-12-03", "100", "95", "10", "815")]
    assert "ligne 2" in fails("set_loan_schedule", {"loan_id": loan_id, "rows": bad})


def test_set_loan_schedule_follows_the_bank(db):
    loan_id = ok("create_loan", TESLA)["loan"]["id"]
    good = [row("2023-11-03", "100", "90", "10", "910"), row("2023-12-03", "100", "91", "9", "819")]
    result = ok("set_loan_schedule", {"loan_id": loan_id, "rows": good})
    assert result["loan"]["schedule_source"] == "banque"
    assert len(result["installments"]) == 2


def test_link_then_list_shows_the_lower_debt(db):
    bank = make_account(db, "Courant")
    loan_id = ok("create_loan", {**TESLA, "paying_account_id": bank.id})["loan"]["id"]
    due = ok("propose_loan_payments", {"loan_id": loan_id})["current"]
    assert due and due[0]["installment_number"] == 1
    debit = add(db, Transaction(account_id=bank.id, date=date(2023, 11, 3), amount=-388.43,
                                payee="Prelevement Tesla", raw_payee="Prelevement Tesla"))
    credit_id = ok("list_loans")["result"][0]["account_id"]

    def credit_balance() -> float:
        """Balance of the loan's credit account, as Claude reads it."""
        return next(a["balance"] for a in ok("list_accounts")["result"] if a["id"] == credit_id)

    before = credit_balance()
    proposed = ok("propose_loan_payments", {"loan_id": loan_id})["current"]
    assert debit.id in [c["transaction_id"] for c in proposed[0]["candidates"]]
    linked = ok("link_loan_payments", {"loan_id": loan_id, "transaction_ids": [debit.id]})
    assert linked["linked"] == 1
    assert reload(db, Transaction, debit.id).is_transfer
    # The debt drops by exactly the payment (the schedule's remaining capital does not move).
    assert credit_balance() == round(before + 388.43, 2)
    ok("unlink_loan_payment", {"loan_id": loan_id, "transaction_id": debit.id})
    assert not reload(db, Transaction, debit.id).is_transfer


def test_recalibrate_loan_writes_the_gap(db):
    loan_id = ok("create_loan", TESLA)["loan"]["id"]
    result = ok("recalibrate_loan", {"loan_id": loan_id, "date": "2024-01-10", "remaining": "15000"})
    assert "difference" in result
    assert reload(db, Loan, loan_id) is not None
    assert "futur" in fails("recalibrate_loan", {"loan_id": loan_id, "date": "2999-01-01", "remaining": "1"})


def test_link_loan_payments_describes_the_closed_account_refusal():
    """M9: Claude is told a closed loan refuses any payment."""
    import asyncio

    from backend.mcp.server import mcp_server
    listed = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}
    assert "clos" in listed["link_loan_payments"].description


def test_explicit_links_outside_and_search(db):
    bank = make_account(db, "Courant")
    loan_id = ok("create_loan", {**TESLA, "paying_account_id": bank.id})["loan"]["id"]
    late = add(db, Transaction(account_id=bank.id, date=date(2023, 12, 1), amount=-388.43,
                               payee="Prelevement Tesla", raw_payee="Prelevement Tesla"))
    found = ok("search_loan_payment", {"loan_id": loan_id, "installment_number": 1, "days": 45})["result"]
    assert late.id in [c["transaction_id"] for c in found]
    linked = ok("link_loan_payments", {"loan_id": loan_id, "links": [{"transaction_id": late.id, "installment_number": 1}],
                                       "outside": [2]})
    assert (linked["linked"], linked["outside"]) == (1, 1)
    statuses = {i["installment_number"]: i["status"] for i in ok("propose_loan_payments", {"loan_id": loan_id})["current"]}
    assert (statuses[1], statuses[2]) == ("linked", "outside")
    assert ok("link_loan_payments", {"loan_id": loan_id, "unfound": [3]})["unfound"] == 1
    statuses = {i["installment_number"]: i["status"] for i in ok("propose_loan_payments", {"loan_id": loan_id})["current"]}
    assert statuses[3] == "unfound"
    fails("link_loan_payments", {"loan_id": loan_id})


def test_update_loan_clears_the_optional_fields_it_is_told_to(db):
    """null means "not given", so emptying a field needs clear (I-212), as in update_rule."""
    created = ok("create_loan", {**TESLA, "apr": "5", "institution": "Banque", "notes": "n"})
    loan_id = created["loan"]["id"]

    updated = ok("update_loan", {"loan_id": loan_id, "clear": ["apr", "notes", "institution"]})

    assert updated["loan"]["apr"] is None and updated["loan"]["notes"] is None
    listed = ok("list_accounts")["result"]
    assert [a["institution"] for a in listed if a["id"] == updated["loan"]["account_id"]] == [None]


def test_update_loan_refuses_to_clear_and_set_the_same_field(db):
    loan_id = ok("create_loan", TESLA)["loan"]["id"]
    assert "apr" in fails("update_loan", {"loan_id": loan_id, "apr": "5", "clear": ["apr"]})
