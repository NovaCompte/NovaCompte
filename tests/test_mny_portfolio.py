"""Securities of a Money import: the invented file of 25/11/2026, every damaged case, and a large base.

Each test goes through import_money_extract, so the row totals are checked every time
(read = imported + merged + set aside, otherwise ValueError).
"""

import random
import time
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, Instrument, InstrumentPrice, PortfolioOperation, Transaction
from backend.services import mny_import, portfolio_engine
from backend.services.balances import compute_account_balance
from backend.services.portfolio_service import account_portfolio

NO_DATE = "+10000-02-28T00:00"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _trn(htrn, hacct, amt, day, act=None, hsec=None, link=None, **extra):
    row = {"htrn": htrn, "hacct": hacct, "amt": amt, "dt": f"{day}T00:00", "frq": -1, "grftt": 0, "cs": 0}
    for key, value in (("act", act), ("hsec", hsec), ("hacctLink", link)):
        if value is not None:
            row[key] = value
    row.update(extra)
    return row


def _inv(htrn, qty=None, price=None, fees=0.0):
    row = {"htrn": htrn, "amtCmn": fees}
    if qty is not None:
        row["qty"] = qty
    if price is not None:
        row["dPrice"] = price
    return row


def _base(**tables):
    """One current account (2), one investment account (3) with its cash account (4), one stock (5)."""
    result = {
        "ACCT": [
            {"hacct": 2, "at": 0, "szFull": "Compte courant", "amtOpen": 10000.0, "dtOpen": NO_DATE, "hcrnc": 44},
            {"hacct": 3, "at": 5, "hacctRel": 4, "szFull": "CT essai", "amtOpen": 0.0, "dtOpen": NO_DATE, "hcrnc": 44, "fWatch": False},
            {"hacct": 4, "at": 0, "hacctRel": 3, "szFull": "CT essai (Liquidités)", "amtOpen": 5000.0, "dtOpen": NO_DATE, "hcrnc": 44},
        ],
        "CRNC": [{"hcrnc": 44, "szIsoCode": "EUR"}, {"hcrnc": 45, "szIsoCode": "USD"}],
        "CAT": [
            {"hcat": 130, "nLevel": 0, "szFull": "REVENUS"}, {"hcat": 131, "nLevel": 0, "szFull": "DÉPENSES"},
            {"hcat": 132, "nLevel": 1, "hcatParent": 130, "szFull": "Placements"},
            {"hcat": 133, "nLevel": 2, "hcatParent": 132, "szFull": "Dividendes"},
            {"hcat": 136, "nLevel": 2, "hcatParent": 132, "szFull": "Intérêts"},
            {"hcat": 256, "nLevel": 1, "hcatParent": 131, "szFull": "Frais bancaires"},
            {"hcat": 170, "nLevel": 1, "hcatParent": 131, "szFull": "Internet"},
        ],
        "PAY": [], "TRN": [], "TRN_SPLIT": [], "TRN_XFER": [], "TRN_INV": [], "LOT": [], "SEC_SPLIT": [],
        "SEC": [
            {"hsec": 4, "szFull": "*Cash*", "sct": 9}, {"hsec": 1, "szFull": "CAC 40", "sct": 7},
            {"hsec": 5, "szFull": "Action A", "szSymbol": "FR0000120073", "sct": 1, "hcrnc": 44},
            {"hsec": 6, "szFull": "Fond B", "sct": 4, "hcrnc": 44},
        ],
        "SP": [{"hsp": 1, "hsec": 5, "dt": "2026-11-20T00:00", "dPrice": 11.0}],
    }
    result.update(tables)
    return result


def _pair(htrn, day, cash, act, hsec=5, **extra):
    """Securities row (3) and its cash row (4): (rows, link). cash is the effect on the cash."""
    return (
        [_trn(htrn, 3, -cash, day, act, hsec, 4, **extra), _trn(htrn + 1, 4, cash, day, act, hsec, 3)],
        {"htrnFrom": htrn + 1, "htrnLink": htrn},
    )


def _with(pairs, inv=(), extra_rows=(), **tables):
    rows = [row for pair, _ in pairs for row in pair] + list(extra_rows)
    return _base(TRN=rows, TRN_XFER=[link for _, link in pairs], TRN_INV=list(inv), **tables)


def _run(session, tables):
    summary = mny_import.import_money_extract(session, tables)
    rows = summary["rows"]
    assert rows["read"] == rows["imported"] + rows["merged"] + rows["set_aside"] == len(tables["TRN"])
    for account in session.exec(select(Account).where(Account.has_portfolio.is_(True))).all():
        journal = session.exec(select(PortfolioOperation).where(PortfolioOperation.account_id == account.id)).all()
        portfolio_engine.replay(journal)  # never an impossible journal
    return summary


def _account(session, name="CT essai"):
    return session.exec(select(Account).where(Account.name == name)).one()


def _portfolio(session, name="CT essai"):
    return account_portfolio(session, _account(session, name).id)


def _units(session):
    return {line["instrument"]["name"]: line["quantity"] for line in _portfolio(session)["lines"]}


def _messages(summary):
    return [issue["message"] for issue in summary["portfolio"]["issues"]]


def _reasons(summary):
    return {item["reason"]: item["count"] for item in summary["rows"]["reasons"]}


def _checked(summary):
    return [check["ok"] for check in summary["portfolio"]["checks"]]


def _statuses(summary):
    return [check["status"] for check in summary["portfolio"]["checks"]]


# ---- The invented Money file (values read from the real extraction) ----


