"""Portfolio service: writes are validated against the whole journal, all or nothing."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticError
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Instrument, InstrumentPrice, PortfolioOperation, Transaction
from backend.schemas import (
    AccountCreate,
    InstrumentWrite,
    PortfolioOperationWrite,
    StatementLine,
    TransactionCreate,
)
from backend.services import accounts_service, portfolio_service as service, transactions_service
from backend.services.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def make_account(session, name="CT essai", **kwargs):
    values = {"type": "titres", "opening_date": date(2026, 1, 1), "has_portfolio": True, **kwargs}
    return accounts_service.create_account(session, AccountCreate(name=name, **values))


def make_instrument(session, name="Action A", **kwargs):
    return service.create_instrument(session, InstrumentWrite(name=name, **kwargs))


def trade(instrument, kind, day, quantity, price=None, fees="0", cost=None):
    return PortfolioOperationWrite(
        instrument_id=instrument.id, date=day, kind=kind, quantity=quantity,
        unit_price=price, fees=fees, cost=cost,
    )


def sept(day):
    return date(2026, 9, day)


def build_money_sample(session):
    """The Money test file of 25/11/2026: cash 2 595.72 and 5 227.00 in total."""
    account = make_account(session)
    a = make_instrument(session, "Action A", isin="FR0000120073", kind="action")
    b = make_instrument(session, "Fond B", kind="fonds")
    c = make_instrument(session, "Obligation C", kind="obligation")
    d = make_instrument(session, "oblig D", kind="obligation")
    for day, amount in ((1, 5000), (6, 21), (6, 22), (6, 23), (6, -24), (6, 25)):
        session.add(Transaction(account_id=account.id, date=sept(day), amount=amount, raw_payee="x", payee="x"))
    session.commit()
    for payload in (
        trade(a, "buy", sept(2), "100", "10", "2"),
        trade(b, "buy", sept(3), "12.3456", "50"),
        trade(c, "buy", sept(4), "5", "98", "1"),
        trade(a, "sell", sept(5), "11", "12", "3"),
        trade(a, "statement", sept(6), "90", cost="868.78"),
        trade(d, "buy", date(2026, 11, 25), "5", "98"),
        trade(a, "statement", date(2026, 11, 25), "94"),
    ):
        service.add_operation(session, account.id, payload)
    service.set_prices(session, date(2026, 11, 25), {a.id: D("11")})
    return account, (a, b, c, d)


def test_full_money_sample(session):
    account, (a, *_) = build_money_sample(session)
    result = service.account_portfolio(session, account.id)
    assert result["cash"] == D("2595.72")
    assert result["total"] == D("5227.00")
    line = next(row for row in result["lines"] if row["instrument"]["id"] == a.id)
    assert (line["quantity"], line["value"]) == (D("94"), D("1034.00"))
    assert (line["cost"], line["gain"]) == (D("868.78"), D("165.22"))
    assert line["price_date"] == date(2026, 11, 25) and line["priced"] is True


def test_portfolio_at_a_past_date(session):
    account, (a, *_) = build_money_sample(session)
    result = service.account_portfolio(session, account.id, sept(2))
    assert result["cash"] == D("3998.00")
    assert result["total"] == D("4998.00")
    assert [row["instrument"]["id"] for row in result["lines"]] == [a.id]


def test_sold_out_instrument_is_not_listed(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "10"))
    service.add_operation(session, account.id, trade(a, "sell", sept(2), "1", "10"))
    assert service.account_portfolio(session, account.id)["lines"] == []


def test_unpriced_holding_counts_at_cost(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "statement", sept(1), "10", cost="95"))
    line = service.account_portfolio(session, account.id)["lines"][0]
    assert (line["value"], line["priced"], line["price"]) == (D("95.00"), False, None)


def test_fonds_euros_is_worth_its_units(session):
    account, f = make_account(session), make_instrument(session, "Fonds euros", kind="fonds_euros")
    service.save_statement(session, account.id, sept(1), [StatementLine(instrument_id=f.id, quantity="1234.56")])
    assert service.account_portfolio(session, account.id)["total"] == D("1234.56")
    with pytest.raises(ValidationError):
        service.set_prices(session, sept(1), {f.id: D("2")})


def test_deleting_or_moving_a_needed_buy_is_refused_and_changes_nothing(session):
    account, a = make_account(session), make_instrument(session)
    buy = service.add_operation(session, account.id, trade(a, "buy", sept(1), "10", "1"))
    service.add_operation(session, account.id, trade(a, "sell", sept(2), "10", "1"))
    buy_id, account_id = buy.id, account.id
    moved = trade(a, "buy", sept(3), "10", "1")
    with pytest.raises(ValidationError):
        service.delete_operation(session, buy_id)
    with pytest.raises(ValidationError):
        service.update_operation(session, buy_id, moved)
    session.expire_all()
    assert session.get(PortfolioOperation, buy_id).date == sept(1)
    assert len(service.list_operations(session, account_id)) == 2


def test_update_and_delete_operation(session):
    account, a = make_account(session), make_instrument(session)
    buy = service.add_operation(session, account.id, trade(a, "buy", sept(1), "10", "1"))
    service.update_operation(session, buy.id, trade(a, "buy", sept(1), "12", "1", "0.50"))
    assert service.account_portfolio(session, account.id)["cash"] == D("-12.50")
    service.delete_operation(session, buy.id)
    assert service.list_operations(session, account.id) == []


def test_sale_larger_than_held_is_refused_naming_the_instrument(session):
    account, a = make_account(session), make_instrument(session)
    with pytest.raises(ValidationError) as error:
        service.add_operation(session, account.id, trade(a, "sell", sept(1), "1", "1"))
    assert "Action A" in error.value.message
    assert service.list_operations(session, account.id) == []


def test_trade_on_account_without_portfolio_is_refused(session):
    account, a = make_account(session, has_portfolio=False), make_instrument(session)
    with pytest.raises(ValidationError):
        service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "1"))
    with pytest.raises(ValidationError):
        service.save_statement(session, account.id, sept(1), [StatementLine(instrument_id=a.id, quantity="1")])


def test_portfolio_on_non_eur_account_is_refused(session):
    with pytest.raises(ValidationError):
        make_account(session, currency="USD")
    account_id = make_account(session).id
    with pytest.raises(ValidationError):
        accounts_service.patch_account(session, account_id, currency="USD")
    session.expire_all()
    assert session.get(Account, account_id).currency == "EUR"


def test_unticking_portfolio_with_operations_is_refused(session):
    account, a = make_account(session), make_instrument(session)
    accounts_service.patch_account(session, account.id, has_portfolio=False)
    accounts_service.patch_account(session, account.id, has_portfolio=True)
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "1"))
    with pytest.raises(ConflictError):
        accounts_service.patch_account(session, account.id, has_portfolio=False)


def test_account_with_portfolio_operations_cannot_be_deleted(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "1"))
    with pytest.raises(ConflictError):
        accounts_service.delete_account(session, account.id)


def test_instrument_in_use_cannot_be_deleted(session):
    account, a, b = make_account(session), make_instrument(session), make_instrument(session, "B")
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "1"))
    transactions_service.create_transaction(
        session, TransactionCreate(account_id=account.id, date=sept(1), amount=5, payee="Div", instrument_id=b.id)
    )
    for instrument in (a, b):
        with pytest.raises(ConflictError):
            service.delete_instrument(session, instrument.id)


def test_deleting_an_unused_instrument_removes_its_prices(session):
    a = make_instrument(session)
    service.set_prices(session, sept(1), {a.id: D("1")})
    service.delete_instrument(session, a.id)
    assert session.exec(select(InstrumentPrice)).all() == []
    assert session.exec(select(Instrument)).all() == []


def test_statement_with_one_bad_line_saves_nothing(session):
    account, a = make_account(session), make_instrument(session)
    with pytest.raises(NotFoundError):
        service.save_statement(
            session, account.id, sept(1),
            [StatementLine(instrument_id=a.id, quantity="5", price="10"), StatementLine(instrument_id=999, quantity="1")],
        )
    session.expire_all()
    assert session.exec(select(PortfolioOperation)).all() == []
    assert session.exec(select(InstrumentPrice)).all() == []


def test_statement_that_breaks_a_later_sale_saves_nothing(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "10", "1"))
    service.add_operation(session, account.id, trade(a, "sell", sept(9), "10", "1"))
    account_id = account.id
    line = StatementLine(instrument_id=a.id, quantity="9", price="3")
    with pytest.raises(ValidationError):
        service.save_statement(session, account_id, sept(5), [line])
    session.expire_all()
    assert session.exec(select(InstrumentPrice)).all() == []
    assert len(service.list_operations(session, account_id)) == 2


def test_statement_unchanged_quantity_creates_no_operation(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "10", "1"))
    service.save_statement(session, account.id, sept(5), [StatementLine(instrument_id=a.id, quantity="10.0", price="2")])
    assert len(service.list_operations(session, account.id)) == 1
    assert service.account_portfolio(session, account.id)["lines"][0]["value"] == D("20.00")


def test_statement_same_day_is_corrected_not_doubled(session):
    account, a = make_account(session), make_instrument(session)
    for quantity in ("10", "11"):
        line = StatementLine(instrument_id=a.id, quantity=quantity, cost="50")
        service.save_statement(session, account.id, sept(5), [line])
    (operation,) = service.list_operations(session, account.id)
    assert (operation.quantity, operation.cost) == (D("11"), D("50"))


def test_correcting_a_statement_quantity_keeps_its_cost(session):
    account, a = make_account(session), make_instrument(session)
    service.save_statement(session, account.id, sept(5), [StatementLine(instrument_id=a.id, quantity="10", cost="50")])
    service.save_statement(session, account.id, sept(5), [StatementLine(instrument_id=a.id, quantity="11")])
    (operation,) = service.list_operations(session, account.id)
    assert (operation.quantity, operation.cost) == (D("11"), D("50"))


def test_statement_line_twice_is_refused(session):
    account, a = make_account(session), make_instrument(session)
    with pytest.raises(ValidationError):
        service.save_statement(session, account.id, sept(5), [StatementLine(instrument_id=a.id, quantity="1")] * 2)


def test_price_same_day_is_replaced(session):
    a = make_instrument(session)
    service.set_prices(session, sept(1), {a.id: D("1")})
    service.set_prices(session, sept(1), {a.id: D("2")}, source="yahoo")
    (price,) = session.exec(select(InstrumentPrice)).all()
    assert (price.price, price.source) == (D("2"), "yahoo")


def test_prices_are_all_or_nothing(session):
    a = make_instrument(session)
    with pytest.raises(NotFoundError):
        service.set_prices(session, sept(1), {a.id: D("1"), 999: D("1")})
    session.expire_all()
    assert session.exec(select(InstrumentPrice)).all() == []


@pytest.mark.parametrize("price", ["NaN", "Infinity", "-1"])
def test_bad_prices_are_refused(session, price):
    a = make_instrument(session)
    with pytest.raises(ValidationError):
        service.set_prices(session, sept(1), {a.id: D(price)})


def test_isin_is_normalized_and_checked(session):
    assert make_instrument(session, isin=" fr0000 120073 ").isin == "FR0000120073"
    assert make_instrument(session, "B", isin="  ").isin is None
    with pytest.raises(ConflictError):
        make_instrument(session, "C", isin="FR0000120073")
    with pytest.raises(ValidationError):
        make_instrument(session, "D", isin="FR00001")


def test_update_instrument(session):
    a = make_instrument(session, isin="FR0000120073")
    updated = service.update_instrument(session, a.id, InstrumentWrite(name="Renamed", isin="FR0000120073", kind="etf"))
    assert (updated.name, updated.kind) == ("Renamed", "etf")


@pytest.mark.parametrize(
    "values",
    [
        {"kind": "buy", "quantity": "0", "unit_price": "1"},
        {"kind": "buy", "quantity": "1"},
        {"kind": "sell", "quantity": "-1", "unit_price": "1"},
        {"kind": "buy", "quantity": "NaN", "unit_price": "1"},
        {"kind": "buy", "quantity": "Infinity", "unit_price": "1"},
        {"kind": "buy", "quantity": "1", "unit_price": "-1"},
        {"kind": "buy", "quantity": "1", "unit_price": "1", "fees": "-1"},
        {"kind": "buy", "quantity": "1", "unit_price": "1", "cost": "1"},
        {"kind": "statement", "quantity": "1", "fees": "1"},
        {"kind": "statement", "quantity": "1", "unit_price": "1"},
        {"kind": "gift", "quantity": "1"},
        {"kind": "buy", "quantity": "1e30", "unit_price": "1"},
    ],
)
def test_impossible_operations_are_refused(values):
    with pytest.raises(PydanticError):
        PortfolioOperationWrite(instrument_id=1, date=sept(1), **values)


def test_income_keeps_its_instrument(session):
    account, a = make_account(session), make_instrument(session)
    row = transactions_service.create_transaction(
        session, TransactionCreate(account_id=account.id, date=sept(1), amount=21, payee="Dividende", instrument_id=a.id)
    )
    assert session.get(Transaction, row.id).instrument_id == a.id


def test_unknown_instrument_on_income_is_refused(session):
    account = make_account(session)
    with pytest.raises(ValidationError):
        transactions_service.create_transaction(
            session, TransactionCreate(account_id=account.id, date=sept(1), amount=21, payee="D", instrument_id=999)
        )


def test_unknown_ids(session):
    a = make_instrument(session)
    for call in (
        lambda: service.account_portfolio(session, 999),
        lambda: service.list_operations(session, 999),
        lambda: service.delete_operation(session, 999),
        lambda: service.delete_instrument(session, 999),
        lambda: service.add_operation(session, 999, trade(a, "buy", sept(1), "1", "1")),
    ):
        with pytest.raises(NotFoundError):
            call()


@pytest.mark.parametrize("before, after", [("fonds", "fonds_euros"), ("fonds_euros", "fonds")])
def test_kind_cannot_enter_or_leave_fonds_euros_once_used(session, before, after):
    account, a = make_account(session), make_instrument(session, kind=before)
    service.add_operation(session, account.id, trade(a, "statement", sept(1), "5000"))
    instrument_id = a.id
    with pytest.raises(ConflictError):
        service.update_instrument(session, instrument_id, InstrumentWrite(name="Action A", kind=after))
    session.expire_all()
    assert session.get(Instrument, instrument_id).kind == before


def test_other_kind_changes_stay_possible(session):
    account, a = make_account(session), make_instrument(session, kind="fonds")
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "1"))
    assert service.update_instrument(session, a.id, InstrumentWrite(name="A", kind="etf")).kind == "etf"


def test_rename_without_kind_keeps_it(session):
    a = make_instrument(session, kind="fonds_euros")
    assert service.update_instrument(session, a.id, InstrumentWrite(name="FE2")).kind == "fonds_euros"


def test_future_price_is_refused(session):
    account, a = make_account(session), make_instrument(session)
    account_id, instrument_id = account.id, a.id
    with pytest.raises(ValidationError):
        service.set_prices(session, date(2062, 11, 25), {instrument_id: D("5000")})
    with pytest.raises(ValidationError):
        line = StatementLine(instrument_id=instrument_id, quantity="1", price="5000")
        service.save_statement(session, account_id, date(2062, 11, 25), [line])
    session.expire_all()
    assert session.exec(select(InstrumentPrice)).all() == []
    assert session.exec(select(PortfolioOperation)).all() == []


def test_prices_are_listed_and_deleted(session):
    a = make_instrument(session)
    service.set_prices(session, sept(1), {a.id: D("1")})
    service.set_prices(session, sept(2), {a.id: D("2")})
    assert [row.date for row in service.list_prices(session, a.id)] == [sept(2), sept(1)]
    service.delete_price(session, a.id, sept(2))
    assert [row.date for row in service.list_prices(session, a.id)] == [sept(1)]
    with pytest.raises(NotFoundError):
        service.delete_price(session, a.id, sept(2))


def test_free_units_do_not_wipe_the_price(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "10", "50"))
    service.add_operation(session, account.id, trade(a, "buy", sept(2), "1", "0"))
    assert service.account_portfolio(session, account.id)["lines"][0]["value"] == D("550.00")


def test_a_price_entered_as_zero_counts(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "buy", sept(1), "10", "50"))
    service.set_prices(session, sept(2), {a.id: D("0")})
    assert service.account_portfolio(session, account.id)["lines"][0]["value"] == D("0")


def test_first_statement_without_cost_has_an_unknown_cost(session):
    account, a = make_account(session), make_instrument(session)
    service.save_statement(session, account.id, sept(1), [StatementLine(instrument_id=a.id, quantity="10", price="20")])
    service.add_operation(session, account.id, trade(a, "buy", sept(2), "1", "20"))
    line = service.account_portfolio(session, account.id)["lines"][0]
    assert (line["value"], line["cost"], line["gain"]) == (D("220.00"), None, None)
    service.save_statement(session, account.id, sept(3), [StatementLine(instrument_id=a.id, cost="200")])
    line = service.account_portfolio(session, account.id)["lines"][0]
    assert (line["cost"], line["gain"]) == (D("200"), D("20.00"))


def test_a_cost_of_zero_is_known(session):
    account, a = make_account(session), make_instrument(session)
    for cost in (None, "0"):
        line = StatementLine(instrument_id=a.id, quantity="10", price="20", cost=cost)
        service.save_statement(session, account.id, sept(1), [line])
    assert service.account_portfolio(session, account.id)["lines"][0]["gain"] == D("200.00")


def test_unknown_cost_ends_when_everything_is_sold(session):
    account, a = make_account(session), make_instrument(session)
    service.add_operation(session, account.id, trade(a, "statement", sept(1), "10"))
    service.add_operation(session, account.id, trade(a, "sell", sept(2), "10", "5"))
    service.add_operation(session, account.id, trade(a, "buy", sept(3), "1", "20"))
    assert service.account_portfolio(session, account.id)["lines"][0]["cost"] == D("20.00")


def test_closed_account_refuses_new_operations_but_accepts_corrections(session):
    account, a = make_account(session), make_instrument(session)
    operation = service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "1"))
    accounts_service.patch_account(session, account.id, is_closed=True)
    with pytest.raises(ValidationError):
        service.add_operation(session, account.id, trade(a, "buy", sept(1), "1", "1"))
    with pytest.raises(ValidationError):
        service.save_statement(session, account.id, sept(1), [StatementLine(instrument_id=a.id, quantity="3")])
    service.update_operation(session, operation.id, trade(a, "buy", sept(1), "2", "1"))
    service.delete_operation(session, operation.id)


@pytest.mark.parametrize("field", ["fees", "cost"])
def test_fees_and_cost_are_in_cents(field):
    values = {"kind": "buy", "unit_price": "1"} if field == "fees" else {"kind": "statement"}
    with pytest.raises(PydanticError):
        PortfolioOperationWrite(instrument_id=1, date=sept(1), quantity="1", **values, **{field: "0.001"})


def test_instrument_of_an_income_can_be_changed_kept_and_removed(session):
    from backend.schemas import TransactionUpdate

    account, a, b = make_account(session), make_instrument(session), make_instrument(session, "B")
    row = transactions_service.create_transaction(
        session, TransactionCreate(account_id=account.id, date=sept(1), amount=21, payee="Div", instrument_id=a.id)
    )
    values = {"date": sept(1), "amount": 22, "payee": "Div"}
    transactions_service.update_transaction(session, row.id, TransactionUpdate(**values))
    assert session.get(Transaction, row.id).instrument_id == a.id
    transactions_service.update_transaction(session, row.id, TransactionUpdate(**values, instrument_id=b.id))
    assert session.get(Transaction, row.id).instrument_id == b.id
    with pytest.raises(ValidationError):
        transactions_service.update_transaction(session, row.id, TransactionUpdate(**values, instrument_id=999))
    transactions_service.update_transaction(session, row.id, TransactionUpdate(**values, instrument_id=None))
    assert session.get(Transaction, row.id).instrument_id is None


def test_held_quotes(session):
    first, second = make_account(session, "CT"), make_account(session, "PEA")
    a, b, f = make_instrument(session), make_instrument(session, "B"), make_instrument(session, "FE", kind="fonds_euros")
    service.add_operation(session, first.id, trade(a, "buy", sept(1), "1", "10"))
    service.add_operation(session, second.id, trade(a, "statement", sept(1), "2"))
    service.add_operation(session, second.id, trade(f, "statement", sept(1), "2"))
    service.add_operation(session, second.id, trade(b, "buy", sept(1), "2", "1"))
    service.add_operation(session, second.id, trade(b, "sell", sept(2), "2", "1"))
    (quote,) = service.held_quotes(session)
    assert (quote["instrument"]["id"], quote["price"], quote["price_date"]) == (a.id, D("10"), sept(1))
    assert quote["accounts"] == ["CT", "PEA"]


def test_instruments_overview_tells_use_and_deletability(session):
    """I-164: every security with its accounts and counts; only an unused one is deletable."""
    account = make_account(session, "PEA")
    used = make_instrument(session, "Action utilisée")
    unused = make_instrument(session, "Créé par erreur")
    service.add_operation(session, account.id, trade(used, "buy", date(2026, 2, 1), "1", "10"))
    service.set_prices(session, date(2026, 2, 2), {unused.id: D("5")})
    rows = {row["instrument"].name: row for row in service.instruments_overview(session)}
    assert rows["Action utilisée"]["accounts"] == ["PEA"] and rows["Action utilisée"]["operation_count"] == 1
    assert rows["Action utilisée"]["deletable"] is False
    assert rows["Créé par erreur"] == {**rows["Créé par erreur"], "accounts": [], "price_count": 1, "deletable": True}


def test_a_bond_price_typed_in_percent_is_divided_on_a_buy_and_a_sale(session):
    """Same convention as a typed price (C-162, C-276): 103,85 is stored 1,0385."""
    account = make_account(session)
    bond = make_instrument(session, "Obligation", kind="obligation", quoted_in_percent=True)
    bought = service.add_operation(session, account.id, trade(bond, "buy", sept(1), D("1000"), D("103.85")))
    sold = service.add_operation(session, account.id, trade(bond, "sell", sept(2), D("500"), D("1.04")))
    assert (bought.unit_price, sold.unit_price) == (D("1.0385"), D("1.04"))
    corrected = service.update_operation(session, sold.id, trade(bond, "sell", sept(2), D("500"), D("104")))
    assert corrected.unit_price == D("1.04")


def test_a_stored_bond_price_is_kept_when_resent_unchanged(session):
    """An operation recorded before the rule keeps its amount when something else is edited."""
    account = make_account(session)
    bond = make_instrument(session, "Obligation", kind="obligation")
    old = service.add_operation(session, account.id, trade(bond, "buy", sept(1), D("10"), D("103.85")))
    service.update_instrument(session, bond.id, InstrumentWrite(name="Obligation", quoted_in_percent=True))
    kept = service.update_operation(session, old.id, trade(bond, "buy", sept(3), D("10"), D("103.85")))
    assert (kept.date, kept.unit_price) == (sept(3), D("103.85"))


def test_a_price_of_a_plain_security_is_never_divided(session):
    account = make_account(session)
    share = make_instrument(session)
    bought = service.add_operation(session, account.id, trade(share, "buy", sept(1), D("2"), D("103.85")))
    assert bought.unit_price == D("103.85")
