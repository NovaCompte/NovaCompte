"""Deferred debit card through the REST routes, as the application uses them: OFX statement of a
card, transfer chosen in the import preview, rule applied to the past, reports and net worth.

The numbers are the ones of the user guide: 42.50 + 60.00 spent in November, 102.50 debited on
4 December. The purchases must count once, in expenses as in the net worth.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app

PURCHASES = [("20261112", "-42.50", "RESTAURANT", "A1"), ("20261118", "-60.00", "STATION", "A2")]
SETTLEMENT = ("20261130", "102.50", "REGLEMENT", "A3")
DEBIT = ("20261204", "-102.50", "PRLV CARTE DIFFEREE", "B1")


@pytest.fixture
def client(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def accounts(client: TestClient) -> dict[str, int]:
    """Ids of the current account and of the card, both opened on 1 November 2026."""
    ids = {}
    for name, kind in (("Courant", "courant"), ("Carte", "carte")):
        response = client.post("/accounts", json={
            "name": name, "type": kind, "currency": "EUR", "opening_balance": 0.0, "opening_date": "2026-11-01",
        })
        assert response.status_code == 201, response.text
        ids[name] = response.json()["id"]
    return ids


def _ofx(*records: tuple[str, str, str, str], card: bool = False) -> bytes:
    """An OFX statement of (yyyymmdd, amount, name, fitid) lines, in the card form when card is True."""
    message, response, statement, source = (
        ("CREDITCARDMSGSRSV1", "CCSTMTTRNRS", "CCSTMTRS", "CCACCTFROM") if card
        else ("BANKMSGSRSV1", "STMTTRNRS", "STMTRS", "BANKACCTFROM")
    )
    body = "".join(
        f"<STMTTRN><TRNTYPE>OTHER<DTPOSTED>{day}<TRNAMT>{amount}<FITID>{fitid}<NAME>{name}</STMTTRN>"
        for day, amount, name, fitid in records
    )
    return (
        f"OFXHEADER:100\nDATA:OFXSGML\n\n<OFX><{message}><{response}><{statement}><CURDEF>EUR"
        f"<{source}><ACCTID>4970XXXX1234</{source}><BANKTRANLIST>{body}</BANKTRANLIST>"
        f"</{statement}></{response}></{message}></OFX>"
    ).encode("latin-1")


def _import(client: TestClient, account_id: int, raw: bytes, edits: list[dict] | None = None) -> dict:
    """Analyze then commit a statement; return the summary of the commit."""
    analyzed = client.post("/imports/analyze", data={"account_id": str(account_id)},
                           files={"file": ("releve.ofx", raw, "application/octet-stream")})
    assert analyzed.status_code == 200, analyzed.text
    committed = client.post("/imports/commit", json={"token": analyzed.json()["token"], "edits": edits or []})
    assert committed.status_code == 200, committed.text
    return committed.json()["summary"]


def _operations(client: TestClient, account_id: int) -> list[dict]:
    """Operations of an account."""
    return client.get(f"/accounts/{account_id}/transactions").json()


def _balance(client: TestClient, account_id: int) -> float:
    """Sum of the operations of an account, to the cent."""
    return round(sum(item["amount"] for item in _operations(client, account_id)), 2)


def _make_rule(client: TestClient, accounts: dict[str, int]) -> int:
    """The rule of the guide, limited to the current account; return its id."""
    response = client.post("/rules", json={
        "field": "payee", "match_type": "contient", "pattern": "CARTE DIFFEREE",
        "transfer_account_id": accounts["Carte"], "scope_account_id": accounts["Courant"],
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.mark.parametrize("card_first", [True, False])
@pytest.mark.parametrize("statement_shows_settlement", [True, False])
def test_ofx_statements_settle_the_card_in_any_order(client, accounts, card_first, statement_shows_settlement):
    _make_rule(client, accounts)
    lines = [*PURCHASES, *([SETTLEMENT] if statement_shows_settlement else [])]
    statements = [(accounts["Carte"], _ofx(*lines, card=True)), (accounts["Courant"], _ofx(DEBIT))]
    for account_id, raw in statements if card_first else reversed(statements):
        _import(client, account_id, raw)

    card = _operations(client, accounts["Carte"])
    assert len(card) == 3
    assert _balance(client, accounts["Carte"]) == 0.0
    assert [item["transfer_state"] for item in card if item["amount"] > 0] == ["linked"]
    assert _operations(client, accounts["Courant"])[0]["transfer_state"] == "linked"

    # The same statements again: nothing new, the settlement included.
    for account_id, raw in statements:
        assert _import(client, account_id, raw)["new"] == 0
    assert _balance(client, accounts["Carte"]) == 0.0


def test_transfer_to_the_card_chosen_in_the_preview(client, accounts):
    _import(client, accounts["Carte"], _ofx(*PURCHASES, card=True))
    _import(client, accounts["Courant"], _ofx(DEBIT), [{"position": 0, "transfer_account_id": accounts["Carte"]}])

    assert _balance(client, accounts["Carte"]) == 0.0


@pytest.mark.parametrize("route", ["one rule", "every rule"])
def test_a_rule_applied_to_the_past_settles_the_card(client, accounts, route):
    _import(client, accounts["Carte"], _ofx(*PURCHASES, card=True))
    _import(client, accounts["Courant"], _ofx(DEBIT))
    assert _balance(client, accounts["Carte"]) == -102.5

    rule_id = _make_rule(client, accounts)
    path = f"/rules/{rule_id}/apply" if route == "one rule" else "/rules/apply"
    for _ in range(2):  # applying twice must not settle twice
        assert client.post(path).status_code == 200

    assert _balance(client, accounts["Carte"]) == 0.0
    assert len(_operations(client, accounts["Carte"])) == 3


def test_purchases_count_once_in_expenses_and_in_the_net_worth(client, accounts):
    _make_rule(client, accounts)
    _import(client, accounts["Carte"], _ofx(*PURCHASES, card=True))
    _import(client, accounts["Courant"], _ofx(DEBIT))

    period = {"date_from": "2026-11-01", "date_to": "2026-12-31"}
    report = client.post("/reports/run", json={"period": "custom", "group_by": "category", **period})
    assert report.status_code == 200, report.text
    assert report.json()["total"] == -102.5

    months = client.get("/reports/net-worth", params=period)
    assert months.status_code == 200, months.text
    # Already down at the end of November, before the debit, and unchanged by the debit.
    assert [point["total"] for point in months.json()["points"]] == [-102.5, -102.5]


def test_a_transfer_left_pending_is_linked_by_the_statement_of_the_card(client, accounts):
    """A debit older than the opening date waits, then takes the settlement of the statement."""
    client.post("/transactions", json={
        "account_id": accounts["Courant"], "date": "2026-10-31", "amount": -80.0, "payee": "PRLV CARTE DIFFEREE",
    })
    debit = _operations(client, accounts["Courant"])[0]
    assigned = client.post("/transfers/assign", json={
        "transaction_id": debit["id"], "target_account_id": accounts["Carte"],
    })
    assert assigned.json()["state"] == "pending"

    _import(client, accounts["Carte"], _ofx(("20261110", "80.00", "REGLEMENT", "A9"), card=True))

    assert _operations(client, accounts["Courant"])[0]["transfer_state"] == "linked"
    assert len(_operations(client, accounts["Carte"])) == 1


def test_undoing_the_transfer_then_choosing_it_again_does_not_settle_twice(client, accounts):
    _make_rule(client, accounts)
    _import(client, accounts["Courant"], _ofx(DEBIT))
    debit = _operations(client, accounts["Courant"])[0]

    assert client.post("/transfers/unlink", json={"transaction_id": debit["id"]}).status_code == 200
    again = client.post("/transfers/assign", json={
        "transaction_id": debit["id"], "target_account_id": accounts["Carte"],
    })

    assert again.json()["state"] == "linked"
    assert len(_operations(client, accounts["Carte"])) == 1