def _essay():
    """Every activity seen in Money; Money itself shows 5 227.00 for the account."""
    pairs = [
        _pair(6, "2026-09-02", -1002.0, 1), _pair(8, "2026-09-03", -617.28, 1, 6), _pair(10, "2026-09-04", -491.0, 1, 7),
        _pair(12, "2026-09-05", 129.0, 2), _pair(14, "2026-09-06", 21.0, 3, hcat=134), _pair(16, "2026-09-06", 22.0, 4, 7),
        _pair(18, "2026-09-06", 23.0, 6), _pair(20, "2026-09-06", -24.0, 7, hcat=170), _pair(22, "2026-09-06", 25.0, 8),
        _pair(27, "2026-11-25", -490.0, 1, 8),
    ]
    tables = _with(
        pairs,
        inv=[
            _inv(6, 100.0, 10.0, 2.0), _inv(8, 12.3456, 50.0), _inv(10, 5.0, 98.0, 1.0), _inv(12, 11.0, 12.0, 3.0),
            _inv(24, 1.0, 1.0, 1.0), _inv(25, 7.0, 11.0), _inv(26, 3.0), _inv(27, 5.0, 98.0),
        ],
        extra_rows=[
            _trn(4, 2, -5000.0, "2026-09-01", link=4), _trn(5, 4, 5000.0, "2026-09-01", link=2),
            _trn(24, 3, -2.0, "2026-09-06", 9, 5), _trn(25, 3, 77.0, "2026-11-25", 12, 5), _trn(26, 3, 0.0, "2026-11-25", 13, 5),
        ],
        SP=[
            {"hsp": index, "hsec": hsec, "dt": f"{day}T00:00", "dPrice": price}
            for index, (hsec, day, price) in enumerate([
                (5, "2026-09-02", 10.0), (6, "2026-09-03", 50.0), (7, "2026-09-04", 98.0), (5, "2026-09-05", 12.0),
                (5, "2026-09-06", 1.0), (5, "2026-11-25", 11.0), (8, "2026-11-25", 98.0),
            ])
        ],
        LOT=[
            {"hacct": 3, "hsec": 5, "qty": qty, "lott": lott, "dtOpen": "2026-09-02T00:00"}
            for qty, lott in ((86.0, 0), (1.0, 0), (7.0, 0), (11.0, 1), (3.0, 1))
        ],
    )
    tables["ACCT"][2]["amtOpen"] = 0.0
    tables["TRN_XFER"].append({"htrnFrom": 5, "htrnLink": 4})
    tables["SEC"] += [{"hsec": 7, "szFull": "Obligation C", "sct": 4}, {"hsec": 8, "szFull": "Oblig D", "sct": 4}]
    return tables


def test_invented_file_is_worth_the_same_as_in_money(session):
    summary = _run(session, _essay())
    portfolio = _portfolio(session)
    assert (portfolio["total"], portfolio["cash"]) == (D("5227.00"), D("2595.72"))
    assert _units(session) == {"Action A": D(94), "Fond B": D("12.3456"), "Obligation C": D(5), "Oblig D": D(5)}
    assert summary["portfolio"]["issues"] == [] and summary["rows"]["set_aside"] == 0
    assert _checked(summary) == [True]
    assert compute_account_balance(session, _account(session)) == pytest.approx(5227.0)


def test_invented_file_incomes_are_incomes_and_trades_are_not(session):
    _run(session, _essay())
    names = {category.id: category.name for category in session.exec(select(Category)).all()}
    found = {
        (row.payee, row.amount, names[row.category_id])
        for row in session.exec(select(Transaction).where(Transaction.category_id.is_not(None))).all()
    }
    assert found == {
        ("Dividende Action A", 21.0, "Dividendes"), ("Intérêts Obligation C", 22.0, "Intérêts"),
        ("Autre revenu Action A", 23.0, "Autres revenus"), ("Frais Action A", -24.0, "Frais bancaires"),
    }
    others = session.exec(select(Transaction).where(Transaction.category_id.is_(None))).all()
    assert all(row.is_transfer for row in others)  # the 5 000 both ways, and the capital returned
    assert sorted(row.amount for row in others) == [-5000.0, 25.0, 5000.0]


def test_cost_follows_buys_sales_and_returned_capital(session):
    _run(session, _essay())
    stock = next(line for line in _portfolio(session)["lines"] if line["instrument"]["name"] == "Action A")
    # 1002 bought, 11 of 100 sold (891.78 left), 25 returned, 2 reinvested: 868.78 for 90 units;
    # 7 added for 77 (945.78 for 97), 3 removed.
    assert stock["cost"] == D("916.53")


def test_c153_reinvested_interest_adds_units_at_their_cost_without_cash(session):
    # Read on the test file on 28/11/2026: act 10, negative amount, no cash row, like act 9.
    tables = _essay()
    tables["TRN"].append(_trn(31, 3, -35.0, "2026-11-18", 10, 6))
    tables["TRN_INV"].append(_inv(31, 2.5, 14.0))
    summary = _run(session, tables)
    fund = next(line for line in _portfolio(session)["lines"] if line["instrument"]["name"] == "Fond B")
    assert (fund["quantity"], fund["cost"]) == (D("14.8456"), D("652.28"))
    assert _portfolio(session)["cash"] == D("2595.72")
    assert summary["portfolio"]["issues"] == [] and summary["rows"]["set_aside"] == 0
    assert _checked(summary) == [True]


