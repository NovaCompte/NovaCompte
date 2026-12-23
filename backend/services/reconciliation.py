"""Cleared status and bank reconciliation.

cleared_status is normalized to None, "cleared" or "reconciled". A reconciliation compares the
opening balance plus reconciled and selected transactions with the statement balance."""

from datetime import date, datetime, timezone
from typing import Literal

from sqlmodel import Session, select

from backend.models import Account, Reconciliation, Transaction
from backend.services.errors import ConflictError, NotFoundError, ValidationError

ClearedStatus = Literal["cleared", "reconciled"]

# A statement matches when the remaining difference is below half a cent.
RECONCILIATION_TOLERANCE = 0.005

_CLEARED_MARKERS = {"*", "c"}
_RECONCILED_MARKERS = {"x", "r"}


def normalize_cleared(value: str | None) -> ClearedStatus | None:
    """Map a raw QIF cleared marker to the normalized status, or None if unknown."""
    if value is None:
        return None
    marker = value.strip().lower()
    if marker in _CLEARED_MARKERS:
        return "cleared"
    if marker in _RECONCILED_MARKERS:
        return "reconciled"
    return None


def set_cleared(
    session: Session,
    transaction_id: int,
    cleared: bool,
    confirm_reconciled: bool = False,
) -> Transaction:
    """Clear or un-clear a transaction and return it.

    Clearing keeps a reconciled transaction reconciled (the stronger status). Un-clearing a
    reconciled transaction raises ConflictError unless confirm_reconciled is True.
    """
    transaction = session.get(Transaction, transaction_id)
    if transaction is None:
        raise NotFoundError("Transaction not found", "Transaction introuvable")

    if cleared:
        # A reconciled transaction is already cleared; keep the stronger status.
        if transaction.cleared_status != "reconciled":
            transaction.cleared_status = "cleared"
    else:
        if transaction.cleared_status == "reconciled" and not confirm_reconciled:
            raise ConflictError(
                "Transaction is reconciled",
                "Opération rapprochée : confirmez pour la dépointer.",
            )
        transaction.cleared_status = None

    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _get_account(session: Session, account_id: int) -> Account:
    """Return an account or raise NotFoundError."""
    account = session.get(Account, account_id)
    if account is None:
        raise NotFoundError("Account not found", "Compte introuvable")
    return account


def _get_reconcilable_account(session: Session, account_id: int) -> Account:
    """Return an account that can be reconciled; ValidationError on a portfolio account.

    Its buys and sales move the cash without any operation to tick, so a bank statement could
    never match.
    """
    account = _get_account(session, account_id)
    if account.has_portfolio:
        message = "Le rapprochement n'est pas disponible sur un compte qui gère des titres."
        raise ValidationError(message, message)
    return account


def _reconciled_sum(session: Session, account_id: int) -> float:
    """Sum of the amounts of the reconciled transactions of an account."""
    amounts = session.exec(
        select(Transaction.amount).where(
            Transaction.account_id == account_id,
            Transaction.cleared_status == "reconciled",
        )
    ).all()
    return sum(amounts)


def reconcile_state(session: Session, account_id: int, statement_date: date) -> dict:
    """Data of the reconciliation panel for a statement date.

    Returns the reconciled balance (opening balance plus reconciled transactions), the last
    reconciliation if any and the transactions dated up to `statement_date` that are not reconciled.
    """
    account = _get_reconcilable_account(session, account_id)
    reconciled_balance = account.opening_balance + _reconciled_sum(session, account_id)

    pending = session.exec(
        select(Transaction)
        .where(
            Transaction.account_id == account_id,
            Transaction.date <= statement_date,
            (Transaction.cleared_status.is_(None))
            | (Transaction.cleared_status != "reconciled"),
        )
        .order_by(Transaction.date, Transaction.id)
    ).all()

    last = session.exec(
        select(Reconciliation)
        .where(Reconciliation.account_id == account_id)
        .order_by(Reconciliation.statement_date.desc(), Reconciliation.id.desc())
    ).first()

    return {
        "account_id": account_id,
        "statement_date": statement_date,
        "reconciled_balance": round(reconciled_balance, 2),
        "last_reconciliation": (
            {
                "statement_date": last.statement_date,
                "statement_balance": round(last.statement_balance, 2),
            }
            if last is not None
            else None
        ),
        "items": [
            {
                "id": t.id,
                "date": t.date,
                "payee": t.payee,
                "memo": t.memo,
                "amount": round(t.amount, 2),
                "cleared_status": t.cleared_status,
            }
            for t in pending
        ],
    }


def finish_reconciliation(
    session: Session,
    account_id: int,
    statement_date: date,
    statement_balance: float,
    transaction_ids: list[int],
) -> dict:
    """Mark the selected transactions reconciled and record the reconciliation.

    Every id must belong to the account, be dated on or before the statement and not be reconciled
    yet (ValidationError otherwise). The statement balance must equal the reconciled balance plus
    the selected amounts within RECONCILIATION_TOLERANCE, or nothing is changed.
    """
    account = _get_reconcilable_account(session, account_id)

    selected: list[Transaction] = []
    for transaction_id in sorted(set(transaction_ids)):
        transaction = session.get(Transaction, transaction_id)
        if (
            transaction is None
            or transaction.account_id != account_id
            or transaction.cleared_status == "reconciled"
            or transaction.date > statement_date
        ):
            raise ValidationError(
                f"Transaction {transaction_id} cannot be reconciled",
                f"L'opération {transaction_id} ne peut pas être rapprochée.",
            )
        selected.append(transaction)

    reconciled_balance = account.opening_balance + _reconciled_sum(session, account_id)
    difference = statement_balance - (reconciled_balance + sum(t.amount for t in selected))
    # Negated <= so that NaN and inf are rejected too.
    if not abs(difference) <= RECONCILIATION_TOLERANCE:
        raise ValidationError(
            f"Difference of {difference:.2f} remains",
            f"Il reste un écart de {difference:.2f} €.".replace(".", ",", 1),
        )

    now = datetime.now(timezone.utc)
    for transaction in selected:
        transaction.cleared_status = "reconciled"
        transaction.updated_at = now
        session.add(transaction)
    reconciliation = Reconciliation(
        account_id=account_id,
        statement_date=statement_date,
        statement_balance=statement_balance,
    )
    session.add(reconciliation)
    session.commit()
    session.refresh(reconciliation)
    return {"reconciled": len(selected), "reconciliation_id": reconciliation.id}
