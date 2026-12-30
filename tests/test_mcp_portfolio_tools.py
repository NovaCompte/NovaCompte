"""MCP tools of the securities portfolio, and create_transaction.

The portfolio had no MCP tool: Claude could read balances but neither see the holdings nor
record a buy (29/11/2026, Fortuneo PEA entered as statements on top of its cash).
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlmodel import Session, select

import backend.database as db_module
from backend.mcp.tools import READ, TOOL_KINDS, WRITE
from backend.models import Instrument, InstrumentPrice, PortfolioOperation, Transaction
from tests.test_mcp_tools_write import add, fails, make_account, make_category, ok, reload

PORTFOLIO_TOOLS = {
    "list_portfolio_accounts": READ,
    "get_portfolio": READ,
    "list_securities": READ,
    "list_portfolio_operations": READ,
    "list_security_prices": READ,
    "create_security": WRITE,
    "update_security": WRITE,
    "add_portfolio_operation": WRITE,
    "update_portfolio_operation": WRITE,
    "delete_portfolio_operations": WRITE,
    "set_security_prices": WRITE,
    "save_portfolio_statement": WRITE,
    "create_transaction": WRITE,
}


@pytest.fixture
def db():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        yield session


def pea(session, cash=1000.0):
    """A securities account with cash paid in on 1 November."""
    account = make_account(session, "PEA", type="titres", has_portfolio=True)
    add(session, Transaction(account_id=account.id, date=date(2026, 11, 1), amount=cash, payee="Versement", raw_payee="Versement"))
    return account


def security(session, name="iShares MSCI World", **kwargs):
    return add(session, Instrument(name=name, kind=kwargs.pop("kind", "etf"), **kwargs))


def test_every_portfolio_tool_is_registered_with_its_kind():
    for name, kind in PORTFOLIO_TOOLS.items():
        assert TOOL_KINDS[name] == kind


def test_buy_lowers_cash_and_shows_in_portfolio(db):
    account = pea(db)
    etf = security(db)

    operation = ok("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-20",
        "kind": "buy", "quantity": 100, "unit_price": 6.17, "fees": 1.5,
    })

    assert operation["kind"] == "buy"
    assert operation["instrument_name"] == "iShares MSCI World"
    assert operation["quantity"] == 100 and operation["unit_price"] == 6.17
    portfolio = ok("get_portfolio", {"account_id": account.id})
    assert portfolio["cash"] == pytest.approx(1000 - 617 - 1.5)
    [line] = portfolio["lines"]
    assert line["instrument"]["name"] == "iShares MSCI World"
    assert line["quantity"] == 100
    assert line["cost"] == pytest.approx(618.5)


def test_decimal_units_keep_their_digits(db):
    account = pea(db, cash=20000)
    etf = security(db, "BNP S&P 500")

    ok("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-20",
        "kind": "buy", "quantity": "385", "unit_price": "27.82",
    })

    saved = db.exec(select(PortfolioOperation)).one()
    assert saved.unit_price == Decimal("27.82")


def test_sale_beyond_holding_is_refused_and_nothing_saved(db):
    account = pea(db)
    etf = security(db)

    message = fails("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-20",
        "kind": "sell", "quantity": 5, "unit_price": 7,
    })

    assert "plus de parts vendues" in message
    assert db.exec(select(PortfolioOperation)).all() == []


def test_buy_needs_a_price(db):
    account = pea(db)
    etf = security(db)

    message = fails("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-20",
        "kind": "buy", "quantity": 5,
    })

    assert "cours" in message


def test_list_and_update_operations(db):
    account = pea(db)
    etf = security(db)
    created = ok("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-20",
        "kind": "statement", "quantity": 10, "cost": 60,
    })

    updated = ok("update_portfolio_operation", {
        "operation_id": created["id"], "instrument_id": etf.id, "date": "2026-11-21",
        "kind": "buy", "quantity": 10, "unit_price": 6,
    })

    assert updated["kind"] == "buy" and updated["date"] == "2026-11-21"
    listed = ok("list_portfolio_operations", {"account_id": account.id})["result"]
    assert [row["id"] for row in listed] == [created["id"]]
    assert listed[0]["instrument_name"] == "iShares MSCI World"


def test_delete_operations_all_or_nothing(db):
    account = pea(db)
    etf = security(db)
    first = ok("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-20",
        "kind": "statement", "quantity": 10,
    })

    message = fails("delete_portfolio_operations", {"operation_ids": [first["id"], 9999], "reason": "essai"})
    assert "9999" in message
    assert reload(db, PortfolioOperation, first["id"]) is not None

    result = ok("delete_portfolio_operations", {"operation_ids": [first["id"]], "reason": "doublon"})
    assert result["deleted"] == 1 and result["deleted_ids"] == [first["id"]]
    assert reload(db, PortfolioOperation, first["id"]) is None


def test_delete_that_breaks_a_later_sale_is_refused(db):
    account = pea(db)
    etf = security(db)
    buy = ok("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-10",
        "kind": "buy", "quantity": 10, "unit_price": 5,
    })
    ok("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-12",
        "kind": "sell", "quantity": 10, "unit_price": 6,
    })

    message = fails("delete_portfolio_operations", {"operation_ids": [buy["id"]], "reason": "essai"})

    assert "plus de parts vendues" in message
    assert reload(db, PortfolioOperation, buy["id"]) is not None


def test_delete_needs_a_reason(db):
    assert "raison" in fails("delete_portfolio_operations", {"operation_ids": [1], "reason": " "})


def test_create_security_and_list_it(db):
    created = ok("create_security", {"name": "Amundi Euro Stoxx 50", "kind": "etf", "isin": "fr0007054358", "symbol": "C50.PA"})

    assert created["isin"] == "FR0007054358"
    listed = ok("list_securities")["result"]
    assert [row["name"] for row in listed] == ["Amundi Euro Stoxx 50"]
    assert listed[0]["deletable"] is True


def test_update_security_sets_isin_and_keeps_other_fields(db):
    etf = security(db, symbol="IWDA.AS")

    updated = ok("update_security", {"instrument_id": etf.id, "isin": "ie00b4l5y983"})

    assert updated["isin"] == "IE00B4L5Y983"
    assert updated["name"] == "iShares MSCI World" and updated["symbol"] == "IWDA.AS" and updated["kind"] == "etf"
    assert reload(db, Instrument, etf.id).isin == "IE00B4L5Y983"


def test_update_security_empty_string_clears_symbol(db):
    etf = security(db, symbol="IWDA.AS", isin="IE00B4L5Y983")

    updated = ok("update_security", {"instrument_id": etf.id, "symbol": ""})

    assert updated["symbol"] is None and updated["isin"] == "IE00B4L5Y983"


def test_update_security_refuses_isin_of_another_security(db):
    security(db, "Premier", isin="IE00B4L5Y983")
    second = security(db, "Second")

    assert "déjà celui de Premier" in fails("update_security", {"instrument_id": second.id, "isin": "IE00B4L5Y983"})
    assert reload(db, Instrument, second.id).isin is None


def test_update_security_unknown_id(db):
    assert "introuvable" in fails("update_security", {"instrument_id": 9999, "isin": "IE00B4L5Y983"})


def test_set_prices_then_list_them(db):
    etf = security(db)

    ok("set_security_prices", {"date": "2026-11-28", "prices": [{"instrument_id": etf.id, "price": 6.968}]})

    prices = ok("list_security_prices", {"instrument_id": etf.id})["result"]
    assert prices == [{"date": "2026-11-28", "price": 6.968, "source": "manual"}]
    assert db.exec(select(InstrumentPrice)).one().price == Decimal("6.968")


def test_future_price_is_refused(db):
    etf = security(db)
    assert "futur" in fails("set_security_prices", {"date": "2999-01-01", "prices": [{"instrument_id": etf.id, "price": 1}]})


def test_statement_sets_units_and_price(db):
    account = pea(db)
    etf = security(db)

    portfolio = ok("save_portfolio_statement", {
        "account_id": account.id, "date": "2026-11-20",
        "lines": [{"instrument_id": etf.id, "quantity": 50, "price": 7, "cost": 300}],
    })

    [line] = portfolio["lines"]
    assert line["quantity"] == 50 and line["value"] == 350 and line["cost"] == 300


def test_a_first_statement_warns_that_it_is_no_gain(db):
    """The units add to the net worth, but neither to the gains nor against the cash (I-333)."""
    account = pea(db)
    etf = security(db)
    first = {"account_id": account.id, "date": "2026-11-20", "lines": [{"instrument_id": etf.id, "quantity": 50, "price": 7}]}

    [warning] = ok("save_portfolio_statement", first)["warnings"]
    assert etf.name in warning and "buy" in warning

    # The units are held now: saving again, or counting more of them, is no starting position.
    assert "warnings" not in ok("save_portfolio_statement", first)
    later = {**first, "date": "2026-11-21", "lines": [{"instrument_id": etf.id, "quantity": 55}]}
    assert "warnings" not in ok("save_portfolio_statement", later)


def test_a_single_first_statement_warns_too(db):
    account = pea(db)
    etf = security(db)
    line = {"account_id": account.id, "instrument_id": etf.id, "date": "2026-11-20", "quantity": 5}

    assert "buy" in ok("add_portfolio_operation", {**line, "kind": "statement"})["warning"]
    assert "warning" not in ok("add_portfolio_operation", {**line, "kind": "statement", "quantity": 6, "date": "2026-11-21"})
    assert "warning" not in ok("add_portfolio_operation", {**line, "kind": "buy", "unit_price": 7, "date": "2026-11-22"})


def test_portfolio_accounts_list(db):
    account = pea(db)
    make_account(db, "Courant")

    rows = ok("list_portfolio_accounts")["result"]

    assert [row["account_id"] for row in rows] == [account.id]


def test_create_transaction_with_category(db):
    account = pea(db)
    regul = make_category(db, "Bourse Régulation")

    created = ok("create_transaction", {
        "account_id": account.id, "date": "2026-11-29", "amount": -5136.33,
        "payee": "regule", "category_id": regul.id, "memo": "achats saisis",
    })

    assert created["amount"] == -5136.33 and created["category_path"] == "Bourse Régulation"
    saved = reload(db, Transaction, created["id"])
    assert saved.category_source == "manual" and saved.memo == "achats saisis"


def test_create_transaction_on_closed_account_is_refused(db):
    account = make_account(db, "Vieux", is_closed=True)
    message = fails("create_transaction", {"account_id": account.id, "date": "2026-11-29", "amount": -1, "payee": "x"})
    assert "clos" in message


def test_list_portfolio_gains_matches_the_journal(db):
    """The Variations view for Claude: the same lines as the screen, with their totals."""
    from backend.services import portfolio_gains

    account = pea(db, cash=5000)
    etf = security(db)
    ok("add_portfolio_operation", {
        "account_id": account.id, "instrument_id": etf.id, "date": "2026-11-02",
        "kind": "buy", "quantity": 100, "unit_price": 10,
    })
    add(db, InstrumentPrice(instrument_id=etf.id, date=date(2026, 11, 10), price=Decimal("11"), source="manual"))
    add(db, InstrumentPrice(instrument_id=etf.id, date=date(2026, 11, 20), price=Decimal("10.5"), source="manual"))

    result = ok("list_portfolio_gains", {"account_ids": [account.id], "date_from": "2026-11-01", "date_to": "2026-11-30"})

    journal = portfolio_gains.gains_journal(db, [account.id], date(2026, 11, 1), date(2026, 11, 30))
    assert result["count"] == len(journal) >= 2
    assert result["truncated"] is False
    effects = [float(event["effect"]) for event in journal]
    assert result["totals"]["gains"] == pytest.approx(sum(e for e in effects if e > 0))
    assert result["totals"]["losses"] == pytest.approx(sum(e for e in effects if e < 0))
    assert result["totals"]["net"] == pytest.approx(result["totals"]["gains"] + result["totals"]["losses"])
    assert result["totals"]["gains"] == pytest.approx(100)
    first = result["events"][0]
    assert first["instrument_id"] == etf.id
    assert first["instrument_name"] == "iShares MSCI World"
    assert "instrument" not in first

    short = ok("list_portfolio_gains", {"account_ids": [account.id], "date_from": "2026-11-01", "date_to": "2026-11-30", "limit": 1})
    assert len(short["events"]) == 1
    assert short["truncated"] is True
    assert short["count"] == result["count"]
    assert short["totals"] == result["totals"]


def test_list_portfolio_gains_is_a_read_tool():
    assert TOOL_KINDS["list_portfolio_gains"] == READ
