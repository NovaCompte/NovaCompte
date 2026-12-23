import asyncio
from datetime import date

import pytest
from sqlmodel import Session

import backend.database as db_module
from backend.mcp.server import mcp_server
from backend.mcp.tools import TOOL_KINDS
from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    Person,
    Transaction,
)

READ_TOOLS = {
    "list_accounts",
    "list_persons",
    "list_categories",
    "search_transactions",
    "month_status",
    "available_savings",
    "run_report",
    "check_data",
    "list_pending_suggestions",
}


@pytest.fixture
def db():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        yield session


def call(name: str, arguments: dict | None = None):
    from mcp import Client

    async def run():
        async with Client(mcp_server) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def ok(name: str, arguments: dict | None = None):
    result = call(name, arguments)
    assert not result.is_error, result.content
    return result.structured_content


def add(session: Session, obj):
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


def make_account(session, name="Courant", **kwargs) -> Account:
    kwargs.setdefault("type", "courant")
    kwargs.setdefault("opening_date", date(2026, 1, 1))
    return add(session, Account(name=name, **kwargs))


def make_category(session, name, kind="depense", parent_id=None, **kwargs) -> Category:
    return add(session, Category(name=name, kind=kind, parent_id=parent_id, **kwargs))


def make_tx(session, account, amount, on=date(2026, 10, 5), payee="Shop", **kwargs) -> Transaction:
    return add(
        session,
        Transaction(
            account_id=account.id, date=on, amount=amount, raw_payee=payee, payee=payee, **kwargs
        ),
    )


def test_all_read_tools_listed_with_french_descriptions_and_kind():
    tools = asyncio.run(mcp_server.list_tools())
    listed = {tool.name: tool for tool in tools}

    assert READ_TOOLS <= set(listed)
    for name in READ_TOOLS:
        assert listed[name].description and listed[name].description.strip()
        assert TOOL_KINDS[name] == "lecture"
    assert set(listed) == set(TOOL_KINDS)
    assert set(TOOL_KINDS.values()) <= {"lecture", "écriture"}


def test_list_pending_suggestions_description_mentions_user_validation():
    tools = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}

    assert "valide" in tools["list_pending_suggestions"].description


def test_list_accounts_includes_owner_availability_balance(db):
    person = add(db, Person(name="Gaspard"))
    account = make_account(
        db, "Livret A", person_id=person.id, type="epargne", availability="immediate",
        opening_balance=1000.0,
    )
    make_tx(db, account, 250.504)
    make_account(db, "Ancien", is_closed=True)

    accounts = {a["name"]: a for a in ok("list_accounts")["result"]}

    livret = accounts["Livret A"]
    assert livret["owner_name"] == "Gaspard"
    assert livret["availability"] == "immediate"
    assert livret["is_closed"] is False
    assert livret["balance"] == 1250.5
    assert livret["type"] == "epargne"
    assert accounts["Ancien"]["owner_name"] is None
    assert accounts["Ancien"]["is_closed"] is True


def test_list_persons(db):
    add(db, Person(name="Gaspard", color="#fff"))

    persons = ok("list_persons")["result"]

    assert [p["name"] for p in persons] == ["Gaspard"]
    assert "id" in persons[0]


def test_list_categories_returns_tree(db):
    root = make_category(db, "Logement", report_group="Fixe", color="#3366ff")
    make_category(db, "Loyer", parent_id=root.id)
    make_category(db, "Salaire", kind="revenu", is_archived=True)

    tree = {c["name"]: c for c in ok("list_categories")["result"]}

    assert set(tree) == {"Logement", "Salaire"}
    assert tree["Logement"]["kind"] == "depense"
    assert tree["Logement"]["report_group"] == "Fixe"
    assert tree["Logement"]["color"] == "#3366ff"
    assert tree["Logement"]["children"][0]["color"] is None
    assert tree["Logement"]["is_archived"] is False
    assert [c["name"] for c in tree["Logement"]["children"]] == ["Loyer"]
    assert tree["Logement"]["children"][0]["children"] == []
    assert tree["Salaire"]["is_archived"] is True


