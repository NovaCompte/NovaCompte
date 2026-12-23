"""Loan payments seen from the bank side, for the include_loan_principal option (I-252).

A loan payment is a transfer from a bank account to the credit account of a loan. Reports drop
transfers, so the capital repaid shows nowhere, while the interest and insurance operations that
loans_service generates on the credit account count as expenses of whoever owns that account.
This module gives, for each payment made from the accounts of a report, the three amounts that
left the bank account that day: capital, interest and insurance of the installment it paid.

The scope is the paying account, never the credit account: a loan paid from the joint account
weighs nothing in a personal report, whoever the credit account belongs to. Nothing here
writes; loans_service is only read (its constants and its tables).
"""

from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlmodel import Session, select

from backend.models import Account, Category, Loan, LoanInstallment, Setting, Transaction
from backend.services.loans_service import LOAN_CATEGORY_SETTINGS, MATCH_WINDOW_DAYS
from backend.services.report_lines import LoanCapitalInfo, ReportLine

GENERATED_PARTS = ("interest", "insurance")


@dataclass(frozen=True)
class LoanFlows:
    """What include_loan_principal changes in the lines of a report.

    lines: capital, interest and insurance lines of the payments made from the scope, dated on
    the payment day. generated_ids: every generated interest or insurance operation dated in the
    range, which the report drops since lines carries them again, for the payments it keeps.
    parent_category_id: parent of the interest category (the "Credits" row the capital line goes
    under), None when that category is a root or unknown.
    """
    lines: list[ReportLine]
    generated_ids: set[int]
    parent_category_id: Optional[int]


def _setting_id(session: Session, key: str) -> Optional[int]:
    """Category id stored by loans_service under ``key``, None when not set yet."""
    stored = session.get(Setting, key)
    return int(stored.value) if stored is not None and stored.value.isdigit() else None


def _bank_payments(session: Session, credit: Account) -> list[Transaction]:
    """Bank operations that paid into ``credit``, by date then id.

    Linked payments are the partners of the positive transfers of the credit account (a partner
    on another credit account is no bank payment). Pending ones are debits still waiting for
    this credit account, dated from its opening: the rule of loans_service._waits_for_loan,
    rewritten here so that module stays untouched.
    """
    mirrors = session.exec(select(Transaction).where(
        Transaction.account_id == credit.id, Transaction.is_transfer.is_(True),
        Transaction.amount > 0, Transaction.linked_transaction_id.is_not(None))).all()
    partner_ids = [mirror.linked_transaction_id for mirror in mirrors]
    payments = []
    if partner_ids:
        credit_ids = set(session.exec(select(Account.id).where(Account.type == "credit")).all())
        payments = [t for t in session.exec(select(Transaction).where(Transaction.id.in_(partner_ids))).all()
                    if t.account_id not in credit_ids]
    pending = session.exec(select(Transaction).where(
        Transaction.account_id != credit.id, Transaction.is_transfer.is_(True),
        Transaction.linked_transaction_id.is_(None), Transaction.amount < 0)).all()
    for operation in pending:
        if credit.opening_date is not None and operation.date < credit.opening_date:
            continue
        if operation.transfer_target_account_id is not None:
            waits = operation.transfer_target_account_id == credit.id
        else:
            waits = operation.transfer_target_name is not None and operation.transfer_target_name == credit.name
        if waits:
            payments.append(operation)
    return sorted(payments, key=lambda t: (t.date, t.id))


def _explicit(session: Session, credit: Account) -> dict[int, int]:
    """{bank payment id: installment id} for the payments whose counterpart on ``credit`` names its installment."""
    return {mirror.linked_transaction_id: mirror.loan_installment_id for mirror in session.exec(select(Transaction).where(
        Transaction.account_id == credit.id, Transaction.is_transfer.is_(True), Transaction.amount > 0,
        Transaction.linked_transaction_id.is_not(None), Transaction.loan_installment_id.is_not(None))).all()}


def _pair(payments: list[Transaction], rows: list[LoanInstallment],
          explicit: dict[int, int] | None = None) -> dict[int, LoanInstallment]:
    """{payment id: installment}, by the rule of loans_service._match_payments.

    ``explicit`` ({payment id: installment id}, see ``_explicit``) pairs those payments first,
    whatever the date gap; they never take part in the date rule. Then, in date order, each payment takes the closest installment not yet paired (the earlier one on
    a tie) within MATCH_WINDOW_DAYS. Every payment of the loan takes part, whatever the report's
    scope and range, so the pairs never depend on the filters; unlike the Credits tab, an
    installment not yet due may be paired, so a payment made a few days early still splits.
    """
    paired: dict[int, LoanInstallment] = {}
    taken: set[int] = set()
    by_id = {row.id: row for row in rows}
    explicit = explicit or {}
    for payment in payments:
        row = by_id.get(explicit.get(payment.id))
        if row is not None and row.id not in taken:
            paired[payment.id] = row
            taken.add(row.id)
    for payment in payments:
        if payment.id in explicit:
            continue
        free = [row for row in rows if row.id not in taken
                and abs((payment.date - row.due_date).days) <= MATCH_WINDOW_DAYS]
        if free:
            best = min(free, key=lambda row: (abs((payment.date - row.due_date).days), row.number))
            paired[payment.id] = best
            taken.add(best.id)
    return paired


