"""Printable review: every figure agrees with the tab it comes from, and the change in net worth is explained."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from backend.database import get_db_session
from backend.main import app
from backend.models import Category, Person, Transaction, TransactionSplit
from backend.services import subscriptions_service
from backend.services.errors import ValidationError
from backend.services.net_worth import AccountChoice
from backend.services.review import build_review
from backend.services.transfer_matcher import link_pair
from tests.loan_helpers import piscine
from tests.test_net_worth import _account, _tx, engine, session  # noqa: F401 (fixtures)
from tests.test_portfolio_balances import hold_ten_parts

TODAY = date(2026, 11, 20)
START, END = date(2026, 1, 1), date(2026, 6, 30)


def review(session, start=START, end=END, **options):  # noqa: F811
    return build_review(session, start, end, AccountChoice(**options), today=TODAY)


def category(session, name, kind="depense", parent=None):  # noqa: F811
    row = Category(name=name, kind=kind, parent_id=parent)
    session.add(row)
    session.commit()
    return row.id


def test_key_figures_and_comparison(session):  # noqa: F811
    account = _account(session, "Courant", opening_balance=1000.0)
    salary, food = category(session, "Salaire", "revenu"), category(session, "Alimentation")
    _tx(session, account, date(2025, 2, 1), 1800.0, category_id=salary)
    _tx(session, account, date(2025, 3, 2), -900.0, category_id=food)
    _tx(session, account, date(2026, 1, 1), 2000.0, category_id=salary)
    _tx(session, account, date(2026, 6, 30), -500.0, category_id=food)
    _tx(session, account, date(2026, 7, 1), -50.0, category_id=food)
    data = review(session)
    assert data["key"] == {
        "net_worth_start": 1900.0, "net_worth_end": 3400.0, "change": 1500.0, "income": 2000.0, "expense": 500.0,
        "left": 1500.0, "left_rate": 75.0, "before": {"income": 1800.0, "expense": 900.0, "left": 900.0}}
    assert data["compare"] == {"start": "2025-01-01", "end": "2025-06-30"}
    assert data["explained"] == {"left": 1500.0, "gains": 0.0, "other": 0.0}
    assert [(row["label"], row["total"], row["compare_total"], row["share"]) for row in data["cashflow"]["expense"]["rows"]] == [
        ("Alimentation", 500.0, 900.0, 100.0)]
    assert [(row["key"], row["income"], row["expense"]) for row in data["cashflow"]["months"]][0] == ("2026-01", 2000.0, 0.0)
    assert len(data["cashflow"]["months"]) == 6


def test_no_comparison_with_a_year_that_starts_too_late(session):  # noqa: F811
    account = _account(session, "Courant")
    _tx(session, account, date(2025, 6, 1), -5.0)
    _tx(session, account, date(2026, 2, 1), -30.0)
    data = review(session)
    assert data["compare"] is None and data["key"]["before"] is None
    assert data["cashflow"]["expense"]["compare_total"] is None and data["key"]["left_rate"] is None


def test_the_end_is_brought_back_to_today_and_an_empty_period_is_refused(session):  # noqa: F811
    _account(session, "Courant")
    assert review(session, end=date(2026, 12, 31))["end"] == "2026-11-20"
    with pytest.raises(ValidationError):
        review(session, start=date(2026, 12, 1), end=date(2026, 12, 31))


def test_a_transfer_to_the_joint_account_is_explained_apart(session):  # noqa: F811
    mine = _account(session, "Courant", opening_balance=1000.0)
    joint = _account(session, "Commun", tracked_separately=True)
    _tx(session, mine, date(2026, 2, 1), -300.0)
    _tx(session, joint, date(2026, 2, 1), 300.0)
    link_pair(session, *session.exec(select(Transaction)).all())
    session.commit()
    data = review(session)
    assert data["key"]["expense"] == 0 and data["key"]["change"] == -300.0
    assert data["explained"] == {"left": 0.0, "gains": 0.0, "other": -300.0}
    assert [(row["name"], row["group"]) for row in data["net_worth"]["accounts"]] == [("Courant", "none")]
    both = review(session, tracked="with")
    assert both["explained"]["other"] == 0.0 and len(both["net_worth"]["accounts"]) == 2


def test_the_accounts_of_one_person(session):  # noqa: F811
    person = Person(name="Camille")
    session.add(person)
    session.commit()
    _tx(session, _account(session, "A"), date(2026, 2, 1), -10.0)
    _tx(session, _account(session, "B", person_id=person.id), date(2026, 2, 1), -25.0)
    data = review(session, person_ids=[person.id])
    assert data["key"]["expense"] == 25.0 and [row["account"] for row in data["largest"]] == ["B"]


def test_a_split_expense_is_one_line_of_the_largest(session):  # noqa: F811
    account = _account(session, "Courant")
    food, home = category(session, "Alimentation"), category(session, "Maison")
    _tx(session, account, date(2026, 2, 1), -100.0, category_id=food)
    _tx(session, account, date(2026, 2, 2), -80.0, category_id=home)
    split = session.exec(select(Transaction)).first()
    split.is_split = True
    session.add(split)
    session.add(TransactionSplit(transaction_id=split.id, category_id=food, amount=-60.0))
    session.add(TransactionSplit(transaction_id=split.id, category_id=home, amount=-40.0))
    session.commit()
    rows = review(session)["largest"]
    assert [(row["amount"], row["category"]) for row in rows] == [(100.0, None), (80.0, "Maison")]


def test_securities_explain_the_rest_of_the_change(session):  # noqa: F811
    hold_ten_parts(session)
    data = review(session, date(2026, 9, 1), date(2026, 10, 31))
    placement = data["placements"]["accounts"][0]
    assert data["key"]["change"] == 20.0 and data["explained"] == {"left": 0.0, "gains": 20.0, "other": 0.0}
    assert placement["period_gain"] == 20.0 and placement["total"] == data["key"]["net_worth_end"]
    before = review(session, date(2026, 8, 1), date(2026, 8, 14))
    assert before["placements"]["accounts"] == []


def test_loans_of_the_period(session):  # noqa: F811
    loan = piscine(session)
    data = review(session)
    row = data["loans"]["items"][0]
    assert row["name"] == "Pret piscine" and row["repaid"] > 0 and row["interest"] > 0
    assert data["loans"]["remaining"] == pytest.approx(row["remaining"] * float(loan.share), abs=0.01)
    # Before the loan existed: nothing to list.
    assert review(session, date(2015, 1, 1), date(2015, 12, 31))["loans"] == {"items": [], "remaining": 0}


def test_followed_payments_of_the_accounts_only(session):  # noqa: F811
    mine, joint = _account(session, "Courant"), _account(session, "Commun", tracked_separately=True)
    for account, name, amount in ((mine, "NETFLIX", -13.0), (joint, "CANAL", -20.0)):
        for month in range(1, 7):
            session.add(Transaction(account_id=account.id, date=date(2026, month, 5), amount=amount, payee=name, raw_payee=name))
    session.commit()
    found = subscriptions_service.overview(session, AccountChoice(tracked="with"), date(2026, 6, 30))["proposals"]
    subscriptions_service.decide(session, [{"key": row["key"], "amount": row["amount"], "rhythm": "monthly", "status": "active"} for row in found])
    data = review(session)["subscriptions"]
    assert [row["name"] for row in data["items"]] == ["Netflix"] and data["totals"][0]["yearly"] == 156.0
    assert len(review(session, tracked="with")["subscriptions"]["items"]) == 2


def test_route(session):  # noqa: F811
    _account(session, "Courant", opening_balance=5.0)
    app.dependency_overrides[get_db_session] = lambda: session
    try:
        client = TestClient(app)
        data = client.get("/reports/review", params={"date_from": "2026-01-01", "date_to": "2026-02-01"}).json()
        assert data["key"]["net_worth_end"] == 5.0
        assert client.get("/reports/review", params={"date_from": "2026-02-01", "date_to": "2026-01-01"}).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_followed_payments_as_they_stood_and_without_the_other_accounts(session):  # noqa: F811
    mine = _account(session, "Courant")
    other = _account(session, "Commun", tracked_separately=True)
    for month in range(1, 13):
        for account in (mine, other):
            session.add(Transaction(account_id=account.id, date=date(2025, month, 5), amount=-30.0, payee="ORANGE", raw_payee="ORANGE"))
    session.commit()
    number = subscriptions_service.decide(session, [{"key": "ORANGE", "amount": 30, "rhythm": "monthly", "status": "active"}])[0]
    past = review(session, date(2025, 1, 1), date(2025, 12, 31))["subscriptions"]
    assert [(item["amount"], item["yearly"]) for item in past["items"]] == [(30.0, 360.0)] and past["totals"][0]["yearly"] == 360.0
    # Cancelled since: still part of the review of that year, not of the next one.
    subscriptions_service.update(session, number, {"status": "ended", "ended_on": date(2026, 3, 31)})
    assert review(session, date(2025, 1, 1), date(2025, 12, 31))["subscriptions"] == past
    assert review(session, date(2026, 1, 1), date(2026, 6, 30))["subscriptions"]["items"] == []
