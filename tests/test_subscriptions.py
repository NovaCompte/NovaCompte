"""Abonnements tab: decisions, cost and alerts, through the service, the routes and the MCP tools."""

import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import backend.database as db_module
from backend.main import app
from backend.mcp.server import mcp_server
from backend.models import Account, Category, Subscription, Transaction
from backend.services import subscriptions_service as service
from backend.services.errors import NotFoundError, ValidationError
from backend.services.recurring import RHYTHMS, add_period

TODAY = date(2026, 7, 10)


@pytest.fixture
def session():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        session.add(Account(id=1, name="Courant", type="courant", opening_date=date(2020, 1, 1)))
        session.add(Account(id=2, name="Commun", type="courant", opening_date=date(2020, 1, 1), tracked_separately=True))
        session.add(Category(id=1, name="Maison", kind="depense"))
        session.add(Category(id=2, name="Assurance habitation", kind="depense", parent_id=1))
        session.commit()
        yield session


def add(session, payee, amounts, start=date(2026, 1, 5), rhythm="monthly", account=1, **fields):
    """Expenses at a regular pace; returns them."""
    rows = [
        Transaction(account_id=account, date=add_period(start, RHYTHMS[rhythm], step), amount=-amount, raw_payee=payee, payee=payee, **fields)
        for step, amount in enumerate(amounts)
    ]
    session.add_all(rows)
    session.commit()
    return rows


def fresh(session, day=TODAY):
    """An operation that proves the account is up to date."""
    add(session, "BOULANGERIE", [1.23], day)


def view(session, **options):
    return service.overview(session, today=options.pop("today", TODAY), **options)


def follow(session, proposed, **more):
    """Follow the proposal of this name; returns its id."""
    proposal = next(item for item in view(session)["proposals"] if item["name"] == proposed)
    return service.decide(session, [{"status": "active", **{k: proposal[k] for k in ("key", "amount", "rhythm", "kind")}, **more}])[0]


def test_a_proposal_then_followed_then_forgotten(session):
    add(session, "PRLV SEPA NETFLIX.COM", [13.49] * 7)
    data = view(session)
    assert data["items"] == [] and data["totals"] == [] and data["alerts"] == []
    (proposal,) = data["proposals"]
    assert (proposal["id"], proposal["name"], proposal["kind"], proposal["yearly"], proposal["monthly"]) == (None, "Netflix", "subscription", 161.88, 13.49)
    assert (proposal["last_date"], proposal["next_date"], proposal["state"]) == (date(2026, 7, 5), date(2026, 8, 5), "ok")

    number = follow(session, "Netflix")
    data = view(session)
    assert data["proposals"] == [] and data["items"][0]["id"] == number and data["items"][0]["count"] == 7
    assert data["totals"] == [{"currency": "EUR", "count": 1, "yearly": 161.88, "monthly": 13.49, "by_kind": {"subscription": 161.88}}]

    service.forget(session, number)
    assert len(view(session)["proposals"]) == 1 and session.exec(select(Transaction)).all()


def test_a_name_and_a_note_of_the_user_are_kept_with_the_account_that_pays(session):
    session.add(Account(id=3, name="Joint", type="courant", opening_date=date(2020, 1, 1)))
    session.commit()
    add(session, "PRLV SEPA XYZ 4412 SERVICES", [9.9] * 4)
    add(session, "PRLV SEPA XYZ 4412 SERVICES", [9.9] * 3, date(2026, 5, 5), account=3)
    (proposal,) = view(session)["proposals"]
    assert proposal["renamed"] is False and proposal["accounts"] == ["Joint", "Courant"]
    follow(session, proposal["name"], name="Alarme de la maison", note="contrat de Lou")
    (item,) = view(session)["items"]
    assert (item["name"], item["renamed"], item["note"], item["accounts"]) == ("Alarme de la maison", True, "contrat de Lou", ["Joint", "Courant"])
    # The next payment is still recognized under the user's name.
    add(session, "PRLV SEPA XYZ 4412 SERVICES", [9.9], date(2026, 8, 5), account=3)
    (item,) = view(session, today=date(2026, 8, 6))["items"]
    assert (item["name"], item["count"]) == ("Alarme de la maison", 8)