def test_c149_split_is_told_and_leaves_the_units_as_money_does(session):
    # Read on the test file on 28/11/2026: SEC_SPLIT holds the ratio, a row of SP without price
    # ties it to its security (hss), and Money keeps the units and the lots unchanged.
    tables = _essay()
    tables["SEC_SPLIT"] = [{"hss": 1, "cshrPre": 1, "cshrPost": 2, "dtRecord": "2026-11-15T00:00", "fFractSplit": False}]
    tables["SP"].append({"hsp": 99, "hsec": 5, "dt": "2026-11-15T00:00", "src": 0, "hss": 1})
    summary = _run(session, tables)
    assert _units(session)["Action A"] == D(94)
    assert _messages(summary) == [
        "Division (2 pour 1) enregistrée dans Money : comme Money, le nombre de parts n'est pas changé. "
        "Vérifiez-le sur un relevé et corrigez-le par un relevé s'il le faut."
    ]
    assert summary["portfolio"]["issues"][0]["date"] == date(2026, 11, 15)
    assert _checked(summary) == [True]


def test_accounts_are_merged_and_investment_type_needs_no_name(session):
    tables = _essay()
    tables["ACCT"][1]["szFull"] = "Mon compte"
    summary = _run(session, tables)
    assert summary["accounts"] == 2
    account = _account(session, "Mon compte")
    assert (account.type, account.availability, account.has_portfolio) == ("titres", "invested", True)
    transfer = session.exec(select(Transaction).where(Transaction.external_id == "mny:4")).one()
    other = session.get(Transaction, transfer.linked_transaction_id)
    assert (other.account_id, transfer.transfer_target_name) == (account.id, "Mon compte")


@pytest.mark.parametrize(("name", "kind"), [
    ("PER Boursorama", ("per", "locked")),
    ("Linxea AV", ("assurance_vie", "invested")),
    ("CT Bourse", ("titres", "invested")),
    ("Compte titres", ("titres", "invested")),
    ("Compte-Titres X", ("titres", "invested")),
    ("CTO", ("titres", "invested")),
    ("PERCOL", ("per", "locked")),
    ("PEI", ("pee", "locked")),
])
def test_c144_names_of_investments(name, kind):
    """An investment name gives its precise type (I-097), "titres" when it names no product."""
    assert mny_import.account_kind({"at": 0, "szFull": name}) == kind


@pytest.mark.parametrize("name", ["Compte av. Foch", "Percussions", "Compte personnel", "Contact", "Aventure"])
def test_c144_other_names(name):
    assert mny_import.account_kind({"at": 0, "szFull": name})[0] == "courant"


# ---- Where the cash is ----


def test_buy_without_cash_row_is_a_statement_with_its_cost(session):
    summary = _run(session, _base(TRN=[_trn(1, 3, 101.0, "2026-01-05", 1, 5)], TRN_INV=[_inv(1, 10.0, 10.0, 1.0)]))
    line = _portfolio(session)["lines"][0]
    assert (line["quantity"], line["cost"], _portfolio(session)["cash"]) == (D(10), D("101.00"), D(5000))
    assert _checked(summary) == [True]


def test_buy_paid_by_another_account_keeps_the_transfer(session):
    tables = _base(
        TRN=[_trn(1, 3, 101.0, "2026-01-05", 1, 5, 2), _trn(2, 2, -101.0, "2026-01-05", 1, 5, 3)],
        TRN_XFER=[{"htrnFrom": 2, "htrnLink": 1}], TRN_INV=[_inv(1, 10.0, 10.0, 1.0)],
    )
    summary = _run(session, tables)
    assert _portfolio(session)["cash"] == D(5000) and _units(session) == {"Action A": D(10)}
    paid = session.exec(select(Transaction).where(Transaction.external_id == "mny:2")).one()
    assert paid.is_transfer and session.get(Transaction, paid.linked_transaction_id).amount == 101.0
    assert session.exec(select(PortfolioOperation)).one().kind == "buy"
    assert _checked(summary) == [True]


def test_dividend_paid_to_another_account_is_an_income_and_a_transfer(session):
    tables = _base(
        TRN=[_trn(1, 3, -21.0, "2026-01-05", 3, 5, 2), _trn(2, 2, 21.0, "2026-01-05", 3, 5, 3)],
        TRN_XFER=[{"htrnFrom": 2, "htrnLink": 1}],
    )
    summary = _run(session, tables)
    income = session.exec(select(Transaction).where(Transaction.category_id.is_not(None))).one()
    assert (income.amount, income.account_id, income.instrument_id) == (21.0, _account(session).id, 1)
    assert _portfolio(session)["cash"] == D(5000) and _checked(summary) == [True]
    assert compute_account_balance(session, _account(session, "Compte courant")) == 10021.0


def test_lost_link_is_found_again_by_account_date_and_amount(session):
    rows, _ = _pair(1, "2026-01-05", -101.0, 1)
    summary = _run(session, _base(TRN=rows, TRN_INV=[_inv(1, 10.0, 10.0, 1.0)]))
    assert session.exec(select(PortfolioOperation)).one().kind == "buy"
    assert _portfolio(session)["cash"] == D(4899) and _checked(summary) == [True]


def test_two_possible_cash_rows_are_not_guessed(session):
    rows, _ = _pair(1, "2026-01-05", -101.0, 1)
    rows.append(_trn(3, 4, -101.0, "2026-01-05", 1, 5, 3))
    summary = _run(session, _base(TRN=rows, TRN_INV=[_inv(1, 10.0, 10.0, 1.0)]))
    assert _portfolio(session)["cash"] == D(4798) and _units(session) == {"Action A": D(10)}
    assert sum("sans mouvement de titre" in text for text in _messages(summary)) == 2


def test_cash_row_without_its_security_stays_neutral(session):
    summary = _run(session, _base(TRN=[_trn(2, 4, -101.0, "2026-01-05", 1, 5, 3)]))
    row = session.exec(select(Transaction)).one()
    assert (row.amount, row.is_transfer, row.category_id) == (-101.0, True, None)
    assert "sans mouvement de titre" in _messages(summary)[0] and _checked(summary) == [True]


