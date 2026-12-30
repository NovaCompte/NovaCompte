"""Performance of the securities of the review: chained day by day, and compared over the days they were held."""

from datetime import date
from decimal import Decimal as D

import pytest

from backend.models import Transaction
from backend.services import portfolio_service
from backend.services.net_worth import AccountChoice
from backend.services.review import build_review
from tests.test_portfolio_balances import session  # noqa: F401 (fixture)
from tests.test_portfolio_service import make_account, make_instrument, trade

START, END = date(2026, 1, 1), date(2026, 11, 30)
EVE = date(2025, 12, 31)


def account_of(session, name="CT essai", **values):  # noqa: F811
    return make_account(session, name, opening_date=date(2025, 1, 1), **values)


def placements(session, reference_id=None, start=START, end=END):  # noqa: F811
    data = build_review(session, start, end, AccountChoice(), today=END, reference_id=reference_id)
    return data["placements"]


def held(session, account, name, prices, quantity="10", bought=date(2025, 6, 1)):  # noqa: F811
    """A security bought at its first price, then priced on the given days."""
    instrument = make_instrument(session, name)
    first = next(iter(prices.values()))
    portfolio_service.add_operation(session, account.id, trade(instrument, "buy", bought, quantity, first))
    for day, price in prices.items():
        portfolio_service.set_prices(session, day, {instrument.id: D(price)})
    return instrument


def title(data, name):
    return next(row for row in data["titles"] if row["name"] == name)


def test_best_first_against_the_average_or_a_chosen_security(session):  # noqa: F811
    account = account_of(session, opening_balance=1000)
    held(session, account, "Haut", {EVE: "10", END: "15"})
    world = held(session, account, "Monde", {EVE: "10", END: "11"})
    held(session, account, "Bas", {EVE: "10", END: "9"})
    data = placements(session)
    assert [(row["name"], row["performance"]) for row in data["titles"]] == [("Haut", 50.0), ("Monde", 10.0), ("Bas", -10.0)]
    # 300 at the start, 350 at the end.
    assert data["reference"] == {"instrument_id": None, "name": None, "performance": 16.7}
    assert title(data, "Haut")["gap"] == 33.3
    data = placements(session, world.id)
    assert data["reference"] == {"instrument_id": world.id, "name": "Monde", "performance": 10.0}
    assert [row["gap"] for row in data["titles"]] == [40.0, None, -20.0]
    assert [row["name"] for row in data["references"]] == ["Bas", "Haut", "Monde"]
    assert placements(session, 999)["reference"]["instrument_id"] is None


def test_money_added_during_the_year_does_not_change_the_performance(session):  # noqa: F811
    account = account_of(session, opening_balance=10000)
    share = held(session, account, "Action", {EVE: "10", date(2026, 7, 1): "20", END: "22"})
    portfolio_service.add_operation(session, account.id, trade(share, "buy", date(2026, 7, 1), "100", "20"))
    row = title(placements(session), "Action")
    assert row["performance"] == 120.0 and row["gain"] == 320.0


def test_dividends_count(session):  # noqa: F811
    account = account_of(session, opening_balance=1000)
    share = held(session, account, "Action", {EVE: "10", date(2026, 6, 1): "10", END: "10"})
    session.add(Transaction(account_id=account.id, date=date(2026, 6, 1), amount=5.0, payee="Dividende", raw_payee="Dividende", instrument_id=share.id))
    session.commit()
    data = placements(session)
    row = title(data, "Action")
    assert (row["performance"], row["gain"], row["income"], row["since"]) == (5.0, 0.0, 5.0, 5.0)
    assert (data["income"], data["paid"], data["period_gain"]) == (5.0, 0.0, 0.0)


def test_a_share_sold_is_compared_until_its_sale(session):  # noqa: F811
    account = account_of(session, opening_balance=1000)
    sale = date(2026, 3, 16)
    world = held(session, account, "Monde", {EVE: "10", sale: "9", END: "12"})
    gone = held(session, account, "Vendue", {EVE: "10"})
    portfolio_service.add_operation(session, account.id, trade(gone, "sell", sale, "10", "9.8"))
    row = title(placements(session, world.id), "Vendue")
    assert (row["performance"], row["reference"], row["gap"]) == (-2.0, -10.0, 8.0)
    assert row["sold"] and row["end"] == "2026-03-16" and row["value"] is None and not row["stale"]


def test_a_share_bought_in_the_year_is_compared_from_its_purchase(session):  # noqa: F811
    account = account_of(session, opening_balance=1000)
    bought = date(2026, 7, 1)
    world = held(session, account, "Monde", {EVE: "10", bought: "20", END: "21"})
    held(session, account, "Nouvelle", {bought: "50", END: "55"}, bought=bought)
    row = title(placements(session, world.id), "Nouvelle")
    assert (row["start"], row["performance"], row["reference"], row["gap"]) == ("2026-07-01", 10.0, 5.0, 5.0)


def test_a_split_is_no_loss(session):  # noqa: F811
    account = account_of(session, opening_balance=1000)
    share = held(session, account, "Action", {EVE: "100", END: "11"})
    split = date(2026, 5, 4)
    portfolio_service.set_prices(session, split, {share.id: D("10")})
    portfolio_service.add_operation(session, account.id, trade(share, "statement", split, "100"))
    assert title(placements(session), "Action")["performance"] == 10.0


def test_without_a_new_price_the_performance_is_unknown(session):  # noqa: F811
    account = account_of(session, opening_balance=1000)
    held(session, account, "Oubliée", {date(2025, 10, 1): "10"})
    data = placements(session)
    row = title(data, "Oubliée")
    assert row["performance"] is None and row["gap"] is None and row["stale"] and row["price_date"] == "2025-10-01"
    assert data["references"] == []


def test_a_fonds_en_euros_shows_its_interest_and_stays_out_of_the_average(session):  # noqa: F811
    account = account_of(session, opening_balance=5000)
    held(session, account, "Action", {EVE: "10", END: "12"})
    fund = make_instrument(session, "Euros", kind="fonds_euros")
    portfolio_service.add_operation(session, account.id, trade(fund, "buy", date(2025, 6, 1), "1000", "1"))
    assert title(placements(session), "Euros")["performance"] is None
    session.add(Transaction(account_id=account.id, date=END, amount=25.0, payee="Intérêts", raw_payee="Intérêts", instrument_id=fund.id))
    session.commit()
    data = placements(session)
    assert title(data, "Euros")["performance"] == 2.5 and data["reference"]["performance"] == 20.0
    assert not title(data, "Euros")["stale"] and "Euros" not in [row["name"] for row in data["references"]]


def test_the_same_share_in_two_accounts_is_one_line(session):  # noqa: F811
    first, second = account_of(session, "PEA", opening_balance=1000), account_of(session, "CTO", opening_balance=1000)
    share = held(session, first, "Action", {EVE: "10", END: "12"})
    portfolio_service.add_operation(session, second.id, trade(share, "buy", date(2025, 7, 1), "30", "10"))
    data = placements(session)
    assert [(row["name"], row["gain"], row["value"], row["performance"]) for row in data["titles"]] == [("Action", 80.0, 480.0, 20.0)]
    assert sum(row["period_gain"] for row in data["accounts"]) == pytest.approx(80.0)