def test_a_dismissed_payment_does_not_come_back_even_after_an_increase(session):
    add(session, "CANTINE MIDI", [50.0] * 5)
    follow(session, "Cantine Midi", status="dismissed")
    add(session, "CANTINE MIDI", [55.0] * 2, date(2026, 6, 5))
    data = view(session)
    assert data["proposals"] == [] and [item["amount"] for item in data["dismissed"]] == [55.0]


def test_an_increase_is_an_alert_until_it_is_seen(session):
    add(session, "NETFLIX", [11.99] * 6 + [13.49])
    number = follow(session, "Netflix")
    (alert,) = view(session)["alerts"]
    assert (alert["type"], alert["before"], alert["after"], alert["subscription_id"]) == ("increase", 11.99, 13.49, number)
    service.update(session, number, {"seen": True}, today=TODAY)
    data = view(session)
    assert data["alerts"] == [] and data["items"][0]["changes"][0]["after"] == 13.49


def test_a_missing_payment_waits_for_a_recent_statement(session):
    add(session, "NETFLIX", [13.49] * 5)  # last one on 05/05, next expected on 05/06
    follow(session, "Netflix")
    assert view(session)["alerts"] == [], "the statement of June is not imported: nothing can be said"
    fresh(session, date(2026, 6, 20))
    (alert,) = view(session)["alerts"]
    assert (alert["type"], alert["date"]) == ("missing", date(2026, 6, 5))
    fresh(session, date(2026, 9, 1))
    item = view(session, today=date(2026, 9, 2))["items"][0]
    assert item["state"] == "stopped" and item["next_date"] is None
    assert view(session, today=date(2026, 9, 2))["totals"] == []


def test_a_payment_after_the_cancellation_is_an_alert(session):
    add(session, "SALLE DE SPORT", [30.0] * 7)
    number = follow(session, "Salle Sport")
    service.update(session, number, {"status": "ended", "ended_on": date(2026, 7, 5)}, today=TODAY)
    data = view(session)
    assert data["items"] == [] and data["totals"] == [] and data["alerts"] == [] and data["ended"][0]["state"] == "ended"
    add(session, "SALLE DE SPORT", [30.0], date(2026, 8, 5))
    (alert,) = view(session, today=date(2026, 8, 6))["alerts"]
    assert (alert["type"], alert["date"], alert["amount"]) == ("after_end", date(2026, 8, 5), 30.0)
    service.update(session, number, {"status": "active"}, today=TODAY)
    assert session.get(Subscription, number).ended_on is None


def test_a_payment_can_be_followed_by_hand_after_one_operation(session):
    (row,) = add(session, "DOMAINE INTERNET 2026", [14.4], date(2026, 3, 1))
    number = service.decide(session, [{"transaction_id": row.id, "rhythm": "yearly", "status": "active", "name": "Nom de domaine"}])[0]
    item = view(session)["items"][0]
    assert (item["id"], item["name"], item["yearly"], item["next_date"]) == (number, "Nom de domaine", 14.4, date(2027, 3, 1))
    session.delete(row)
    session.commit()
    item = view(session)["items"][0]
    assert (item["state"], item["count"], item["amount"]) == ("unknown", 0, 14.4)


def test_two_subscriptions_of_one_merchant_keep_their_own_payments(session):
    add(session, "APPLE BILL", [2.99] * 7)
    add(session, "APPLE BILL", [9.99] * 7, date(2026, 1, 7))
    for proposal in view(session)["proposals"]:
        service.decide(session, [{"key": proposal["key"], "amount": proposal["amount"], "rhythm": "monthly", "status": "active", "name": f"Apple {proposal['amount']}"}])
    add(session, "APPLE BILL", [10.99], date(2026, 8, 7))
    items = {item["name"]: item["amount"] for item in view(session, today=date(2026, 8, 8))["items"]}
    assert items == {"Apple 9.99": 10.99, "Apple 2.99": 2.99}


def test_transfers_loan_lines_income_and_separate_accounts_are_left_out(session):
    add(session, "VIR LIVRET", [100.0] * 7, is_transfer=True)
    add(session, "INTERETS PRET", [12.0] * 7, loan_part="interest")
    add(session, "SALAIRE", [-2000.0] * 7)
    add(session, "CANAL", [25.0] * 7, account=2)
    assert view(session)["proposals"] == [] and view(session)["has_separate"] is True
    assert [item["name"] for item in view(session, include_separate=True)["proposals"]] == ["Canal"]