def test_money_moved_to_the_own_cash_account_disappears(session):
    tables = _base(
        TRN=[_trn(1, 3, 50.0, "2026-01-05", link=4), _trn(2, 4, -50.0, "2026-01-05", link=3)],
        TRN_XFER=[{"htrnFrom": 2, "htrnLink": 1}],
    )
    summary = _run(session, tables)
    assert summary["rows"]["merged"] == 2 and session.exec(select(Transaction)).all() == []
    assert _checked(summary) == [True]


# ---- Links between accounts ----


@pytest.mark.parametrize(("related", "back"), [(99, 3), (3, 3), (4, None), (4, 2), (None, 3)])
def test_bad_account_link_leaves_the_cash_account_apart(session, related, back):
    tables = _base(TRN=[_trn(1, 2, -50.0, "2026-01-05", link=4), _trn(2, 4, 50.0, "2026-01-05", link=2)])
    tables["ACCT"][1]["hacctRel"] = related
    tables["ACCT"][2]["hacctRel"] = back
    summary = _run(session, tables)
    assert summary["accounts"] == 3
    assert compute_account_balance(session, _account(session, "CT essai (Liquidités)")) == 5050.0
    assert _portfolio(session)["cash"] == D(0)


def test_cash_account_claimed_twice_is_merged_once(session):
    tables = _base()
    tables["ACCT"].append({"hacct": 8, "at": 5, "hacctRel": 4, "szFull": "Autre CT", "amtOpen": 0.0, "dtOpen": NO_DATE})
    _run(session, tables)
    assert (_portfolio(session)["cash"], _portfolio(session, "Autre CT")["cash"]) == (D(5000), D(0))


def test_duplicate_account_is_created_once(session):
    tables = _base()
    tables["ACCT"].append(dict(tables["ACCT"][0]))
    assert _run(session, tables)["accounts"] == 2


# ---- Damaged movements: cash and units stay right, and the case is told ----


def test_sale_before_its_buy_never_stops_the_import(session):
    pairs = [_pair(1, "2026-01-05", 60.0, 2), _pair(3, "2026-01-06", -100.0, 1)]
    summary = _run(session, _with(pairs, [_inv(1, 5.0, 12.0), _inv(3, 10.0, 10.0)]))
    assert _portfolio(session)["cash"] == D(4960)
    assert "Vente reprise comme un relevé." in _messages(summary)
    assert _checked(summary) == [False]  # Money says 5, the import 10: shown, not hidden


def test_lots_decide_the_number_of_units(session):
    lots = [{"hacct": 3, "hsec": 5, "qty": 20.0, "lott": 0, "dtOpen": "2026-03-01T00:00"}]
    summary = _run(session, _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 10.0)], LOT=lots))  # a split
    assert _units(session) == {"Action A": D(20)}
    assert "Nombre de parts corrigé d'après Money : 10 devient 20." in _messages(summary)
    assert _checked(summary) == [True]
    assert session.exec(select(PortfolioOperation).where(PortfolioOperation.kind == "statement")).one().date == date(2026, 3, 1)


def test_holding_known_only_by_its_lots(session):
    lots = [{"hacct": 3, "hsec": 6, "qty": 2.5, "lott": 0}]
    summary = _run(session, _base(LOT=lots))
    assert _units(session) == {"Fond B": D("2.5")} and len(_messages(summary)) == 1


def test_unreadable_lot_is_told_and_changes_nothing(session):
    lots = [{"hacct": 3, "hsec": 5, "qty": float("nan"), "lott": 0}]
    summary = _run(session, _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 10.0)], LOT=lots))
    assert _units(session) == {"Action A": D(10)}
    assert "Lots illisibles dans Money : nombre de parts non contrôlé." in _messages(summary)


def test_add_and_sale_the_same_day(session):
    rows, link = _pair(2, "2026-01-05", 60.0, 2)
    tables = _with([(rows, link)], [_inv(1, 10.0, 10.0), _inv(2, 5.0, 12.0)], [_trn(1, 3, 100.0, "2026-01-05", 12, 5)])
    summary = _run(session, tables)
    assert _units(session) == {"Action A": D(5)} and _portfolio(session)["cash"] == D(5060)
    assert _checked(summary) == [True]


@pytest.mark.parametrize("quantity", [None, 0.0, float("nan"), float("inf"), 1e30, -4.0, "abc"])
def test_bad_quantity_keeps_the_cash(session, quantity):
    summary = _run(session, _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, quantity, 10.0)]))
    assert _portfolio(session)["cash"] == D(4900) and _units(session) == {}
    assert summary["rows"]["set_aside"] == 1 and any("seul l'argent est repris" in text for text in _messages(summary))


def test_zero_quantity_without_cash_is_the_watch_list(session):
    summary = _run(session, _base(TRN=[_trn(1, 3, 0.0, "2026-01-05", 1, 5)], TRN_INV=[_inv(1, 0.0, 10.0)]))
    assert _reasons(summary) == {"Liste de suivi ou quantité absente": 1} and summary["portfolio"]["issues"] == []


@pytest.mark.parametrize("price", [None, float("nan"), -3.0, 1e40, 99.0])
def test_bad_price_is_taken_from_the_cash(session, price):
    summary = _run(session, _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 8.0, price)]))
    assert _portfolio(session)["cash"] == D(4900) and _units(session) == {"Action A": D(8)}
    assert session.exec(select(PortfolioOperation)).one().unit_price == D("12.5")
    assert _checked(summary) == [True]


