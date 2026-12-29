"""Abonnements tab: decisions, cost and alerts, through the service, the routes and the MCP tools."""

import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import backend.database as db_module
from backend.main import app
from backend.mcp.server import mcp_server
from backend.models import Account, Category, Person, Subscription, SubscriptionLink, SubscriptionName, Transaction
from backend.services import subscriptions_service as service
from backend.services import transactions_service
from backend.services.errors import NotFoundError, ValidationError
from backend.services.net_worth import AccountChoice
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
    assert view(session)["proposals"] == []
    assert [item["name"] for item in view(session, choice=AccountChoice(tracked="with"))["proposals"]] == ["Canal"]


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


# ---- Operations attached and taken out by hand ----


def two_labels(session):
    """A payment whose bank label changes entirely in May; the tab follows the old one. Returns (id, new payments)."""
    add(session, "PRLV ALMA VIE", [24.22] * 4)
    number = follow(session, "Alma Vie")
    renamed = add(session, "PRLV GROUPE SOLARIS", [24.22] * 2, date(2026, 5, 5))
    fresh(session)
    return number, renamed


def line(session, number, **options):
    data = view(session, **options)
    return next(item for group in ("items", "ended", "dismissed") for item in data[group] if item["id"] == number)


def test_a_repeated_word_does_not_make_another_payee(session):
    add(session, "PRLV SEPA ALMA VIE ALMA VIE PREL", [24.22] * 5)
    follow_id = service.decide(session, [{"key": "ALMA VIE ALMA VIE", "amount": 24.22, "rhythm": "monthly", "status": "active"}])[0]  # as older bases kept it
    add(session, "PRLV SEPA ALMA VIE PREL ALMA L105", [24.22] * 2, date(2026, 6, 5))
    data = view(session)
    assert data["proposals"] == [] and [(item["id"], item["count"], item["state"]) for item in data["items"]] == [(follow_id, 7, "ok")]
    assert service.decide(session, [{"key": "ALMA VIE", "amount": 24.22, "rhythm": "monthly", "status": "active"}]) == [follow_id]


def test_an_attached_operation_teaches_its_name(session):
    number, renamed = two_labels(session)
    before = line(session, number)
    assert (before["count"], before["state"], before["near"], before["names"]) == (4, "late", 2, [])
    offered = service.links(session, number, today=TODAY)
    assert {row["transaction_id"] for row in offered["candidates"][:2]} == {row.id for row in renamed}
    (shop,) = service.links(session, number, text="boulang", today=TODAY)["candidates"]
    assert (shop["payee"], shop["amount"], shop["account"]) == ("BOULANGERIE", 1.23, "Courant")
    assert offered["names"] == [{"id": None, "key": "ALMA VIE"}] and offered["detached"] == []

    service.attach(session, number, [renamed[0].id])
    after = line(session, number)
    assert (after["count"], after["near"], after["names"]) == (6, 0, ["GROUPE SOLARIS"]), "the second one follows by its name"
    add(session, "PRLV GROUPE SOLARIS REF 99", [24.22], date(2026, 7, 5))
    after = line(session, number)
    assert (after["count"], after["state"], after["last_date"]) == (7, "ok", date(2026, 7, 5)) and view(session)["proposals"] == []

    name = service.links(session, number, today=TODAY)["names"][1]
    service.forget_name(session, number, name["id"])
    assert (line(session, number)["count"], line(session, number)["names"]) == (4, [])
    with pytest.raises(NotFoundError):
        service.forget_name(session, number, name["id"])


def test_an_operation_taken_out_stays_out_until_it_is_attached_again(session):
    rows = add(session, "NETFLIX", [13.49] * 7)
    number = follow(session, "Netflix")
    service.detach(session, number, [rows[6].id])
    item = line(session, number)
    assert (item["count"], item["last_date"]) == (6, date(2026, 6, 5)) and view(session)["proposals"] == []
    links = service.links(session, number, today=TODAY)
    (out,) = links["detached"]
    assert [row["transaction_id"] for row in links["operations"]] == [row.id for row in reversed(rows[:6])]
    assert (out["transaction_id"], out["account"], out["taken_by"]) == (rows[6].id, "Courant", None)
    service.attach(session, number, [rows[6].id])
    assert line(session, number)["count"] == 7 and line(session, number)["names"] == []
    assert service.links(session, number, today=TODAY)["detached"] == []


