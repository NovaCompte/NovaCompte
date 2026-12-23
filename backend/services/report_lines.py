"""Report lines: the shared unit every report sums (one transaction or one split part)."""

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional

from sqlalchemy import or_
from sqlmodel import Session, select

from backend.models import Category, HELD_LOAN_PARTS, Transaction, TransactionSplit
from backend.services.portfolio_gains import GainEvent


@dataclass(frozen=True)
class LoanCapitalInfo:
    """What a capital line of a loan payment tells of its origin (include_loan_principal, I-252).

    bank_transaction_id is the bank operation that paid; installment_number is None when the
    payment matched no installment (early repayment, payment far from any due date): its whole
    amount is then capital, and unmatched says so.
    """
    loan_id: int
    installment_number: Optional[int]
    bank_transaction_id: int
    unmatched: bool


@dataclass(frozen=True)
class ReportLine:
    """One amount to report: a whole transaction, or one part of a split transaction (split_id set).

    A line with gain set is no transaction: it is a change of value of a security, computed by
    portfolio_gains (transaction_id 0, no category, payee = name of the security).
    A line with loan_capital set is the capital part of a loan payment, computed by loan_capital
    (transaction_id = the bank operation, account = the credit account, no category).
    """
    transaction_id: int
    split_id: Optional[int]
    date: date
    account_id: int
    category_id: Optional[int]
    amount: float
    payee: str
    memo: Optional[str]
    is_transfer: bool
    gain: Optional[GainEvent] = None
    loan_capital: Optional[LoanCapitalInfo] = None


def load_lines(
    session: Session,
    start: date,
    end: date,
    *,
    account_ids: Optional[list[int]] = None,
    exclude_transfers: bool = True,
    explode_splits: bool = True,
) -> list[ReportLine]:
    """Report lines over [start, end] (bounds included).

    One line per transaction, except split transactions that have parts: when
    explode_splits is True they yield one line per part (category, amount and memo
    of the part, falling back to the transaction memo). account_ids=None means all
    accounts, an empty list means none.

    exclude_transfers drops the transfers between accounts and also every amount filed in a
    category of kind "transfert" (a loan received, a loan repaid): such money moves are
    neither income nor expense, whatever their sign. A split part in such a category is
    dropped alone; without explode_splits, the transaction line keeps only its other parts.
    Every report sums these lines, so the rule holds in reports, dashboard, month status and
    Sankey alike.
    """
    if account_ids is not None and not account_ids:
        return []

    # An installment held without bank operation (HELD_LOAN_PARTS: paid elsewhere, statement missing) only moves
    # the balance of the credit account: it is no income nor expense of the user's accounts.
    statement = select(Transaction).where(
        Transaction.date >= start, Transaction.date <= end,
        or_(Transaction.loan_part.is_(None), Transaction.loan_part.not_in(HELD_LOAN_PARTS)),
    )
    transfer_category_ids: set[int] = set()
    if exclude_transfers:
        statement = statement.where(Transaction.is_transfer.is_(False))
        transfer_category_ids = set(
            session.exec(select(Category.id).where(Category.kind == "transfert")).all()
        )
    if account_ids is not None:
        statement = statement.where(Transaction.account_id.in_(account_ids))
    transactions = session.exec(statement).all()

    splits_by_transaction: dict[int, list[TransactionSplit]] = {}
    # Without explode_splits the parts are still read when some category is a transfer kind,
    # to take the transfer parts out of the transaction amount.
    if explode_splits or transfer_category_ids:
        split_transaction_ids = [t.id for t in transactions if t.is_split]
        if split_transaction_ids:
            for split in session.exec(
                select(TransactionSplit).where(
                    TransactionSplit.transaction_id.in_(split_transaction_ids)
                )
            ).all():
                splits_by_transaction.setdefault(split.transaction_id, []).append(split)

    lines: list[ReportLine] = []
    for transaction in transactions:
        parts = splits_by_transaction.get(transaction.id)
        if parts and explode_splits:
            for part in parts:
                if part.category_id in transfer_category_ids:
                    continue
                lines.append(
                    ReportLine(
                        transaction_id=transaction.id,
                        split_id=part.id,
                        date=transaction.date,
                        account_id=transaction.account_id,
                        category_id=part.category_id,
                        amount=part.amount,
                        payee=transaction.payee,
                        memo=part.memo if part.memo else transaction.memo,
                        is_transfer=transaction.is_transfer,
                    )
                )
            continue
        amount = transaction.amount
        if parts:
            transfer_parts = [p for p in parts if p.category_id in transfer_category_ids]
            if transfer_parts and len(transfer_parts) == len(parts):
                continue
            amount = round(amount - sum(p.amount for p in transfer_parts), 2)
        elif transaction.category_id in transfer_category_ids:
            continue
        lines.append(
            ReportLine(
                transaction_id=transaction.id,
                split_id=None,
                date=transaction.date,
                account_id=transaction.account_id,
                category_id=transaction.category_id,
                amount=amount,
                payee=transaction.payee,
                memo=transaction.memo,
                is_transfer=transaction.is_transfer,
            )
        )
    return lines


def line_direction(
    line: ReportLine, kinds_by_category_id: dict[int, str]
) -> Literal["expense", "income"]:
    """Expense or income by category kind, else by sign (amount < 0 is an expense).

    A "transfert" kind only reaches here when transfers are kept (exclude_transfers off):
    it then follows the sign, like a transfer between accounts.
    """
    kind = kinds_by_category_id.get(line.category_id) if line.category_id is not None else None
    if kind == "revenu":
        return "income"
    if kind == "depense":
        return "expense"
    return "income" if line.amount >= 0 else "expense"