def test_tiny_quantity_never_breaks_the_arithmetic(session):
    _run(session, _with([_pair(1, "2026-01-05", -900000000.0, 1)], [_inv(1, 0.0000000001, 1.0)]))
    assert _portfolio(session)["cash"] == D("-899995000.00")


@pytest.mark.parametrize("act", [None, 5, 11, 14, 99, "x"])
def test_unknown_activity_keeps_the_cash(session, act):
    rows, link = _pair(1, "2026-01-05", 40.0, 1)
    rows[0]["act"] = act
    summary = _run(session, _with([(rows, link)]))
    assert _portfolio(session)["cash"] == D(5040) and _reasons(summary) == {"Activité Money inconnue": 1}
    assert session.exec(select(Transaction)).one().is_transfer


@pytest.mark.parametrize("day", ["+10000-02-28", "2026-02-31", "0000-00-00", "", "n'importe", "9999-01-01"])
def test_bad_date_of_the_movement_is_replaced_by_the_one_of_the_cash(session, day):
    rows, link = _pair(1, "2026-01-05", -100.0, 1)
    rows[0]["dt"] = day
    summary = _run(session, _with([(rows, link)], [_inv(1, 10.0, 10.0)]))
    assert _units(session) == {"Action A": D(10)} and _checked(summary) == [True]


def test_bad_date_everywhere_is_left_out_with_its_reason(session):
    rows, link = _pair(1, "2026-02-31", -100.0, 1)
    summary = _run(session, _with([(rows, link)], [_inv(1, 10.0, 10.0)]))
    assert _reasons(summary) == {"Date absente ou impossible": 2} and _units(session) == {}
    assert _checked(summary) == [False]


def test_unknown_security_is_created_and_told(session):
    summary = _run(session, _with([_pair(1, "2026-01-05", -100.0, 1, 77)], [_inv(1, 10.0, 10.0)]))
    assert _units(session) == {"Titre Money 77": D(10)}
    assert "Titre introuvable dans Money : créé sous un nom provisoire." in _messages(summary)


def test_index_and_internal_security_are_never_held(session):
    tables = _base(TRN=[_trn(1, 3, 5.0, "2026-01-05", 1, 1), _trn(2, 3, 5.0, "2026-01-05", 1, 4)], TRN_INV=[_inv(1, 1.0, 5.0), _inv(2, 1.0, 5.0)])
    summary = _run(session, tables)
    assert _units(session) == {} and summary["rows"]["set_aside"] == 2


def test_amounts_that_differ_follow_the_cash(session):
    rows, link = _pair(1, "2026-01-05", -100.0, 1)
    rows[0]["amt"] = 90.0
    summary = _run(session, _with([(rows, link)], [_inv(1, 10.0, 10.0)]))
    assert _portfolio(session)["cash"] == D(4900) and _checked(summary) == [True]
    assert any("même montant" in text for text in _messages(summary))


@pytest.mark.parametrize("amount", [float("nan"), float("inf"), 1e30, "abc"])
def test_unreadable_bank_amount_is_left_out(session, amount):
    summary = _run(session, _base(TRN=[_trn(1, 2, amount, "2026-01-05"), _trn(2, 2, 5.0, "2026-01-05")]))
    assert _reasons(summary) == {"Montant illisible": 1} and summary["transactions"] == 1


def test_duplicate_row_counts_once(session):
    row = _trn(1, 2, -5.0, "2026-01-05")
    summary = _run(session, _base(TRN=[row, dict(row)]))
    assert summary["transactions"] == 1 and _reasons(summary) == {"Doublon (même numéro Money)": 1}


def test_cash_row_linked_to_two_movements_is_used_once(session):
    rows, link = _pair(1, "2026-01-05", -100.0, 1)
    rows.append(_trn(3, 3, 100.0, "2026-01-05", 1, 5, 4))
    tables = _base(TRN=rows, TRN_XFER=[link, {"htrnFrom": 2, "htrnLink": 3}], TRN_INV=[_inv(1, 10.0, 10.0), _inv(3, 10.0, 10.0)])
    _run(session, tables)
    assert _portfolio(session)["cash"] == D(4900) and _units(session) == {"Action A": D(20)}


def test_two_securities_rows_linked_together_move_no_cash(session):
    tables = _base(
        TRN=[_trn(1, 3, 100.0, "2026-01-05", 1, 5, 3), _trn(2, 3, -100.0, "2026-01-06", 2, 5, 3)],
        TRN_XFER=[{"htrnFrom": 1, "htrnLink": 2}], TRN_INV=[_inv(1, 10.0, 10.0), _inv(2, 4.0, 25.0)],
    )
    summary = _run(session, tables)
    assert _portfolio(session)["cash"] == D(5000) and _units(session) == {"Action A": D(6)} and _checked(summary) == [True]


def test_foreign_account_is_told_and_holds_no_security(session):
    tables = _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 10.0)])
    tables["ACCT"][1]["hcrnc"] = 45
    summary = _run(session, tables)
    account = _account(session)
    assert (account.currency, account.has_portfolio) == ("USD", False)
    assert "Compte en USD : ses titres ne sont pas repris." in _messages(summary)
    assert _reasons(summary) == {"Titre d'un compte en devise": 1}


def test_foreign_security_is_held_at_its_cost(session):
    tables = _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 11.0)])
    tables["SEC"][2]["hcrnc"] = 45
    summary = _run(session, tables)
    line = _portfolio(session)["lines"][0]
    assert (line["value"], line["priced"], _portfolio(session)["cash"]) == (D("100.00"), False, D(4900))
    assert any("Titre en USD" in text for text in _messages(summary))