def test_search_transactions_scenario_21_20(db):
    account = make_account(db, "Courant")
    wanted = make_tx(
        db, account, -21.20, on=date(2026, 10, 9), payee="CB Boulangerie", memo="pain de mie"
    )
    make_tx(db, account, -21.0)
    make_tx(db, account, 21.20, payee="Remboursement")

    result = ok("search_transactions", {"amount": 21.20, "direction": "expense", "text": "PAIN"})

    assert result["total"] == 1
    item = result["items"][0]
    assert item["id"] == wanted.id
    assert item["date"] == "2026-10-09"
    assert item["amount"] == -21.2
    assert item["account_name"] == "Courant"
    assert item["memo"] == "pain de mie"
    assert item["category_path"] is None
    assert item["is_transfer"] is False
    assert item["pending_suggestion"] is None

    assert ok("search_transactions", {"amount": 21.20})["total"] == 2


def test_search_transactions_accepts_iso_dates_and_filters(db):
    account = make_account(db)
    make_tx(db, account, -5.0, on=date(2026, 9, 30))
    inside = make_tx(db, account, -6.0, on=date(2026, 10, 15))

    result = ok(
        "search_transactions", {"date_from": "2026-10-01", "date_to": "2026-10-31", "limit": 10}
    )

    assert [i["id"] for i in result["items"]] == [inside.id]


def test_search_transactions_rejects_unknown_direction():
    result = call("search_transactions", {"direction": "sideways"})

    assert result.is_error


def test_search_transactions_rejects_negative_tolerance(db):
    result = call("search_transactions", {"amount": 10, "tolerance": -1})

    assert result.is_error
    assert "tolérance" in result.content[0].text


def test_available_savings_scenario_3(db):
    make_account(db, "Livret A", type="epargne", availability="immediate", opening_balance=1000.0)
    make_account(db, "LDD", type="epargne", availability="immediate", opening_balance=500.0)
    make_account(db, "PEL", type="epargne", availability="locked", opening_balance=2000.0)
    make_account(db, "Mystere", availability=None)

    result = ok("available_savings")

    assert result["immediate"]["total"] == 1500.0
    assert result["locked"]["total"] == 2000.0
    assert [a["name"] for a in result["unspecified_accounts"]] == ["Mystere"]


def test_month_status_scenario_2(db):
    account = make_account(db)
    salary = make_category(db, "Salaire", kind="revenu")
    food = make_category(db, "Courses")
    make_tx(db, account, 3000.0, on=date(2026, 10, 1), category_id=salary.id)
    make_tx(db, account, -1800.0, on=date(2026, 10, 10), category_id=food.id)
    make_tx(db, account, -50.0, on=date(2026, 10, 12))

    result = ok("month_status", {"month": "2026-10"})

    assert result["month"] == "2026-10"
    assert result["income"] == 3000.0
    assert result["expenses"] == 1850.0
    assert result["saved"] == 1150.0
    assert result["warnings"]["uncategorized_count"] == 1


def test_month_status_defaults_to_current_month(db):
    result = ok("month_status")

    assert result["month"] == date.today().strftime("%Y-%m")


def test_run_report_groups_by_category(db):
    account = make_account(db)
    food = make_category(db, "Courses")
    make_tx(db, account, -30.0, on=date(2026, 3, 5), category_id=food.id)
    make_tx(db, account, -20.0, on=date(2026, 3, 6), category_id=food.id)

    result = ok(
        "run_report",
        {
            "period": "custom",
            "group_by": "category",
            "date_from": "2026-03-01",
            "date_to": "2026-03-31",
        },
    )

    assert result["rows"] == [{"label": "Courses", "total": -50.0, "count": 2}]
    assert result["total"] == -50.0


def test_run_report_custom_without_dates_is_readable_error(db):
    result = call("run_report", {"period": "custom", "group_by": "category"})

    assert result.is_error
    assert "date_from" in result.content[0].text


def test_run_report_account_scope_requires_scope_id(db):
    result = call("run_report", {"period": "year", "group_by": "month", "scope": "account"})

    assert result.is_error
    assert "scope_id" in result.content[0].text


def test_run_report_rejects_unknown_period(db):
    assert call("run_report", {"period": "decade", "group_by": "category"}).is_error


def test_check_data_reports_uncategorized_and_missing_availability(db):
    account = make_account(db, "Courant", availability=None)
    make_tx(db, account, -10.0)

    result = ok("check_data")

    assert isinstance(result, dict) and result
    assert "Courant" in str(result)