def test_an_attached_operation_counts_whatever_its_price_and_leaves_the_other_line(session):
    add(session, "SPOTIFY", [10.99] * 7)
    first = follow(session, "Spotify")
    rows = add(session, "NETFLIX", [13.49] * 7, date(2026, 1, 7))  # another day: payments of one day are added up
    second = follow(session, "Netflix")
    odd = add(session, "REGULARISATION", [80.0], date(2026, 7, 8))[0]
    service.attach(session, first, [odd.id, rows[6].id])
    assert {payment["amount"] for payment in line(session, first)["payments"]} == {10.99, 13.49, 80.0}
    assert (line(session, second)["count"], line(session, second)["last_date"]) == (6, date(2026, 6, 7))
    service.attach(session, second, [rows[6].id])
    assert line(session, second)["count"] == 7 and 13.49 not in {payment["amount"] for payment in line(session, first)["payments"]}


def test_a_learned_name_does_not_take_the_payments_of_a_more_precise_line(session):
    shop = add(session, "AMAZON", [6.99], date(2026, 6, 5))[0]
    add(session, "VIDEO PASS", [6.99] * 5)
    passes = follow(session, "Video Pass")
    add(session, "AMAZON MUSIC", [9.99] * 7)
    music = follow(session, "Amazon Music")
    service.attach(session, passes, [shop.id])
    assert (line(session, passes)["count"], line(session, music)["count"]) == (6, 7)


def test_links_and_names_go_with_the_line_and_with_the_operation(session):
    number, renamed = two_labels(session)
    service.attach(session, number, [renamed[0].id])
    service.detach(session, number, [renamed[1].id])
    transactions_service.delete_transaction(session, renamed[1].id)
    left = {link.transaction_id for link in session.exec(select(SubscriptionLink)).all()}
    assert renamed[0].id in left and renamed[1].id not in left
    service.forget(session, number)
    assert session.exec(select(SubscriptionLink)).all() == [] and session.exec(select(SubscriptionName)).all() == []


def test_an_operation_taken_out_can_be_followed_on_its_own(session):
    rows = add(session, "APPLE BILL", [2.99] * 7)
    number = follow(session, "Apple Bill")
    service.detach(session, number, [rows[6].id])
    other = service.decide(session, [{"transaction_id": rows[6].id, "rhythm": "yearly", "status": "active", "name": "Stockage"}])[0]
    assert other == number, "same words and same price: it is the line itself, which takes its operation back"
    assert line(session, number)["count"] == 7


def test_link_routes_and_errors(session):
    row = add(session, "NETFLIX", [13.49] * 5, start=add_period(date.today().replace(day=1), RHYTHMS["monthly"], -4))[0]
    income = add(session, "SALAIRE", [-10.0])[0]
    number = service.decide(session, [{"key": "NETFLIX", "amount": 13.49, "rhythm": "monthly", "status": "active"}])[0]
    client = TestClient(app)
    data = client.post(f"/subscriptions/{number}/links", json={"transaction_ids": [row.id], "attached": False}).json()
    assert data["items"][0]["count"] == 4
    links = client.get(f"/subscriptions/{number}/links").json()
    assert [out["transaction_id"] for out in links["detached"]] == [row.id]
    assert client.post(f"/subscriptions/{number}/links", json={"transaction_ids": [row.id, income.id], "attached": True}).status_code == 422
    assert client.post(f"/subscriptions/{number}/links", json={"transaction_ids": [999], "attached": True}).status_code == 404
    assert client.get("/subscriptions/99/links").status_code == 404
    assert client.delete(f"/subscriptions/{number}/names/5").status_code == 404
    assert client.get("/subscriptions").json()["items"][0]["count"] == 4, "a refused request writes nothing"
    call("link_subscription_transactions", {"subscription_id": number, "transaction_ids": [row.id]})
    assert client.get("/subscriptions").json()["items"][0]["count"] == 5


def test_contracts_of_one_insurer_are_whole_and_leave_the_proposals(session):
    """The bank writes "ABC", then "ABC ASSURANCES" for three months, then "ABC" again, and cuts long names."""
    for amount in (21.35, 7.35):
        add(session, "PRLV SEPA ABC", [amount] * 4, date(2025, 11, 10))
        add(session, "PRLV SEPA ABC ASSURANCES", [amount] * 3, date(2026, 3, 10))
        add(session, "PRLV SEPA ABC", [amount], date(2026, 6, 10))
    add(session, "PRLV SEPA ABC ASSURANCES VIE MUT", [9.64] * 7, date(2025, 11, 10))
    add(session, "PRLV SEPA ABC ASSURANCES VIE MUTUELLE", [9.64], date(2026, 6, 10))
    proposals = view(session, today=date(2026, 6, 20))["proposals"]
    assert sorted((item["amount"], item["count"]) for item in proposals) == [(7.35, 8), (9.64, 8), (21.35, 8)]
    for left, item in zip((2, 1, 0), proposals):
        service.decide(session, [{"status": "active", **{key: item[key] for key in ("key", "amount", "rhythm")}}])
        assert len(view(session, today=date(2026, 6, 20))["proposals"]) == left
    assert {(item["state"], item["last_date"]) for item in view(session, today=date(2026, 6, 20))["items"]} == {("ok", date(2026, 6, 10))}