def test_watch_list_account_is_not_created(session):
    tables = _base(TRN=[_trn(1, 3, 0.0, "2026-01-05", 1, 5)])
    tables["ACCT"][1]["fWatch"] = True
    summary = _run(session, tables)
    assert _reasons(summary) == {"Liste de suivi": 1} and summary["accounts"] == 2


def test_same_isin_twice_is_kept_once(session):
    tables = _with([_pair(1, "2026-01-05", -10.0, 1, 5), _pair(3, "2026-01-05", -10.0, 1, 6)], [_inv(1, 1.0, 10.0), _inv(3, 1.0, 10.0)])
    tables["SEC"][3]["szSymbol"] = " fr0000120073 "
    summary = _run(session, tables)
    assert [row.isin for row in session.exec(select(Instrument)).all()] == ["FR0000120073", None]
    assert any("ISIN" in text for text in _messages(summary))


def test_other_symbol_is_kept_and_badly_encoded_name_too(session):
    tables = _with([_pair(1, "2026-01-05", -10.0, 1)], [_inv(1, 1.0, 10.0)])
    tables["SEC"][2].update(szSymbol="FR:ALO", szFull="Soci�t� \x00 G\n" + "x" * 400)
    _run(session, tables)
    instrument = session.exec(select(Instrument)).one()
    assert instrument.symbol == "FR:ALO" and instrument.isin is None and len(instrument.name) <= 200


def test_prices_are_filtered_and_the_last_of_the_day_wins(session):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    prices = [
        {"hsp": 1, "hsec": 5, "dt": "2026-01-05T00:00", "dPrice": 10.0}, {"hsp": 3, "hsec": 5, "dt": "2026-01-05T00:00", "dPrice": 12.0},
        {"hsp": 2, "hsec": 5, "dt": "2026-01-05T00:00", "dPrice": 11.0}, {"hsp": 4, "hsec": 5, "dt": f"{tomorrow}T00:00", "dPrice": 1.0},
        {"hsp": 5, "hsec": 5, "dt": NO_DATE, "dPrice": 1.0}, {"hsp": 6, "hsec": 5, "dt": "2026-01-06T00:00", "dPrice": float("inf")},
        {"hsp": 7, "hsec": 5, "dt": "2026-01-07T00:00", "dPrice": -1.0}, {"hsp": 8, "hsec": 5, "dt": "2026-01-08T00:00"},
        {"hsp": 9, "hsec": 1, "dt": "2026-01-08T00:00", "dPrice": 7000.0},
    ]
    summary = _run(session, _with([_pair(1, "2026-01-05", -10.0, 1)], [_inv(1, 1.0, 10.0)], SP=prices))
    price = session.exec(select(InstrumentPrice)).one()
    assert (price.price, price.source) == (D(12), "money")
    assert sum(item["count"] for item in summary["portfolio"]["prices_aside"]) == 8


def test_ten_decimals_are_exact(session):
    _run(session, _with([_pair(1, "2026-01-05", -33.33, 1)], [_inv(1, 12.3456789012, 2.6997)]))
    assert _units(session) == {"Action A": D("12.3456789012")} and _portfolio(session)["cash"] == D("4966.67")


# ---- Found by the independent review ----


@pytest.mark.parametrize("none", [None, -1])
@pytest.mark.parametrize(("act", "effect"), [(7, -24.0), (4, 30.0)])
def test_fee_or_interest_of_the_account_itself_is_not_an_internal_transfer(session, none, act, effect):
    summary = _run(session, _with([_pair(1, "2026-01-05", effect, act, none)]))
    assert _portfolio(session)["cash"] == D(5000) + D(str(effect)) and _statuses(summary) == ["same"]
    row = session.exec(select(Transaction)).one()
    assert (row.amount, row.is_transfer, row.category_id is not None) == (effect, False, True)


@pytest.mark.parametrize(("act", "hsec", "inv"), [(30, 5, []), (1, 4, [_inv(1, 1.0, 1000.0)]), (1, 5, []), (1, 5, [_inv(1, -3.0, 5.0)])])
def test_payment_not_understood_stays_as_cash_and_is_never_the_same_as_money(session, act, hsec, inv):
    tables = _base(
        TRN=[_trn(1, 3, 1000.0, "2026-01-05", act, hsec, 2), _trn(2, 2, -1000.0, "2026-01-05", act, hsec, 3)],
        TRN_XFER=[{"htrnFrom": 2, "htrnLink": 1}], TRN_INV=inv,
    )
    summary = _run(session, tables)
    assert _portfolio(session)["cash"] == D(6000)
    assert len(_messages(summary)) == 1 and _statuses(summary) == ["different"]


def test_shares_moved_between_two_accounts_move_no_cash(session):
    tables = _with([_pair(1, "2026-01-05", -50.0, 1)], [_inv(1, 5.0, 10.0), _inv(3, 5.0), _inv(4, 5.0, 10.0)], [
        _trn(3, 3, -50.0, "2026-02-05", 13, 5, 8), _trn(4, 8, 50.0, "2026-02-05", 12, 5, 3),
    ])
    tables["ACCT"].append({"hacct": 8, "at": 5, "szFull": "PEA", "amtOpen": 0.0, "dtOpen": NO_DATE})
    tables["TRN_XFER"].append({"htrnFrom": 3, "htrnLink": 4})
    summary = _run(session, tables)
    assert _portfolio(session)["cash"] == D(4950) and _portfolio(session)["lines"] == []
    other = _portfolio(session, "PEA")
    assert other["cash"] == D(0) and other["lines"][0]["quantity"] == D(5)
    assert _statuses(summary) == ["same", "same"]


