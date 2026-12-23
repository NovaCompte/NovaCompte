"""One currency per figure: the application stores no exchange rate, so two are never added."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlmodel import Session, select

from backend.models import Account, Transaction

# Currency of the totals as soon as one account of the user is held in it.
MAIN_CURRENCY = "EUR"


def account_currency(account: Account) -> str:
    """Currency code of an account, in capitals (MAIN_CURRENCY when the field is empty)."""
    return (account.currency or "").strip().upper() or MAIN_CURRENCY


def leading_currency(accounts: Iterable[Account], preferred: str = MAIN_CURRENCY) -> str:
    """The one currency a total over these accounts is made in.

    preferred when one of them is held in it (or when there is no account), else the currency
    of most accounts, the first in alphabetical order on a tie: a user with dollar accounts
    only reads a total in dollars, not 0 euro.
    """
    counts = Counter(account_currency(account) for account in accounts)
    if not counts or preferred in counts:
        return preferred
    return min(counts, key=lambda code: (-counts[code], code))


def user_currency(session: Session) -> str:
    """Currency of the user's own figures (net worth, savings, month status).

    Read on the open accounts that are the user's money, as the Summary counts them.
    """
    return leading_currency(
        session.exec(
            select(Account).where(Account.is_closed.is_(False), Account.tracked_separately.is_(False))
        ).all()
    )


@dataclass(frozen=True)
class CurrencyScope:
    """The accounts a report may add together, and those it leaves out.

    account_ids is None for "every account", as in load_lines. left_out maps the id of each
    account in another currency to that currency.
    """
    currency: str
    account_ids: Optional[list[int]]
    left_out: dict[int, str]


def currency_scope(session: Session, account_ids: Optional[list[int]]) -> CurrencyScope:
    """Narrow the accounts of a report (None: all) to a single currency.

    It is the user's currency when one of these accounts is held in it, else the one of most of
    them: a report on a dollar account alone is a report in dollars. When they all share one
    currency, account_ids is returned as it came.
    """
    query = select(Account)
    if account_ids is not None:
        query = query.where(Account.id.in_(account_ids))
    accounts = session.exec(query).all()
    currency = leading_currency(accounts, user_currency(session))
    left_out = {a.id: account_currency(a) for a in accounts if account_currency(a) != currency}
    if left_out:
        account_ids = [account.id for account in accounts if account.id not in left_out]
    return CurrencyScope(currency, account_ids, left_out)


def currencies_left_out(session: Session, scope: CurrencyScope, start: date, end: date) -> list[str]:
    """Currencies of the accounts left out that have an operation in [start, end], sorted.

    An old dollar account without any operation in the period hides nothing: naming it would
    only worry the reader.
    """
    if not scope.left_out:
        return []
    active = session.exec(
        select(Transaction.account_id)
        .where(Transaction.account_id.in_(scope.left_out), Transaction.date >= start, Transaction.date <= end)
        .distinct()
    ).all()
    return sorted({scope.left_out[account_id] for account_id in active})