def capital_parent_category_id(session: Session) -> Optional[int]:
    """Parent of the interest category of the loans (the "Crédits" row), None if root or unknown."""
    interest_id = _setting_id(session, LOAN_CATEGORY_SETTINGS["interest"])
    interest = session.get(Category, interest_id) if interest_id is not None else None
    return interest.parent_id if interest is not None else None


def load_loan_flows(
    session: Session, start: date, end: date, account_ids: Optional[list[int]]
) -> LoanFlows:
    """Capital, interest and insurance lines of the loan payments made from ``account_ids``.

    account_ids has the meaning of report_lines.load_lines: None for every account, an empty
    list for none. Per payment dated in [start, end]: a capital line (the amount paid plus the
    interest and insurance of its installment, so the three add up to the payment; the whole
    amount when no installment matched), then the interest and insurance lines of that
    installment, taken from the schedule. All three are dated on the payment day and put on the
    credit account. The loan's share is ignored: it only weighs on net worth.
    """
    interest_category = _setting_id(session, LOAN_CATEGORY_SETTINGS["interest"])
    insurance_category = _setting_id(session, LOAN_CATEGORY_SETTINGS["insurance"])
    parent_category_id = capital_parent_category_id(session)

    loans = session.exec(select(Loan)).all()
    credit_ids = [loan.account_id for loan in loans]
    generated_ids: set[int] = set()
    if credit_ids:
        generated_ids = set(session.exec(select(Transaction.id).where(
            Transaction.account_id.in_(credit_ids), Transaction.loan_part.in_(GENERATED_PARTS),
            Transaction.date >= start, Transaction.date <= end)).all())
    if account_ids is not None and not account_ids:
        return LoanFlows([], generated_ids, parent_category_id)
    wanted = None if account_ids is None else set(account_ids)

    lines: list[ReportLine] = []
    for loan in loans:
        credit = session.get(Account, loan.account_id)
        rows = [row for row in session.exec(select(LoanInstallment).where(
            LoanInstallment.loan_id == loan.id).order_by(LoanInstallment.number)).all()
            if loan.start_date is None or row.due_date > loan.start_date]
        total = session.exec(select(LoanInstallment.id).where(LoanInstallment.loan_id == loan.id)).all()
        payments = _bank_payments(session, credit)
        pairs = _pair(payments, rows, _explicit(session, credit))
        operations = {(op.loan_installment_id, op.loan_part): op.id for op in session.exec(select(Transaction).where(
            Transaction.account_id == credit.id, Transaction.loan_part.in_(GENERATED_PARTS))).all()}
        for payment in payments:
            if not start <= payment.date <= end or (wanted is not None and payment.account_id not in wanted):
                continue
            row = pairs.get(payment.id)
            parts = []
            if row is not None:
                label = f"Échéance {row.number}/{len(total)}"
                if row.interest != 0:
                    parts.append(("interest", interest_category, -float(row.interest), f"{label} - intérêts"))
                if row.insurance > 0:
                    parts.append(("insurance", insurance_category, -float(row.insurance), f"{label} - assurance"))
            capital = round(payment.amount - sum(part[2] for part in parts), 2)
            lines.append(ReportLine(
                transaction_id=payment.id, split_id=None, date=payment.date, account_id=credit.id,
                category_id=None, amount=capital, payee=payment.payee, memo=payment.memo,
                is_transfer=False,
                loan_capital=LoanCapitalInfo(loan.id, row.number if row else None, payment.id, row is None)))
            for part, category_id, amount, payee in parts:
                # The generated operation of this installment and part, 0 when it does not exist
                # yet (an installment paid before its due date is generated on that date).
                lines.append(ReportLine(
                    transaction_id=operations.get((row.id, part), 0), split_id=None, date=payment.date, account_id=credit.id,
                    category_id=category_id, amount=amount, payee=payee, memo=None, is_transfer=False))
    return LoanFlows(lines, generated_ids, parent_category_id)
