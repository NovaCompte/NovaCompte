"""Filters of the net worth view: the lists of the pivot report, and the accounts tracked separately."""

from datetime import date

import pytest

from backend.models import Person
from backend.services import net_worth_daily
from backend.services.net_worth import AccountChoice, net_worth_series
from backend.services.pivot import run_pivot
from backend.schemas import PivotParams
from tests.test_net_worth import _account, _tx, engine, session  # noqa: F401 (fixtures)
from tests.test_net_worth_daily import client  # noqa: F401 (fixture)

JAN, MAR = date(2026, 1, 1), date(2026, 3, 31)
# Each balance is a power of two times 1000: a total names the accounts it adds up.
HOUSEHOLD = {
    "Courant": (1000, "Flo", "courant", "daily", False),
    "PEA": (2000, "Flo", "PEA ", "invested", False),
    "Sans personne": (4000, None, "epargne", None, False),
    "Commun": (8000, "Couple", "courant", "daily", True),
    "Livret enfant": (16000, "Enfant", "epargne", "immediate", True),
}


@pytest.fixture
def household(session):  # noqa: F811
    """{name: id} of the persons and accounts of HOUSEHOLD, with one payment of 1 on each account."""
    ids = {}
    for name in ("Flo", "Couple", "Enfant"):
        person = Person(name=name)
        session.add(person)
        session.commit()
        ids[name] = person.id
    for name, (balance, person, kind, availability, tracked) in HOUSEHOLD.items():
        account = _account(session, name, opening_balance=balance, person_id=ids.get(person), type=kind,
                           availability=availability, tracked_separately=tracked)
        ids[name] = account.id
    return ids


def _names(ids, *names):
    return [ids[name] for name in names]


CASES = {
    "nothing: the user's own accounts": ({}, 7000),
    "with the tracked ones": ({"tracked": "with"}, 31000),
    "the tracked ones only": ({"tracked": "only"}, 24000),
    "a person brings their tracked accounts": ({"persons": ["Enfant"]}, 16000),
    "a person wins over the tracked setting": ({"persons": ["Flo"], "tracked": "only"}, 3000),
    "an account wins over the tracked setting": ({"accounts": ["Commun", "Courant"]}, 9000),
    "types ignore case and spaces": ({"account_types": ["pea"]}, 2000),
    "a type follows the tracked setting": ({"account_types": ["courant"]}, 1000),
    "a type with the tracked ones": ({"account_types": ["courant"], "tracked": "with"}, 9000),
    "availability not filled in": ({"availabilities": ["none"]}, 4000),
    "the lists intersect": ({"persons": ["Flo", "Couple"], "account_types": ["courant"]}, 9000),
    "two values of a list add up": ({"account_types": ["pea", "epargne"]}, 6000),
    "nothing left": ({"persons": ["Enfant"], "account_types": ["pea"]}, 0),
}


@pytest.mark.parametrize("series", [net_worth_daily.daily_series, net_worth_series])
@pytest.mark.parametrize("case", CASES)
def test_the_accounts_counted(session, household, series, case):  # noqa: F811
    wanted, total = CASES[case]
    wanted = dict(wanted)
    choice = AccountChoice(person_ids=_names(household, *wanted.pop("persons", [])),
                           account_ids=_names(household, *wanted.pop("accounts", [])), **wanted)
    result = series(session, JAN, MAR, "total", choice)
    assert result["points"][-1]["total"] == total
    assert sum(HOUSEHOLD[account["name"]][0] for account in result["accounts"]) == total


def test_the_lists_choose_the_same_accounts_as_the_pivot_report(session, household):  # noqa: F811
    for name in HOUSEHOLD:
        _tx(session, type("A", (), {"id": household[name]}), date(2026, 2, 1), -1)
    for filters in ({"account_types": ["courant", "PEA"]}, {"availabilities": ["none", "daily"]},
                    {"person_ids": _names(household, "Flo", "Enfant"), "account_types": ["epargne", "courant"]}):
        pivot = run_pivot(session, PivotParams(period="custom", date_from=JAN, date_to=MAR, rows="account",
                                               columns="none", **filters))
        found = {row["label"] for section in pivot["sections"] for row in section["rows"]}
        choice = AccountChoice(tracked="with", **filters)
        accounts = net_worth_daily.daily_series(session, JAN, MAR, "total", choice)["accounts"]
        assert {account["name"] for account in accounts} == found


@pytest.mark.parametrize("series", [net_worth_daily.daily_series, net_worth_series])
def test_one_curve_per_account_type(session, household, series):  # noqa: F811
    _account(session, "Vieux", opening_balance=1, type="Coffre")
    result = series(session, JAN, MAR, "account_type")
    assert {(serie["key"], serie["label"]) for serie in result["series"]} == {
        ("type:courant", "Courant"), ("type:pea", "PEA"), ("type:epargne", "Livret / épargne disponible"),
        ("type:coffre", "Coffre")}
    assert result["points"][-1]["values"] == {
        "type:courant": 1000, "type:pea": 2000, "type:epargne": 4000, "type:coffre": 1}


@pytest.mark.parametrize("series", [net_worth_daily.daily_series, net_worth_series])
def test_only_the_accounts_that_counted_in_the_period_are_named(session, series):  # noqa: F811
    _account(session, "Ouvert", opening_balance=1)
    gone = _account(session, "Clos avant", is_closed=True)
    _tx(session, gone, date(2025, 6, 1), 5)
    during = _account(session, "Clos pendant", is_closed=True)
    _tx(session, during, date(2026, 2, 10), 5)
    _account(session, "Plus tard", opening_date=date(2026, 6, 1))
    assert series(session, JAN, MAR, "total")["accounts"] == [
        {"id": 1, "name": "Ouvert", "is_closed": False}, {"id": during.id, "name": "Clos pendant", "is_closed": True}]


def test_accounts_of_a_type_all_in_dollars_are_shown_in_dollars(session):  # noqa: F811
    _account(session, "A", opening_balance=100)
    _account(session, "USD", opening_balance=30, currency="USD", type="titres")
    result = net_worth_daily.daily_series(session, JAN, MAR, "total", AccountChoice(account_types=["titres"]))
    assert (result["currency"], result["other_currencies"], result["points"][-1]["total"]) == ("USD", [], 30)


def test_the_routes_share_the_same_filters(client, household):  # noqa: F811
    params = {"date_from": "2026-01-01", "date_to": "2026-03-31", "step": "day",
              "person_ids": _names(household, "Flo", "Couple"), "account_types": ["courant", "pea"],
              "availabilities": ["daily"]}
    curve = client.get("/reports/net-worth", params=params).json()
    assert curve["points"][-1]["total"] == 9000
    assert client.get("/reports/net-worth/operations", params=params).json()["final_balance"] == 9000
    assert "Solde de fin;;;9000,00" in client.get("/reports/net-worth/export", params=params).text
    only = {"date_from": "2026-01-01", "date_to": "2026-03-31", "tracked": "only"}
    for step in ("day", "month"):
        assert client.get("/reports/net-worth", params={**only, "step": step}).json()["points"][-1]["total"] == 24000
    assert client.get("/reports/net-worth", params={**only, "tracked": "maybe"}).status_code == 422
    by_type = client.get("/reports/net-worth", params={**only, "group_by": "account_type"}).json()
    assert {serie["label"] for serie in by_type["series"]} == {"Courant", "Livret / épargne disponible"}
