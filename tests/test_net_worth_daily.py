"""Daily net worth: the curve, the operations that explain it and their CSV come from one ledger."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from backend.database import get_db_session
from backend.main import app
from backend.models import Account
from backend.services import accounts_service, net_worth_daily, portfolio_service
from backend.services.errors import ValidationError
from backend.services.net_worth import AccountChoice, net_worth_series
from backend.services.review import build_review
from backend.services.summary import build_summary
from tests.loan_helpers import piscine
from tests.test_net_worth import _account, _tx, engine, session  # noqa: F401 (fixtures)
from tests.test_portfolio_balances import hold_ten_parts

JAN, MAR = date(2026, 1, 1), date(2026, 3, 31)


def _curve(result: dict) -> list[tuple[str, float]]:
    """(day, total) of each point."""
    return [(point["date"][5:], point["total"]) for point in result["points"]]


def _by_day(result: dict, start: date, end: date) -> dict[date, float]:
    """Total of every day: a day without a point keeps the previous one."""
    known = {date.fromisoformat(point["date"]): point["total"] for point in result["points"]}
    totals, last = {}, None
    for index in range((end - start).days + 1):
        day = start + timedelta(days=index)
        last = totals[day] = known.get(day, last)
    return totals


def _page(session, start, end, **options):
    """Operations page of the period (every account unless told otherwise)."""
    return net_worth_daily.operations_page(session, start, end, **options)


def _assert_list_follows_curve(session, start, end, **options):
    """The last balance listed for a day is the value of the curve that day."""
    curve = _by_day(net_worth_daily.daily_series(session, start, end, "total", **options), start, end)
    page = _page(session, start, end, limit=500, **options)
    balance = {date.fromisoformat(row["date"]): row["balance"] for row in page["rows"]}
    last = page["initial_balance"]
    for day, total in curve.items():
        last = balance.get(day, last)
        assert last == pytest.approx(total, abs=0.001), day
    assert page["final_balance"] == pytest.approx(curve[end], abs=0.001)


def test_a_point_for_each_day_that_changes_and_for_both_ends(session):
    account = _account(session, "A", opening_balance=100.0)
    _tx(session, account, date(2026, 1, 10), -30)
    _tx(session, account, date(2026, 1, 10), -5)
    _tx(session, account, date(2026, 2, 3), 50)
    result = net_worth_daily.daily_series(session, JAN, MAR, "total")
    assert _curve(result) == [("01-01", 100), ("01-10", 65), ("02-03", 115), ("03-31", 115)]
    assert result["series"] == [{"key": "total", "label": "Total"}]


def test_month_ends_are_those_of_the_monthly_curve(session):
    first = _account(session, "A", opening_balance=100.0)
    second = _account(session, "B", opening_date=date(2026, 2, 10), opening_balance=40.0)
    for day, amount in ((date(2026, 1, 10), -30.33), (date(2026, 1, 31), 7.1), (date(2026, 3, 2), 12)):
        _tx(session, first, day, amount)
    _tx(session, second, date(2026, 2, 28), -8.45)
    daily = _by_day(net_worth_daily.daily_series(session, JAN, MAR, "total"), JAN, MAR)
    for point in net_worth_series(session, JAN, MAR, "total")["points"]:
        assert daily[date.fromisoformat(point["date"])] == pytest.approx(point["total"], abs=0.001)
    _assert_list_follows_curve(session, JAN, MAR)


def test_a_new_price_shows_on_its_day_and_holds_until_the_next(session):
    hold_ten_parts(session)
    start, end = date(2026, 8, 1), date(2026, 9, 30)
    result = net_worth_daily.daily_series(session, start, end, "total")
    assert _curve(result) == [("08-01", 1000), ("08-15", 995), ("09-30", 1015)]
    rows = _page(session, start, end)["rows"]
    assert [(row["date"], row["kind"], row["label"], row["amount"]) for row in rows] == [
        ("2026-08-15", "securities", "Titres : variation de valeur", -5),
        ("2026-09-30", "securities", "Titres : variation de valeur", 20)]
    _assert_list_follows_curve(session, start, end)


def test_operations_dated_before_the_opening_count_from_the_opening(session):
    account = _account(session, "A", opening_date=date(2026, 2, 1), opening_balance=100.0)
    _tx(session, account, date(2026, 1, 20), 25)
    _tx(session, account, date(2026, 2, 5), -10)
    rows = _page(session, JAN, MAR)["rows"]
    assert [(row["date"], row["kind"], row["amount"], row["balance"]) for row in rows] == [
        ("2026-02-01", "opening", 125, 125), ("2026-02-05", "transaction", -10, 115)]
    assert rows[0]["label"] == "Ouverture du compte"
    _assert_list_follows_curve(session, JAN, MAR)
    # A period that starts later finds the same balance.
    assert _page(session, date(2026, 2, 5), MAR)["initial_balance"] == 125


def test_a_closed_account_leaves_after_its_last_operation(session):
    account = _account(session, "A", opening_balance=100.0)
    _account(session, "B", opening_balance=1.0)
    _tx(session, account, date(2026, 2, 5), -60)
    accounts_service.patch_account(session, account.id, is_closed=True)
    result = net_worth_daily.daily_series(session, JAN, MAR, "account")
    assert _curve(result) == [("01-01", 101), ("02-05", 41), ("02-06", 1), ("03-31", 1)]
    key = f"acct:{account.id}"
    assert [point["values"].get(key) for point in result["points"]] == [100, 40, None, None]
    last = _page(session, JAN, MAR)["rows"][-1]
    assert (last["date"], last["kind"], last["label"], last["amount"]) == (
        "2026-02-06", "closing", "Compte clôturé", -40)
    _assert_list_follows_curve(session, JAN, MAR)


def test_a_closed_account_used_today_is_not_in_todays_total(session):
    today = date.today()
    account = _account(session, "A", opening_balance=100.0)
    _account(session, "B", opening_balance=7.0)
    _tx(session, account, today, -60)
    accounts_service.patch_account(session, account.id, is_closed=True)
    start = today - timedelta(days=3)
    result = net_worth_daily.daily_series(session, start, today, "total")
    assert result["points"][-1]["total"] == build_summary(session)["total_net_worth"] == 7
    assert result["points"][0]["total"] == 107
    _assert_list_follows_curve(session, start, today)


def test_an_account_emptied_and_closed_today_shows_what_emptied_it(session):
    today = date.today()
    account = _account(session, "A", opening_balance=100.0)
    _account(session, "B", opening_balance=7.0)
    _tx(session, account, today, -100)
    accounts_service.patch_account(session, account.id, is_closed=True)
    rows = _page(session, today - timedelta(days=3), today)["rows"]
    assert [(row["kind"], row["amount"], row["balance"]) for row in rows] == [("transaction", -100, 7)]
    _assert_list_follows_curve(session, today - timedelta(days=3), today)


def test_the_share_is_written_the_french_way():
    row = {"account_name": "Pret", "share": 0.335}
    assert net_worth_daily.share_label(row) == "Pret (33,5 %)"
    assert net_worth_daily.share_label({**row, "share": 0.57}) == "Pret (57 %)"
    assert net_worth_daily.share_label({**row, "share": None}) == "Pret"


def test_a_closed_account_never_used_never_counts(session):
    account = _account(session, "A", opening_balance=100.0)
    accounts_service.patch_account(session, account.id, is_closed=True)
    assert _curve(net_worth_daily.daily_series(session, JAN, MAR, "total")) == [("01-01", 0), ("03-31", 0)]
    assert _page(session, JAN, MAR)["rows"] == []


def test_a_loan_taken_for_half_counts_for_half_and_says_so(session):
    today = date.today()
    _account(session, "Courant", opening_balance=10000.0)
    loan = piscine(session, name="Pret", principal=D("8000"), first_due_date=today - timedelta(days=40),
                   term_months=12, nominal_rate=D("0"), insurance_monthly=D("0"), share=D("0.5"))
    start = today - timedelta(days=200)
    result = net_worth_daily.daily_series(session, start, today, "account")
    assert result["points"][-1]["total"] == pytest.approx(build_summary(session)["total_net_worth"], abs=0.01)
    rows = [row for row in _page(session, start, today)["rows"] if row["account_id"] == loan.account_id]
    assert rows and {row["share"] for row in rows} == {0.5}
    _assert_list_follows_curve(session, start, today)


def test_ticked_accounts_are_the_only_ones_and_count_even_tracked_apart(session):
    _account(session, "A", opening_balance=100.0)
    apart = _account(session, "Commun", opening_balance=30.0, tracked_separately=True)
    for series in (net_worth_daily.daily_series, net_worth_series):
        assert series(session, JAN, MAR, "total")["points"][-1]["total"] == 100
        assert series(session, JAN, MAR, "total", choice=AccountChoice([apart.id]))["points"][-1]["total"] == 30
        assert series(session, JAN, MAR, "total", choice=AccountChoice([]))["points"][-1]["total"] == 100
        # An account deleted while the page was open is simply not there any more.
        assert series(session, JAN, MAR, "total", choice=AccountChoice([apart.id, 999]))["points"][-1]["total"] == 30


def test_ticked_dollar_accounts_are_shown_in_dollars(session):
    euro = _account(session, "A", opening_balance=100.0)
    dollar = _account(session, "USD", opening_balance=30.0, currency="USD")
    alone = net_worth_daily.daily_series(session, JAN, MAR, "total", choice=AccountChoice([dollar.id]))
    assert (alone["currency"], alone["other_currencies"], alone["points"][-1]["total"]) == ("USD", [], 30)
    both = net_worth_daily.daily_series(session, JAN, MAR, "total", choice=AccountChoice([euro.id, dollar.id]))
    assert (both["currency"], both["other_currencies"], both["points"][-1]["total"]) == ("EUR", ["USD"], 100)


def test_pages_keep_the_balances_and_a_day_opens_its_page(session):
    account = _account(session, "A", opening_balance=100.0)
    for index in range(1, 26):
        _tx(session, account, date(2026, 1, index), 1)
    whole = _page(session, JAN, MAR, limit=100)
    assert (whole["total"], whole["initial_balance"], whole["final_balance"]) == (25, 100, 125)
    second = _page(session, JAN, MAR, offset=10, limit=10)
    assert second["rows"] == whole["rows"][10:20]
    assert (second["initial_balance"], second["final_balance"], second["total"]) == (100, 125, 25)
    assert _page(session, JAN, MAR, limit=10, day=date(2026, 1, 15))["offset"] == 10
    # A page that no longer exists (operations deleted meanwhile): the last one, not an empty list.
    beyond = _page(session, JAN, MAR, offset=30, limit=10)
    assert (beyond["offset"], len(beyond["rows"])) == (20, 5)
    # After the last line: the last page.
    assert _page(session, JAN, MAR, limit=10, day=date(2026, 3, 1))["offset"] == 20


def test_a_period_without_any_change_is_flat(session):
    account = _account(session, "A", opening_balance=100.0)
    _tx(session, account, date(2026, 1, 5), 1)
    start, end = date(2026, 2, 10), date(2026, 2, 12)
    assert _curve(net_worth_daily.daily_series(session, start, end, "total")) == [("02-10", 101), ("02-12", 101)]
    page = _page(session, start, end)
    assert (page["rows"], page["initial_balance"], page["final_balance"]) == ([], 101, 101)
    assert len(net_worth_daily.daily_series(session, start, start, "total")["points"]) == 1


def test_dates_the_wrong_way_round_are_refused(session):
    with pytest.raises(ValidationError):
        net_worth_daily.daily_series(session, MAR, JAN, "total")
    with pytest.raises(ValidationError):
        _page(session, MAR, JAN)


@pytest.fixture
def client(engine):  # noqa: F811
    from sqlmodel import Session

    def override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db_session] = override
    yield TestClient(app)
    app.dependency_overrides.pop(get_db_session, None)


def test_routes_and_csv(client, session):
    account = _account(session, "=A", opening_balance=100.0)
    _tx(session, account, date(2026, 1, 10), -1234.5)
    params = {"date_from": "2026-01-01", "date_to": "2026-03-31", "account_ids": [account.id]}
    curve = client.get("/reports/net-worth", params={**params, "step": "day"}).json()
    assert [point["total"] for point in curve["points"]] == [100, -1134.5, -1134.5]
    assert len(client.get("/reports/net-worth", params=params).json()["points"]) == 3  # month ends
    assert client.get("/reports/net-worth/operations", params=params).json()["total"] == 1

    answer = client.get("/reports/net-worth/export", params={**params, "step": "day"})
    assert answer.headers["content-type"].startswith("text/csv")
    assert 'filename="patrimoine_2026-01-01_2026-03-31.csv"' in answer.headers["content-disposition"]
    assert answer.content.decode("utf-8") == (
        "\ufeffDate;Libellé;Compte;Montant;Solde\r\n"
        "01/01/2026;Solde initial;;;100,00\r\n"
        "10/01/2026;x;'=A;-1234,50;-1134,50\r\n"
        "31/03/2026;Solde de fin;;;-1134,50\r\n")
    month = client.get("/reports/net-worth/export", params={**params, "step": "month", "group_by": "account"})
    assert month.content.decode("utf-8") == (
        "\ufeffDate;'=A;Total\r\n31/01/2026;-1134,50;-1134,50\r\n"
        "28/02/2026;-1134,50;-1134,50\r\n31/03/2026;-1134,50;-1134,50\r\n")
    swapped = {**params, "date_from": "2026-04-01"}
    for route in ("/reports/net-worth", "/reports/net-worth/operations", "/reports/net-worth/export"):
        assert client.get(route, params={**swapped, "step": "day"}).status_code == 422


# ---- Change over the period: from the evening before it, whatever the step ----


@pytest.fixture
def january(session):
    """An account of 100 at the end of 2025 that moves on 1 January, in January and in March."""
    account = _account(session, "A", opening_balance=100.0)
    for day, amount in ((date(2025, 12, 31), 7), (JAN, 1000), (date(2026, 1, 20), 500.25), (date(2026, 3, 2), -30)):
        _tx(session, account, day, amount)
    _account(session, "B", opening_date=date(2026, 2, 10), opening_balance=40.0)
    return account


@pytest.mark.parametrize("step", ["month", "day"])
def test_the_change_starts_from_the_evening_before_the_period(session, january, step):
    result = net_worth_daily.period_series(session, JAN, MAR, step, "total")
    assert result["start"] == {"date": "2025-12-31", "total": 107.0}
    assert result["points"][-1]["total"] == 1617.25
    assert result["change"] == 1510.25  # January included, 1 January too


def test_month_day_operations_and_review_give_the_same_change(session, january):
    hold_ten_parts(session)
    _account(session, "Suivi", opening_balance=9999.0, tracked_separately=True)
    for start, end in ((JAN, MAR), (date(2026, 1, 15), date(2026, 3, 10)), (date(2025, 6, 1), date(2025, 12, 31)),
                       (date(2026, 8, 20), date(2026, 9, 30))):
        month, day = (net_worth_daily.period_series(session, start, end, step, "account") for step in ("month", "day"))
        review = build_review(session, start, end)["key"]
        page = _page(session, start, end)
        assert month["change"] == day["change"] == review["change"] == page["change"], (start, end)
        assert month["start"] == day["start"]
        assert month["start"]["total"] == review["net_worth_start"] == page["initial_balance"]


def test_an_account_opened_in_the_period_starts_from_nothing(session):
    _account(session, "A", opening_date=date(2026, 2, 10), opening_balance=40.0)
    result = net_worth_daily.period_series(session, JAN, MAR, "month", "total")
    assert (result["start"]["total"], result["change"]) == (0, 40)


def test_the_route_gives_the_change(client, january):
    params = {"date_from": "2026-01-01", "date_to": "2026-03-31"}
    for step in ("month", "day"):
        body = client.get("/reports/net-worth", params={**params, "step": step}).json()
        assert (body["start"], body["change"]) == ({"date": "2025-12-31", "total": 107.0}, 1510.25)
