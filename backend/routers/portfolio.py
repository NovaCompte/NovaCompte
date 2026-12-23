"""REST routes of the securities portfolio (/portfolio): instruments, accounts, journal and prices.

Thin wrappers around portfolio_service. Units, prices and amounts travel as JSON text, so an
exact decimal such as 12.3456 never goes through a float.
"""

from datetime import date

from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlmodel import Session

from backend.database import get_db_session
from backend.models import Instrument, InstrumentPrice, PortfolioOperation
from backend.schemas import (
    DatedPricesWrite,
    GainEventRead,
    HeldQuoteRead,
    InstrumentOverviewRead,
    InstrumentPriceRead,
    InstrumentRead,
    InstrumentWrite,
    OnlineQuoteRead,
    PortfolioAccountRead,
    PortfolioOperationRead,
    PortfolioOperationWrite,
    PortfolioRead,
    PortfolioReturnsRead,
    PricesWrite,
    StatementWrite,
)
from backend.services import portfolio_gains, portfolio_quotes, portfolio_service

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


@router.get("/instruments", response_model=list[InstrumentRead])
def list_instruments(session: Session = Depends(get_db_session)) -> list[Instrument]:
    """Every security, by name."""
    return portfolio_service.list_instruments(session)


@router.get("/instruments/overview", response_model=list[InstrumentOverviewRead])
def instruments_overview(session: Session = Depends(get_db_session)) -> list[dict]:
    """Every security with the accounts that use it and whether it can be deleted."""
    return portfolio_service.instruments_overview(session)


@router.post("/instruments", response_model=InstrumentRead, status_code=201)
def create_instrument(payload: InstrumentWrite, session: Session = Depends(get_db_session)) -> Instrument:
    """Add a security."""
    return portfolio_service.create_instrument(session, payload)


@router.put("/instruments/{instrument_id}", response_model=InstrumentRead)
def update_instrument(
    instrument_id: int, payload: InstrumentWrite, session: Session = Depends(get_db_session)
) -> Instrument:
    """Replace the fields of a security."""
    return portfolio_service.update_instrument(session, instrument_id, payload)


@router.delete("/instruments/{instrument_id}", status_code=204)
def delete_instrument(instrument_id: int, session: Session = Depends(get_db_session)) -> Response:
    """Delete a security nothing uses any more."""
    portfolio_service.delete_instrument(session, instrument_id)
    return Response(status_code=204)


@router.get("/instruments/{instrument_id}/prices", response_model=list[InstrumentPriceRead])
def list_prices(instrument_id: int, session: Session = Depends(get_db_session)) -> list[InstrumentPrice]:
    """Recorded prices of a security, most recent first."""
    return portfolio_service.list_prices(session, instrument_id)


@router.delete("/instruments/{instrument_id}/prices/{on}", status_code=204)
def delete_price(instrument_id: int, on: date, session: Session = Depends(get_db_session)) -> Response:
    """Delete a price entered by mistake."""
    portfolio_service.delete_price(session, instrument_id, on)
    return Response(status_code=204)


@router.get("/accounts", response_model=list[PortfolioAccountRead])
def list_accounts(session: Session = Depends(get_db_session)) -> list[dict]:
    """Accounts that hold securities: total, cash, number of securities, last statement or price."""
    return portfolio_service.list_portfolio_accounts(session)


@router.get("/returns", response_model=PortfolioReturnsRead)
def returns_overview(session: Session = Depends(get_db_session)) -> dict:
    """Returns of every open portfolio account over the periods, and of all of them together."""
    return portfolio_service.returns_overview(session)


@router.get("/accounts/{account_id}", response_model=PortfolioRead)
def get_account_portfolio(
    account_id: int, as_of: date | None = None, session: Session = Depends(get_db_session)
) -> dict:
    """Holdings, cash and total of an account, today or at a past date."""
    return portfolio_service.account_portfolio(session, account_id, as_of)


@router.get("/accounts/{account_id}/operations", response_model=list[PortfolioOperationRead])
def list_operations(account_id: int, session: Session = Depends(get_db_session)) -> list[PortfolioOperation]:
    """Securities journal of an account, most recent first."""
    return portfolio_service.list_operations(session, account_id)


@router.post("/accounts/{account_id}/operations", response_model=PortfolioOperationRead, status_code=201)
def add_operation(
    account_id: int, payload: PortfolioOperationWrite, session: Session = Depends(get_db_session)
) -> PortfolioOperation:
    """Add a buy, a sale or a statement."""
    return portfolio_service.add_operation(session, account_id, payload)


@router.put("/operations/{operation_id}", response_model=PortfolioOperationRead)
def update_operation(
    operation_id: int, payload: PortfolioOperationWrite, session: Session = Depends(get_db_session)
) -> PortfolioOperation:
    """Replace a line of the journal."""
    return portfolio_service.update_operation(session, operation_id, payload)


@router.delete("/operations/{operation_id}", status_code=204)
def delete_operation(operation_id: int, session: Session = Depends(get_db_session)) -> Response:
    """Delete a line of the journal."""
    portfolio_service.delete_operation(session, operation_id)
    return Response(status_code=204)


@router.put("/accounts/{account_id}/statement", response_model=PortfolioRead)
def save_statement(
    account_id: int, payload: StatementWrite, session: Session = Depends(get_db_session)
) -> dict:
    """Record a statement in one go and return the account as of its date."""
    portfolio_service.save_statement(session, account_id, payload.date, payload.lines)
    return portfolio_service.account_portfolio(session, account_id, payload.date)


@router.get("/quotes", response_model=list[HeldQuoteRead])
def list_held_quotes(session: Session = Depends(get_db_session)) -> list[dict]:
    """Securities held in the open accounts, with their latest price."""
    return portfolio_service.held_quotes(session)


@router.post("/online-quotes", response_model=list[OnlineQuoteRead])
def online_quotes(session: Session = Depends(get_db_session)) -> list[dict]:
    """Read online the price of every security held that has a symbol; nothing is saved.

    POST rather than GET: it reaches the internet and must never be fetched ahead by a browser.
    """
    return portfolio_quotes.online_quotes(session, date.today())


@router.get("/gains", response_model=list[GainEventRead])
def list_gains(
    account_id: Optional[list[int]] = Query(None),
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    session: Session = Depends(get_db_session),
) -> list[dict]:
    """Journal of value changes behind the securities gains rows of the reports, newest first.

    account_id may repeat; none means every account with securities. Nothing is stored.
    """
    return portfolio_gains.gains_journal(session, account_id, date_from, date_to)


@router.put("/prices", status_code=204)
def set_prices(payload: PricesWrite, session: Session = Depends(get_db_session)) -> Response:
    """Set the prices of several securities on one day."""
    portfolio_service.set_prices(session, payload.date, payload.prices)
    return Response(status_code=204)


@router.put("/prices/dated", status_code=204)
def set_dated_prices(payload: DatedPricesWrite, session: Session = Depends(get_db_session)) -> Response:
    """Set prices each on its own day, with their source (the online prices the user kept)."""
    portfolio_service.set_dated_prices(session, payload.prices, payload.source)
    return Response(status_code=204)
