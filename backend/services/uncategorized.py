"""What counts as an "uncategorized" transaction, and the per-account counts.

A transaction is uncategorized when it has no category, is not split and is not a transfer
(a transfer has no category by design). Accounts flagged exclude_from_uncategorized (a joint
account kept by someone else, for example) and closed accounts still show their own count,
but are left out of the global to-do totals (Summary alert, MCP check_data and month_status).
Closed accounts are left out without a flag (user decision of 2026-11-18): their old
uncategorized lines are history, and on the rebuilt base 170 of the 180 to classify came
from one closed joint account.
"""

from sqlalchemy import or_

from sqlmodel import Session, func, select

from backend.models import Account, HELD_LOAN_PARTS, Transaction


def uncategorized_conditions() -> tuple:
    """SQL conditions selecting uncategorized transactions (no category, not split, not a transfer).

    An installment held without bank operation (HELD_LOAN_PARTS: paid elsewhere, statement missing) has no
    category by design and is left out, like a transfer.
    """
    return (
        Transaction.category_id.is_(None),
        Transaction.is_split.is_(False),
        Transaction.is_transfer.is_(False),
        or_(Transaction.loan_part.is_(None), Transaction.loan_part.not_in(HELD_LOAN_PARTS)),
    )


def pending_transfer_conditions() -> tuple:
    """SQL conditions selecting the transfers still waiting for their other side.

    Same definition as the pending_transfers_count of the Summary (services.summary).
    """
    return (
        Transaction.is_transfer.is_(True),
        Transaction.linked_transaction_id.is_(None),
    )


def excluded_condition():
    """SQL condition true for an account left out of the uncategorized totals (flagged or closed)."""
    return or_(Account.exclude_from_uncategorized.is_(True), Account.is_closed.is_(True))


def is_excluded(account: Account) -> bool:
    """Whether account is left out of the uncategorized totals (flagged or closed)."""
    return bool(account.exclude_from_uncategorized or account.is_closed)


def excluded_account_ids(session: Session) -> set[int]:
    """Ids of the accounts left out of the uncategorized totals: flagged exclude_from_uncategorized, or closed."""
    return set(session.exec(select(Account.id).where(excluded_condition())).all())


def counts_by_account(session: Session) -> dict[int, int]:
    """Number of uncategorized transactions per account id, excluded accounts included.

    Accounts without any uncategorized transaction are absent from the dict.
    """
    rows = session.exec(
        select(Transaction.account_id, func.count(Transaction.id))
        .where(*uncategorized_conditions())
        .group_by(Transaction.account_id)
    ).all()
    return {account_id: count for account_id, count in rows}


def counted_total(session: Session) -> int:
    """Number of uncategorized transactions, excluded accounts (flagged or closed) left out."""
    excluded = excluded_account_ids(session)
    return sum(count for account_id, count in counts_by_account(session).items() if account_id not in excluded)


def account_counts(session: Session) -> list[dict]:
    """One entry per account: {account_id, count, excluded}, count 0 included, sorted by account id.

    excluded is true for a flagged or a closed account (see is_excluded).
    """
    counts = counts_by_account(session)
    accounts = session.exec(select(Account).order_by(Account.id)).all()
    return [
        {
            "account_id": account.id,
            "count": counts.get(account.id, 0),
            "excluded": is_excluded(account),
        }
        for account in accounts
    ]