def test_list_pending_suggestions(db):
    account = make_account(db)
    category = make_category(db, "Courses")
    transaction = make_tx(db, account, -21.2, payee="Carrefour")
    add(
        db,
        CategorySuggestion(
            transaction_id=transaction.id, category_id=category.id, reason="meme enseigne"
        ),
    )

    items = ok("list_pending_suggestions")["items"]

    assert len(items) == 1
    assert "Carrefour" in str(items[0])
    assert "meme enseigne" in str(items[0])


def test_tool_error_is_readable():
    result = call("month_status", {"month": "abc"})

    assert result.is_error
    assert "Mois invalide : 'abc' (format attendu AAAA-MM)" in result.content[0].text


def test_list_watchlist_reads_quotes_without_spark(db, monkeypatch):
    from backend.models import WatchlistItem
    from backend.services import market_data

    def chart(symbol, period):
        if symbol == "OLD.PA":
            raise market_data.UnknownSymbol(symbol)
        return {"price": 12.5, "change_pct": -1.2, "points": [{"t": 1, "c": 12.0}], "fetched_at": 100}

    monkeypatch.setattr(market_data, "chart", chart)
    for order, symbol in enumerate(("AI.PA", "OLD.PA")):
        db.add(WatchlistItem(symbol=symbol, name=symbol, sort_order=order))
    db.commit()
    result = ok("list_watchlist")["result"]
    assert [row["symbol"] for row in result] == ["AI.PA", "OLD.PA"]
    assert result[0]["quote"] == {"price": 12.5, "change_pct": -1.2, "fetched_at": 100}
    assert result[1]["error_kind"] == "unknown"


def test_check_data_reports_references_to_rows_that_no_longer_exist(db):
    """Foreign keys are not enforced by SQLite here: the check counts the orphans, and changes nothing."""
    account = make_account(db)
    transaction = make_tx(db, account, -10.0, category_id=999)
    gone = make_tx(db, account, -20.0)
    gone.account_id = 888
    db.add(gone)
    db.commit()

    result = ok("check_data")

    orphans = {(item["table"], item["column"]): item for item in result["orphan_references"]}
    assert orphans[("transactions", "category_id")]["row_ids"] == [transaction.id]
    assert orphans[("transactions", "account_id")] == {
        "table": "transactions", "column": "account_id", "references": "accounts", "count": 1, "row_ids": [gone.id],
    }
    db.refresh(transaction)
    assert transaction.category_id == 999


def test_check_data_has_no_orphan_on_a_sound_base(db):
    """A normal base lists nothing."""
    make_tx(db, make_account(db), -10.0)
    assert ok("check_data")["orphan_references"] == []


def test_list_pending_suggestions_is_limited_and_gives_the_total(db):
    """C-280: thousands of proposals must not come back in one answer."""
    account = make_account(db)
    category = make_category(db, "Courses")
    for index in range(3):
        transaction = make_tx(db, account, -10.0 - index, payee=f"Shop {index}")
        add(db, CategorySuggestion(transaction_id=transaction.id, category_id=category.id))

    result = ok("list_pending_suggestions", {"limit": 2})

    assert result["total"] == 3
    assert [item["payee"] for item in result["items"]] == ["Shop 0", "Shop 1"]
    assert call("list_pending_suggestions", {"limit": 0}).is_error
    assert call("list_pending_suggestions", {"limit": 501}).is_error


@pytest.mark.parametrize("name, arguments", [
    ("month_status", {"month": "0001-01"}),
    ("run_pivot", {"params": {"period": "custom", "date_from": "0001-01-01", "date_to": "0001-03-31",
                              "compare": "previous_period"}}),
    ("create_loan", {"name": "Pret", "kind": "consommation", "principal": 1000, "nominal_rate": 1,
                     "first_due_date": "0001-01-01", "term_months": 12}),
    ("create_loan", {"name": "Pret", "kind": "consommation", "principal": 1000, "nominal_rate": 1,
                     "first_due_date": "9999-06-01", "term_months": 12}),
])
def test_an_absurd_date_is_refused_in_french(db, name, arguments):
    """C-280: a year such as 1 crashed with a Python error instead of a message."""
    result = call(name, arguments)

    assert result.is_error
    assert "entre 1900 et 2200" in str(result.content)