def test_kind_comes_from_the_label_or_the_category(session):
    add(session, "MAAF", [40.0] * 7)
    add(session, "DUPONT CONSEIL", [30.0] * 7, category_id=2)
    add(session, "EDF CLIENTS", [80, 95, 70, 88, 91, 84, 79])
    add(session, "SPOTIFY", [10.99] * 7)
    kinds = {item["name"]: item["kind"] for item in view(session)["proposals"]}
    assert kinds == {"MAAF": "insurance", "Dupont Conseil": "insurance", "EDF Clients": "bill", "Spotify": "subscription"}
    assert next(item for item in view(session)["proposals"] if item["name"] == "Dupont Conseil")["category"] == "Maison > Assurance habitation"


def test_the_user_adds_kinds_and_a_loan_is_recognized(session):
    add(session, "PRLV PRET IMMO BANQUE AZUR", [850.0] * 7)
    add(session, "CROIX BLEUE", [15.0] * 7)
    add(session, "SPOTIFY", [10.99] * 7)
    kinds = {item["name"]: item["kind"] for item in view(session)["proposals"]}
    assert kinds["Croix Bleue"] == "subscription" and [name for name, kind in kinds.items() if kind == "loan"] == ["Pret Immo Banque Azur"]
    first, second = follow(session, "Croix Bleue", kind="  Dons "), follow(session, "Spotify", kind="dons")
    data = view(session)
    assert data["kinds"] == ["subscription", "bill", "insurance", "loan", "Dons", "other"]
    assert data["totals"][0]["by_kind"] == {"Dons": 311.88}, "one spelling only"
    service.update(session, first, {"kind": "Prêt"})
    service.update(session, second, {"kind": "abonnement"})
    assert {item["id"]: item["kind"] for item in view(session)["items"]} == {first: "loan", second: "subscription"}
    assert "Dons" not in view(session)["kinds"]
    for bad in ("  ", "x" * 41, None):
        with pytest.raises(ValidationError):
            service.update(session, first, {"kind": bad})


def test_a_bill_shows_its_change_over_a_year(session):
    add(session, "EDF CLIENTS", [80 + step % 3 for step in range(12)] + [100 + step % 3 for step in range(12)], date(2024, 8, 5))
    (item,) = view(session)["proposals"]
    assert item["steady"] is False and 24 < item["evolution"] < 26


def test_deciding_twice_changes_the_decision_and_errors_write_nothing(session):
    add(session, "NETFLIX", [13.49] * 5)
    first = follow(session, "Netflix")
    again = service.decide(session, [{"key": "NETFLIX", "amount": 13.49, "rhythm": "monthly", "status": "dismissed"}])
    assert again == [first] and len(session.exec(select(Subscription)).all()) == 1

    good = {"key": "A B", "amount": 5, "rhythm": "monthly", "status": "active"}
    income = add(session, "SALAIRE", [-10.0])[0]
    for bad, error in (({**good, "key": None}, ValidationError), ({"transaction_id": 999, "rhythm": "monthly", "status": "active"}, NotFoundError),
                       ({"transaction_id": income.id, "rhythm": "monthly", "status": "active"}, ValidationError), ({**good, "rhythm": "daily"}, ValidationError)):
        with pytest.raises(error):
            service.decide(session, [good, bad])
    assert len(session.exec(select(Subscription)).all()) == 1
    with pytest.raises(NotFoundError):
        service.update(session, 99, {})
    with pytest.raises(ValidationError):
        service.update(session, first, {"name": "  "})


def test_dashboard_says_nothing_before_the_first_decision(session):
    add(session, "NETFLIX", [13.49] * 7)
    add(session, "SPOTIFY", [10.99] * 7)
    assert service.dashboard_alerts(session, TODAY) == {"alerts": [], "proposals": 0}
    follow(session, "Netflix")
    assert service.dashboard_alerts(session, TODAY) == {"alerts": [], "proposals": 1}


# ---- Routes ----