def test_a_followed_payment_is_the_running_one_not_an_old_one_of_the_same_price(session):
    add(session, "PRLV SEPA GYMCLUB", [30] * 5, date(2024, 1, 5))
    add(session, "PRLV SEPA GYMCLUB", [30] * 5, date(2026, 3, 5))
    fresh(session)
    follow(session, "Gymclub")
    data = view(session)
    assert data["proposals"] == [] and (data["items"][0]["last_date"], data["items"][0]["state"]) == (date(2026, 7, 5), "ok")


def test_lines_are_filtered_by_the_account_of_their_last_payment(session):
    session.add(Person(id=7, name="Lou"))
    session.add(Account(id=3, name="Livret Lou", type="courant", opening_date=date(2020, 1, 1), person_id=7))
    session.commit()
    add(session, "CANAL", [25] * 7, account=2)
    add(session, "NETFLIX", [13.49] * 3)
    add(session, "NETFLIX", [13.49] * 4, date(2026, 4, 5), account=3)
    everything = AccountChoice(tracked="with")
    for item in view(session, choice=everything)["proposals"]:
        service.decide(session, [{"status": "active", **{key: item[key] for key in ("key", "amount", "rhythm")}}])

    def names(**choice):
        data = view(session, choice=AccountChoice(**choice))
        assert data["proposals"] == [], "a payment followed on a hidden account is not proposed"
        assert sum(total["count"] for total in data["totals"]) == len(data["items"]) and all(item["state"] == "ok" for item in data["items"])
        return [item["name"] for item in data["items"]], data["hidden"]

    assert names() == (["Netflix"], 1)
    assert names(tracked="with") == (["Canal", "Netflix"], 0)
    assert names(tracked="only") == (["Canal"], 1)
    assert names(account_ids=[1]) == ([], 2), "Netflix has moved to another account"
    assert names(person_ids=[7]) == (["Netflix"], 1)
    assert view(session)["items"][0]["count"] == 7, "its history on the first account is kept"
    with TestClient(app) as client:
        assert [item["name"] for item in client.get("/subscriptions", params={"account_ids": [2]}).json()["items"]] == ["Canal"]


def test_the_same_merchant_on_a_separate_account_stays_apart(session):
    add(session, "ENERGIE SUD", [80, 95, 70, 88, 91, 77, 84])
    add(session, "ENERGIE SUD", [140, 120, 155, 131, 149, 128, 137], date(2026, 1, 19), account=2)
    assert [len(view(session, choice=AccountChoice(tracked=tracked))["proposals"]) for tracked in ("without", "only", "with")] == [1, 1, 2]


BOTH = AccountChoice(tracked="with")


def bank_fees(session):
    """The same bank takes the same fee on the same day, on the user's account and on the joint one."""
    for account in (1, 2):
        add(session, "F TENUE DE COMPTE", [2.2] + [2.25] * 5, date(2026, 1, 31), account=account)


def accounts_of(data, name):
    """Accounts of each line of a list."""
    return sorted(item["accounts"][0] for item in data[name])


def decision(item, status="active", **more):
    """What the screen sends for a proposal: the operation tells it from another of the same name and price."""
    return {"status": status, "transaction_id": item["payments"][0]["transaction_ids"][0], **{k: item[k] for k in ("key", "amount", "rhythm", "kind")}, **more}


@pytest.mark.parametrize("with_operation", [True, False])
def test_the_same_fee_on_two_accounts_makes_two_lines(session, with_operation):
    bank_fees(session)
    follow(session, "Tenue")
    for link in session.exec(select(SubscriptionLink)).all():
        session.delete(link)  # a decision made before operations were kept with it
    session.commit()
    (left,) = view(session, choice=BOTH)["proposals"]
    assert left["accounts"] == ["Commun"]
    sent = decision(left, name="Frais du commun")
    if not with_operation:
        del sent["transaction_id"]
    service.decide(session, [sent])
    data = view(session, choice=BOTH)
    assert data["proposals"] == [] and {item["name"]: item["accounts"] for item in data["items"]} == {"Tenue": ["Courant"], "Frais du commun": ["Commun"]}
    service.decide(session, [sent])
    assert len(view(session, choice=BOTH)["items"]) == 2, "a second click changes the line, it adds none"