def test_units_added_and_paid_by_another_account(session):
    tables = _base(
        TRN=[_trn(1, 3, 77.0, "2026-01-05", 12, 5, 2), _trn(2, 2, -77.0, "2026-01-05", 12, 5, 3)],
        TRN_XFER=[{"htrnFrom": 2, "htrnLink": 1}], TRN_INV=[_inv(1, 7.0, 11.0)],
    )
    summary = _run(session, tables)
    assert _portfolio(session)["cash"] == D(5000) and _units(session) == {"Action A": D(7)}
    assert _statuses(summary) == ["same"]


def _split_cash(act, parts, inv):
    """A split of the cash account whose first part faces a securities row."""
    total = sum(parts)
    rows = [
        _trn(1, 3, -parts[0], "2026-01-05", act, 5, 4),
        _trn(10, 4, total, "2026-01-05", grftt=32),
        _trn(11, 4, parts[0], "2026-01-05", grftt=64, link=3),
        _trn(12, 4, parts[1], "2026-01-05", grftt=64, hcat=170),
    ]
    return _base(
        TRN=rows, TRN_XFER=[{"htrnFrom": 11, "htrnLink": 1}], TRN_INV=inv,
        TRN_SPLIT=[{"htrn": 11, "htrnParent": 10, "iSplit": 0}, {"htrn": 12, "htrnParent": 10, "iSplit": 1}],
    )


def test_buy_inside_a_split_is_not_an_expense(session):
    summary = _run(session, _split_cash(1, [-101.0, -5.0], [_inv(1, 10.0, 10.0, 1.0)]))
    assert session.exec(select(PortfolioOperation)).one().kind == "buy"
    assert _portfolio(session)["cash"] == D(4894) and _statuses(summary) == ["same"]
    assert session.exec(select(Transaction)).one().amount == -5.0


def test_dividend_inside_a_split_is_an_income(session):
    summary = _run(session, _split_cash(3, [21.0, -4.0], []))
    assert {row.amount for row in session.exec(select(Transaction)).all()} == {21.0, -4.0}
    assert _portfolio(session)["cash"] == D(5017) and _statuses(summary) == ["same"]


def test_buy_inside_a_split_of_another_account_is_told(session):
    tables = _split_cash(1, [-101.0, -5.0], [_inv(1, 10.0, 10.0, 1.0)])
    for row in tables["TRN"][1:]:
        row["hacct"] = 2
    tables["TRN"][0]["hacctLink"] = 2
    summary = _run(session, tables)
    assert _portfolio(session)["cash"] == D(5000) and _units(session) == {"Action A": D(10)}
    assert any("ventilée" in text for text in _messages(summary))


@pytest.mark.parametrize(("act", "hsec"), [(11, 5), (12, 4)])
def test_units_not_understood_are_listed_and_never_the_same_as_money(session, act, hsec):
    summary = _run(session, _base(TRN=[_trn(1, 3, 0.0, "2026-01-05", act, hsec)], TRN_INV=[_inv(1, 5.0)]))
    assert len(_messages(summary)) == 1 and _statuses(summary) == ["different"]


def test_float_noise_of_a_lot_is_not_a_difference(session):
    lots = [{"hacct": 3, "hsec": 5, "qty": 10.344999999999999, "lott": 0}]
    prices = [{"hsp": 1, "hsec": 5, "dt": "2026-11-20T00:00", "dPrice": 1.0}]
    summary = _run(session, _with([_pair(1, "2026-01-05", -10.35, 1)], [_inv(1, 10.345, 1.0)], LOT=lots, SP=prices))
    assert _statuses(summary) == ["same"]


def test_sub_cent_amounts_are_not_a_difference(session):
    rows = [_trn(1, 4, 0.0042, "2026-01-05"), _trn(2, 4, 0.0042, "2026-01-05")]
    assert _statuses(_run(session, _base(TRN=rows))) == ["same"]


@pytest.mark.parametrize("prices", [[], [{"hsp": 1, "hsec": 5, "dt": "2026-01-01T00:00", "dPrice": 9.0}]])
def test_without_a_recent_price_the_value_is_not_compared(session, prices):
    summary = _run(session, _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 10.0)], SP=prices))
    assert _statuses(summary) == ["partial"] and _checked(summary) == [False]


def test_foreign_security_is_not_a_difference(session):
    tables = _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 11.0)])
    tables["SEC"][2]["hcrnc"] = 45
    assert _statuses(_run(session, tables)) == ["partial"]


def test_foreign_cash_account_stays_apart_without_a_false_difference(session):
    tables = _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 10.0)])
    tables["ACCT"][2]["hcrnc"] = 45
    summary = _run(session, tables)
    assert summary["accounts"] == 3 and _statuses(summary) == ["same"]


def test_foreign_account_keeps_its_cash(session):
    tables = _base(
        TRN=[_trn(1, 3, 1000.0, "2026-01-05", link=2, hsec=-1), _trn(2, 2, -1000.0, "2026-01-05", link=3)],
        TRN_XFER=[{"htrnFrom": 2, "htrnLink": 1}],
    )
    tables["ACCT"][1]["hcrnc"] = 45
    assert _run(session, tables)["transfers_linked"] == 1


def test_unlinked_internal_transfer_counts_as_neutral(session):
    tables = _base(TRN=[_trn(1, 3, 50.0, "2026-01-05", link=4), _trn(2, 4, -50.0, "2026-01-05", link=3)])
    _run(session, tables)
    assert all(row.is_transfer for row in session.exec(select(Transaction)).all())


def test_watch_flag_never_hides_real_units(session):
    tables = _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 10.0)])
    tables["ACCT"][1]["fWatch"] = True
    _run(session, tables)
    assert _units(session) == {"Action A": D(10)}