def test_routes(session):
    add(session, "NETFLIX", [13.49] * 5, start=add_period(date.today().replace(day=1), RHYTHMS["monthly"], -4))
    client = TestClient(app)
    proposal = client.get("/subscriptions").json()["proposals"][0]
    body = {"decisions": [{"key": proposal["key"], "amount": proposal["amount"], "rhythm": proposal["rhythm"], "status": "active"}]}
    data = client.post("/subscriptions", json=body).json()
    number = data["items"][0]["id"]
    assert data["proposals"] == [] and client.get("/subscriptions/alerts").json() == {"alerts": [], "proposals": 0}

    data = client.patch(f"/subscriptions/{number}", json={"name": "Films", "kind": "other", "note": "compte de Lou"}).json()
    assert (data["items"][0]["name"], data["items"][0]["kind"], data["items"][0]["note"]) == ("Films", "other", "compte de Lou")
    assert client.patch(f"/subscriptions/{number}", json={"status": "ended"}).json()["ended"][0]["ended_on"] == date.today().isoformat()
    assert client.delete(f"/subscriptions/{number}").json()["proposals"][0]["name"] == "Netflix"

    assert client.patch("/subscriptions/99", json={"name": "x"}).status_code == 404
    assert client.patch(f"/subscriptions/{number}", json={"rhythm": "faux"}).status_code == 422
    assert client.post("/subscriptions", json={"decisions": []}).status_code == 422


# ---- MCP ----


def call(name, arguments=None):
    from mcp import Client

    async def run():
        async with Client(mcp_server) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def test_mcp_tools_read_follow_and_update(session):
    add(session, "NETFLIX", [13.49] * 9, start=add_period(date.today().replace(day=1), RHYTHMS["monthly"], -8))
    data = call("list_subscriptions").structured_content
    (proposal,) = data["proposals"]
    assert len(proposal["payments"]) == 6 and proposal["count"] == 9
    number = call("track_subscription", {k: proposal[k] for k in ("key", "amount", "rhythm")}).structured_content["id"]
    assert call("list_subscriptions").structured_content["items"][0]["id"] == number
    call("update_subscription", {"subscription_id": number, "status": "ended", "ended_on": "2026-01-02"})
    ended = call("list_subscriptions").structured_content["ended"][0]
    assert ended["ended_on"] == "2026-01-02"
    assert call("update_subscription", {"subscription_id": 99}).is_error
    assert call("track_subscription", {"rhythm": "monthly"}).is_error


def test_the_payments_of_a_closed_or_abandoned_account_have_stopped(session):
    session.add(Account(id=3, name="Ancien", type="courant", opening_date=date(2020, 1, 1)))
    session.commit()
    add(session, "NETFLIX", [13.49] * 12, date(2023, 1, 5), account=3)
    assert view(session)["proposals"][0]["state"] == "ok"  # no other account to tell that time has passed
    fresh(session)
    assert view(session)["proposals"] == []
    number = service.decide(session, [{"key": "NETFLIX", "amount": 13.49, "rhythm": "monthly", "status": "active"}])[0]
    data = view(session)
    assert (data["items"][0]["id"], data["items"][0]["state"], data["totals"]) == (number, "stopped", [])
    # Closed: even when it is the only one.
    session.get(Account, 3).is_closed = True
    session.commit()
    assert view(session, account_ids={3})["items"][0]["state"] == "stopped"


def test_a_payment_added_by_hand_leaves_the_other_purchases_of_the_shop(session):
    first = add(session, "AMAZON PRIME", [69.90], date(2025, 3, 1))[0]
    for day, amount in ((date(2025, 2, 10), 55), (date(2025, 7, 19), 81.5), (date(2025, 11, 30), 99)):
        add(session, "AMAZON", [amount], day)
        add(session, "AMAZON PRIME VIDEO", [amount], day)
    service.decide(session, [{"transaction_id": first.id, "rhythm": "yearly", "status": "active"}])
    item = view(session)["items"][0]
    assert (item["amount"], item["count"], item["yearly"]) == (69.9, 1, 69.9)
    # The next one, a year later and a little dearer, is recognized.
    add(session, "AMAZON PRIME", [79.90], date(2026, 3, 2))
    item = view(session)["items"][0]
    assert (item["amount"], item["count"], [alert["type"] for alert in item["alerts"]]) == (79.9, 2, ["increase"])


def test_a_followed_payment_that_doubles_keeps_its_line(session):
    add(session, "PRLV FREE", [19.99] * 12, date(2025, 2, 5))
    follow_id = service.decide(session, [{"key": "FREE", "amount": 19.99, "rhythm": "monthly", "status": "active"}])[0]
    add(session, "PRLV FREE", [39.99] * 6, date(2026, 2, 5))
    data = view(session)
    assert data["proposals"] == [] and [(item["id"], item["amount"], item["state"]) for item in data["items"]] == [(follow_id, 39.99, "ok")]
    assert data["totals"][0]["yearly"] == 479.88
