"""Account balance computation: bank operations, plus securities on portfolio accounts."""

from collections import defaultdict
from datetime import date

from sqlmodel import Session, func, select

from backend.models import Account, Instrument, InstrumentPrice, PortfolioOperation, Transaction
from backend.services.portfolio_engine import PriceBook, holding_value, replay_at_dates


def portfolio_values(session: Session, as_of_dates: list[date | None]) -> dict[int, list[float]]:
    """What the securities add to the balance of each account, at each date (None: everything).

    It is the cash spent on buys and received from sales, plus the value of the holdings, so a
    buy without fees leaves the balance alone. Accounts without any securities operation are
    absent. Each table is read once, whatever the number of accounts and dates.
    """
    journals: dict[int, list[PortfolioOperation]] = defaultdict(list)
    operations = session.exec(select(PortfolioOperation)).all()
    if not operations:
        return {}
    for operation in operations:
        journals[operation.account_id].append(operation)
    kinds = dict(session.exec(select(Instrument.id, Instrument.kind)).all())
    book = PriceBook(session.exec(select(InstrumentPrice)).all(), operations)

    values: dict[int, list[float]] = {}
    for account_id, journal in journals.items():
        values[account_id] = []
        for as_of, (positions, cash) in zip(as_of_dates, replay_at_dates(journal, as_of_dates)):
            total = cash
            for instrument_id, position in positions.items():
                known = book.at(instrument_id, as_of)
                total += holding_value(position, kinds[instrument_id], known[1] if known else None)
            values[account_id].append(float(total))
    return values


def compute_all_balances(session: Session, as_of: date | None = None) -> dict[int, float]:
    """Balance of every account (closed ones included), keyed by account id.

    as_of=None is the current balance of an account: every operation it holds, including
    those dated after today. Net worth figures pass today, so that a scheduled operation
    does not weigh before its date and the total matches the net worth curve.

    One GROUP BY query instead of one query per account: the Comptes page and the Summary
    used to send or run one request per account.
    """
    query = select(Transaction.account_id, func.sum(Transaction.amount)).group_by(Transaction.account_id)
    if as_of is not None:
        query = query.where(Transaction.date <= as_of)
    sums = dict(session.exec(query).all())
    securities = portfolio_values(session, [as_of])
    return {
        account.id: account.opening_balance + (sums.get(account.id) or 0.0) + securities.get(account.id, [0.0])[0]
        for account in session.exec(select(Account)).all()
    }


def compute_account_balance(session: Session, account: Account) -> float:
    """Current balance: opening balance, every transaction of the account, and its securities."""
    transactions_sum = session.exec(
        select(func.sum(Transaction.amount)).where(Transaction.account_id == account.id)
    ).one()
    balance = account.opening_balance + (transactions_sum or 0.0)
    if account.has_portfolio:
        balance += portfolio_values(session, [None]).get(account.id, [0.0])[0]
    return balance