def test_future_trade_is_not_a_false_difference(session):
    day = (date.today() + timedelta(days=5)).isoformat()
    summary = _run(session, _with([_pair(1, day, -100.0, 1)], [_inv(1, 10.0, 10.0)]))
    assert _statuses(summary) == ["partial"]


# ---- Older exports and missing tables ----


def test_older_export_still_imports_and_says_securities_are_missing(session):
    tables = _with([_pair(1, "2026-01-05", -100.0, 1)])
    for name in ("SP", "TRN_INV", "LOT", "SEC_SPLIT"):
        del tables[name]
    summary = _run(session, tables)
    assert summary["portfolio"]["status"] == "absent" and summary["accounts"] == 3
    assert summary["transfers_linked"] == 1 and _account(session).has_portfolio is False


@pytest.mark.parametrize("missing", ["SP", "LOT", "SEC_SPLIT", "SEC", "CRNC", "TRN_XFER"])
def test_any_other_table_may_be_missing(session, missing):
    tables = _with([_pair(1, "2026-01-05", -100.0, 1)], [_inv(1, 10.0, 10.0)])
    del tables[missing]
    _run(session, tables)
    assert list(_units(session).values()) == [D(10)] and _portfolio(session)["cash"] == D(4900)


def test_a_lost_row_stops_the_import(session, monkeypatch):
    monkeypatch.setattr(mny_import._RowLedger, "set_aside", lambda self, reason: None)
    with pytest.raises(ValueError):
        mny_import.import_money_extract(session, _base(TRN=[_trn(1, 99, -5.0, "2026-01-05")]))


REFUSED = (ValueError, KeyError, TypeError, AttributeError, ArithmeticError)
"""Errors the Import tab turns into "file not valid" (422), the current database untouched."""


@pytest.mark.parametrize("table", ["SP", "TRN_INV", "LOT", "SEC", "TRN", "TRN_XFER", "CRNC"])
@pytest.mark.parametrize("value", [None, [], {}, "x" * 2000, -1, 0, True, 1e308, float("nan")])
def test_any_odd_value_is_handled_or_refused(table, value):
    """Every column of some rows replaced in turn, one at a time: totals hold, or the file is refused."""
    reference = _essay()[table]
    for index in {0, len(reference) // 2, len(reference) - 1}:
        for column in reference[index]:
            tables = _essay()
            tables[table][index][column] = value
            engine = create_engine("sqlite://")
            SQLModel.metadata.create_all(engine)
            with Session(engine) as session:
                try:
                    _run(session, tables)
                except REFUSED:
                    pass


# ---- Large base ----


def test_twenty_years_twenty_accounts_two_hundred_securities(session):
    """Totals equal to a count kept apart while generating, and a duration that stays bearable."""
    rng = random.Random(7)
    tables = _base(LOT=[])
    tables["ACCT"] = [tables["ACCT"][0]]
    tables["SEC"] = [{"hsec": 100 + index, "szFull": f"Titre {index}", "sct": 4} for index in range(200)]
    cash, held = {}, {}
    for index in range(20):
        inv, liq = 1000 + 2 * index, 1001 + 2 * index
        tables["ACCT"] += [
            {"hacct": inv, "at": 5, "hacctRel": liq, "szFull": f"Placement {index}", "amtOpen": 0.0, "dtOpen": NO_DATE},
            {"hacct": liq, "at": 0, "hacctRel": inv, "szFull": f"Liquidités {index}", "amtOpen": 100000.0, "dtOpen": NO_DATE},
        ]
        cash[inv] = D(100000)
    htrn = 1
    start = date(2006, 1, 2)
    for step in range(6000):
        day = start + timedelta(days=step * 7300 // 6000)
        inv = 1000 + 2 * rng.randrange(20)
        hsec = 100 + rng.randrange(200)
        key = (inv, hsec)
        units = held.get(key, D(0))
        price = D(rng.randrange(100, 20000)) / 100
        act = rng.choice([1, 1, 1, 2, 3, 12, 13])
        quantity = D(rng.randrange(1, 100000)) / 10000
        if act in (2, 13):
            if units == 0:
                continue
            quantity = min(quantity, units)
        fees = D(rng.randrange(0, 500)) / 100
        gross = portfolio_engine.line_value(quantity, price)
        if act in (1, 2, 3):
            effect = {1: -gross - fees, 2: gross - fees, 3: fees}[act]
            cash[inv] += effect
            tables["TRN"] += [
                _trn(htrn, inv, float(-effect), day, act, hsec, inv + 1), _trn(htrn + 1, inv + 1, float(effect), day, act, hsec, inv),
            ]
            tables["TRN_XFER"].append({"htrnFrom": htrn + 1, "htrnLink": htrn})
        else:
            tables["TRN"].append(_trn(htrn, inv, float(gross) if act == 12 else 0.0, day, act, hsec))
        if act != 3:
            tables["TRN_INV"].append(_inv(htrn, float(quantity), float(price), float(fees)))
            held[key] = units + (quantity if act in (1, 12) else -quantity)
        tables["SP"].append({"hsp": htrn, "hsec": hsec, "dt": f"{day}T00:00", "dPrice": float(price)})
        htrn += 2
    begin = time.perf_counter()
    summary = _run(session, tables)
    elapsed = time.perf_counter() - begin
    for inv, expected in cash.items():
        portfolio = _portfolio(session, f"Placement {(inv - 1000) // 2}")
        assert portfolio["cash"] == expected
        assert {line["instrument"]["name"]: line["quantity"] for line in portfolio["lines"]} == {
            f"Titre {hsec - 100}": units for (account, hsec), units in held.items() if account == inv and units
        }
    assert all(_checked(summary)), [check for check in summary["portfolio"]["checks"] if not check["ok"]][:3]
    assert elapsed < 120