def test_dismissing_the_fee_of_one_account_leaves_the_other_followed(session):
    bank_fees(session)
    follow(session, "Tenue")
    service.decide(session, [decision(view(session, choice=BOTH)["proposals"][0], "dismissed")])
    data = view(session, choice=BOTH)
    assert (accounts_of(data, "items"), accounts_of(data, "dismissed"), data["proposals"]) == (["Courant"], ["Commun"], [])


def test_each_of_two_equal_fees_keeps_its_account_whatever_the_order(session):
    bank_fees(session)
    joint = next(item for item in view(session, choice=BOTH)["proposals"] if item["accounts"] == ["Commun"])
    number = service.decide(session, [decision(joint, name="Commun")])[0]
    own = view(session, choice=BOTH)["proposals"]
    assert [item["accounts"] for item in own] == [["Courant"]]
    other = service.decide(session, [decision(own[0], name="Courant")])[0]
    # One statement is imported before the other, then the price changes.
    for account in (1, 2):
        add(session, "F TENUE DE COMPTE", [2.3], date(2026, 7, 31), account=account)
        data = view(session, choice=BOTH, today=date(2026, 8, 10))
        assert {item["id"]: item["accounts"] for item in data["items"]} == {number: ["Commun"], other: ["Courant"]}
        assert data["proposals"] == []


def test_follow_all_takes_equal_fees_in_one_go(session):
    bank_fees(session)
    service.decide(session, [decision(item) for item in view(session, choice=BOTH)["proposals"]])
    data = view(session, choice=BOTH)
    assert accounts_of(data, "items") == ["Commun", "Courant"] and data["proposals"] == []


def test_a_followed_payment_that_stops_then_starts_again_keeps_its_line(session):
    add(session, "PRLV SEPA GYMCLUB", [30] * 5, date(2025, 6, 5))
    follow(session, "Gymclub")
    add(session, "PRLV SEPA GYMCLUB", [30] * 4, date(2026, 4, 5))
    data = view(session)
    assert data["proposals"] == [] and (data["items"][0]["last_date"], data["items"][0]["state"]) == (date(2026, 7, 5), "ok")


@pytest.mark.parametrize(("account", "day"), [(3, 5), (3, 19), (1, 19)])
def test_equal_payments_of_the_user_are_followed_apart(session, account, day):
    """Two payments of one name and price, on two accounts of the user or at two dates of one account."""
    session.add(Account(id=3, name="Joint", type="courant", opening_date=date(2020, 1, 1)))
    session.commit()
    add(session, "FORFAIT MOBILE", [10.0] * 6)
    add(session, "FORFAIT MOBILE", [10.0] * 6, date(2026, 1, day), account=account)
    kept = {}
    for left in (1, 0):
        proposal = view(session)["proposals"][0]
        number = service.decide(session, [decision(proposal)])[0]
        kept[number] = (proposal["accounts"], proposal["last_date"].day)
        assert len(view(session)["proposals"]) == left
    # The first line gets its new price before the second one is imported.
    for step, (number, place) in enumerate(((1, 5), (account, day))):
        add(session, "FORFAIT MOBILE", [11.0], date(2026, 7, place), account=number)
        data = view(session, today=date(2026, 7, 25))
        assert {item["id"]: (item["accounts"], item["last_date"].day) for item in data["items"]} == kept and data["proposals"] == []
        assert sorted(item["amount"] for item in data["items"]) == [[10.0, 11.0], [11.0, 11.0]][step]
    assert {item["count"] for item in data["items"]} == {7}
    assert data["totals"][0]["yearly"] == 264.0


@pytest.mark.parametrize("fields, day", [({"loan_part": "interest"}, date(2026, 3, 1)), ({}, date(2019, 3, 1))])
def test_an_operation_the_tab_never_reads_cannot_be_followed(session, fields, day):
    """A generated loan line or a very old operation would give a line with no payment, that nothing can fill."""
    (row,) = add(session, "INTERETS PRET", [12.0], day, **fields)
    with pytest.raises(ValidationError):
        service.decide(session, [{"transaction_id": row.id, "rhythm": "monthly", "status": "active"}])
    assert session.exec(select(Subscription)).all() == []


def test_names_are_compared_once_per_label(session, monkeypatch):
    """Compared again for every operation, the names made the tab wait several seconds on a large base."""
    add(session, "SPOTIFY", [10.99] * 7)
    follow(session, "Spotify")
    for shop in range(20):
        add(session, f"MAGASIN {chr(65 + shop) * 4}", [5.0 + step for step in range(6)], date(2026, 1, 2 + shop))
    compared = []
    monkeypatch.setattr(service, "_named", lambda key, name, real=service._named: compared.append((key, name)) or real(key, name))
    assert view(session)["items"][0]["count"] == 7
    assert compared and len(compared) == len(set(compared))
