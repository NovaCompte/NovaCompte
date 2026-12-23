"""scripts/make_demo.py: the demonstration base, shipped as a full export that opens with "demo"."""

from datetime import date
from pathlib import Path

from sqlmodel import Session, select

from backend import database
from backend.models import Account, InstrumentPrice, Loan, Person, PortfolioOperation, Transaction, WatchlistItem
from backend.services import full_export, loans_service, portfolio_service, transfer_matcher
from backend.services.balances import compute_account_balance
from scripts.make_demo import build_demo
from tests.test_full_export import FAST_KDF

# The base stops on this day in the tests, so its figures do not move with the calendar.
TODAY = date(2026, 12, 5)


def test_demo_zip_restores_with_its_password_and_holds_the_demo_household(tmp_path: Path):
    out = tmp_path / "demo.zip"
    summary = build_demo(out, "demo", kdf_params=FAST_KDF, today=TODAY)

    key = full_export.unpack_and_check(out, "demo", tmp_path / "unpacked")
    engine = database.create_db_engine(tmp_path / "unpacked" / "data" / "newmoney.db", key)
    try:
        with Session(engine) as session:
            accounts = session.exec(select(Account)).all()
            assert len(accounts) == 11
            assert {a.availability for a in accounts} == {"daily", "immediate", "locked", "invested", "debt"}
            total = sum(compute_account_balance(session, a) for a in accounts)
            assets = sum(compute_account_balance(session, a) for a in accounts if a.availability != "debt")
            assert 340_000 <= assets <= 400_000 and 180_000 <= total <= 240_000
            assert round(total, 2) == summary["total"]
            assert [p.name for p in session.exec(select(Person).order_by(Person.sort_order)).all()] == ["Camille", "Julien"]
            transactions = session.exec(select(Transaction)).all()
            assert len(transactions) > 1000
            assert min(t.date for t in transactions).isoformat() >= "2024-11-01"
            assert max(t.date for t in transactions) == TODAY
            assert sum(t.flagged for t in transactions) == 1
            assert len(transfer_matcher.suggest_heuristic_transfers(session)) >= 2
            linked = [t for t in transactions if t.linked_transaction_id is not None]
            assert linked and all(t.is_transfer for t in linked)
            _check_portfolios(session)
            _check_loans(session)
            assert [w.name for w in session.exec(select(WatchlistItem).order_by(WatchlistItem.sort_order)).all()] == [
                "CAC 40", "Air Liquide", "LVMH", "Bitcoin EUR"]
    finally:
        engine.dispose()


def _check_loans(session: Session) -> None:
    """Both loans are paid up to the base's today: every due installment has its linked debit."""
    loans = session.exec(select(Loan)).all()
    assert sorted(session.get(Account, loan.account_id).name for loan in loans) == [
        "Crédit auto Financo", "Prêt immobilier Banque Azur"]
    for loan in loans:
        status = loans_service.loan_status(session, loan, TODAY)
        assert status["checks"] == [] and status["installment_gap"] == 0
        assert 0 < status["remaining"] < loan.principal
        assert loans_service.payment_candidates(session, loan.id, TODAY) == []


def _check_portfolios(session: Session) -> None:
    """The PEA, the PER and the life insurance hold priced securities with two years of history."""
    portfolios = session.exec(select(Account).where(Account.has_portfolio)).all()
    assert sorted(a.name for a in portfolios) == ["Assurance vie Horizon", "PEA Bourse Plus", "PER Horizon Retraite"]
    for account in portfolios:
        data = portfolio_service.account_portfolio(session, account.id)
        retirement = account.type == "per"
        assert len(data["lines"]) == 1 if retirement else 3 <= len(data["lines"]) <= 4
        assert all(line["priced"] and line["quantity"] > 0 for line in data["lines"])
        assert data["cash"] >= 0
        kinds = {op.kind for op in session.exec(
            select(PortfolioOperation).where(PortfolioOperation.account_id == account.id)).all()}
        assert kinds == ({"statement", "buy"} if retirement else {"statement", "buy", "sell"})
    pea = next(a for a in portfolios if a.name == "PEA Bourse Plus")
    assert portfolio_service.account_portfolio(session, pea.id)["totals"]["sold_gain"] is not None
    prices = session.exec(select(InstrumentPrice)).all()
    assert len(prices) > 500 and min(p.date for p in prices).isoformat() == "2024-10-31"
    dividends = [t for t in session.exec(select(Transaction).where(Transaction.instrument_id.is_not(None))).all()]
    assert any(t.account_id == pea.id for t in dividends)


def test_demo_is_the_same_on_every_run(tmp_path: Path):
    first = build_demo(tmp_path / "a.zip", "demo", kdf_params=FAST_KDF, today=TODAY)
    second = build_demo(tmp_path / "b.zip", "demo", kdf_params=FAST_KDF, today=TODAY)
    assert first["accounts"] == second["accounts"] and first["transactions"] == second["transactions"]
