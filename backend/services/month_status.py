"""Month status ("where am I this month?"): income, expenses, saved amount, savings rate, warnings.

Used by the MCP month_status tool.
"""

import calendar
import re
from datetime import date as date_type
from typing import Optional

from sqlmodel import Session, select

from backend.models import Account, Category, Transaction
from backend.services.currencies import account_currency, currencies_left_out, currency_scope, user_currency
from backend.services.errors import ValidationError
from backend.services.periods import check_year
from backend.services.report_lines import line_direction, load_lines
from backend.services.reporting import top_expense_categories
from backend.services.transfer_matcher import suggest_heuristic_transfers
from backend.services.uncategorized import excluded_account_ids

MONTH_PATTERN = re.compile(r"^([0-9]{4})-([0-9]{2})$")
SAVINGS_AVAILABILITIES = ("immediate", "locked", "invested")
TOP_EXPENSE_CATEGORIES_LIMIT = 5


def _parse_month(month: str) -> tuple[int, int]:
    """Parse YYYY-MM into (year, month); raises ValidationError with a French message otherwise."""
    match = MONTH_PATTERN.match(month)
    if match is None:
        raise ValidationError(f"Mois invalide : '{month}' (format attendu AAAA-MM)")
    year, month_number = int(match.group(1)), int(match.group(2))
    if not 1 <= month_number <= 12:
        raise ValidationError(f"Mois invalide : '{month}' (format attendu AAAA-MM)")
    check_year(year)
    return year, month_number


def _month_bounds(year: int, month_number: int) -> tuple[date_type, date_type]:
    """First and last day of the given month."""
    last_day = calendar.monthrange(year, month_number)[1]
    return date_type(year, month_number, 1), date_type(year, month_number, last_day)


def _previous(year: int, month_number: int) -> tuple[int, int]:
    """The month before (year, month)."""
    return (year - 1, 12) if month_number == 1 else (year, month_number - 1)


def _label(year: int, month_number: int) -> str:
    """YYYY-MM label of a month."""
    return f"{year:04d}-{month_number:02d}"


def _own_account_ids(session: Session) -> list[int]:
    """Accounts that are the user's money (not tracked separately), closed ones included."""
    return list(session.exec(select(Account.id).where(Account.tracked_separately.is_(False))).all())


def _month_figures(session: Session, start: date_type, end: date_type) -> dict:
    """Income, expenses, saved and uncategorized count over non-transfer operations.

    The uncategorized count leaves out accounts flagged exclude_from_uncategorized; the
    amounts still include them. The amounts leave out accounts flagged tracked_separately
    (joint account, a child's account): the user's payments to them are already expenses,
    and their funding or spending is not the user's money. Accounts in another currency than
    the user's are left out as well. The uncategorized lines of both still count, so the user
    can classify them.
    """
    lines = load_lines(session, start, end, exclude_transfers=True, explode_splits=True)
    kinds = {c.id: c.kind for c in session.exec(select(Category)).all()}
    excluded_accounts = excluded_account_ids(session)
    counted_accounts = set(currency_scope(session, _own_account_ids(session)).account_ids)

    income = 0.0
    expense_sum = 0.0  # signed sum of amounts classified as expense (usually negative)
    saved = 0.0
    uncategorized = 0

    for line in lines:
        if line.category_id is None and line.account_id not in excluded_accounts:
            uncategorized += 1
        if line.account_id not in counted_accounts:
            continue
        saved += line.amount
        if line_direction(line, kinds) == "income":
            income += line.amount
        else:
            expense_sum += line.amount

    return {
        "income": round(income, 2),
        # "+ 0.0": a month without expense would otherwise report -0.0.
        "expenses": round(-expense_sum, 2) + 0.0,
        "saved": round(saved, 2) + 0.0,
        "uncategorized_count": uncategorized,
    }


def _transfers_to_savings(session: Session, start: date_type, end: date_type) -> dict:
    """Sum of incoming transfers this month, per savings availability (immediate, locked, invested).

    A transfer to an account tracked separately (a child's savings) is not the user's savings.
    A transfer from another of the user's savings accounts only moves money already saved, so
    it does not count either. A transfer whose other side is unknown counts. A savings account
    in another currency than the user's counts by what left the everyday account, when that
    side is known and in the user's currency; it is left out otherwise.
    """
    totals = {availability: 0.0 for availability in SAVINGS_AVAILABILITIES}
    currency = user_currency(session)
    currencies = {account.id: account_currency(account) for account in session.exec(select(Account)).all()}
    own_savings = dict(
        session.exec(
            select(Account.id, Account.availability).where(
                Account.availability.in_(SAVINGS_AVAILABILITIES), Account.tracked_separately.is_(False)
            )
        ).all()
    )
    transfers = session.exec(
        select(Transaction).where(
            Transaction.date >= start,
            Transaction.date <= end,
            Transaction.is_transfer.is_(True),
            Transaction.amount > 0,
            Transaction.account_id.in_(own_savings),
        )
    ).all()
    partner_ids = [t.linked_transaction_id for t in transfers if t.linked_transaction_id is not None]
    partners = {
        partner.id: partner
        for partner in session.exec(select(Transaction).where(Transaction.id.in_(partner_ids))).all()
    }
    for transfer in transfers:
        partner = partners.get(transfer.linked_transaction_id)
        if transfer.linked_transaction_id is not None:
            other = partner.account_id if partner else None
        else:
            other = transfer.transfer_target_account_id
        if other in own_savings:
            continue
        if currencies[transfer.account_id] == currency:
            totals[own_savings[transfer.account_id]] += transfer.amount
        elif partner is not None and currencies.get(partner.account_id) == currency:
            totals[own_savings[transfer.account_id]] -= partner.amount
    return {availability: round(total, 2) for availability, total in totals.items()}


def _unlinked_transfer_suspects(session: Session, start: date_type, end: date_type) -> int:
    """Number of suggested transfer pairs with at least one side in the range."""
    start_iso, end_iso = start.isoformat(), end.isoformat()
    count = 0
    for pair in suggest_heuristic_transfers(session):
        dates = (pair["transaction_a"]["date"], pair["transaction_b"]["date"])
        if any(start_iso <= d <= end_iso for d in dates):
            count += 1
    return count


def _top_expense_categories(session: Session, start: date_type, end: date_type) -> list[dict]:
    """The 5 categories with the largest expenses over the range, in the user's currency.

    Only the user's own accounts count (not the ones tracked separately): a joint account's
    spending is already in the user's payments to it.
    """
    own = currency_scope(session, _own_account_ids(session)).account_ids
    return [
        {"label": row["label"], "total": row["total"]}
        for row in top_expense_categories(session, start, end, own, TOP_EXPENSE_CATEGORIES_LIMIT)
    ]


def month_status(
    session: Session, month: Optional[str] = None, today: Optional[date_type] = None
) -> dict:
    """Figures of a month (default: current month) compared with the previous month.

    saved is income minus expenses over non-transfer lines; savings_rate is saved / income
    (None without income). Warnings tell when uncategorized lines or unlinked probable
    transfers make the figures unreliable. Every amount is in one currency ("currency");
    other_currencies names the ones left out that have operations in the month.
    """
    today = today or date_type.today()
    if month is None:
        year, month_number = today.year, today.month
    else:
        year, month_number = _parse_month(month)

    start, end = _month_bounds(year, month_number)
    figures = _month_figures(session, start, end)

    prev_year, prev_month = _previous(year, month_number)
    prev_start, prev_end = _month_bounds(prev_year, prev_month)
    prev_figures = _month_figures(session, prev_start, prev_end)

    income = figures["income"]
    savings_rate = round(figures["saved"] / income, 4) if income > 0 else None

    uncategorized_count = figures["uncategorized_count"]
    suspects = _unlinked_transfer_suspects(session, start, end)
    scope = currency_scope(session, _own_account_ids(session))
    left_out = currencies_left_out(session, scope, start, end)
    messages = []
    if left_out:
        messages.append(
            f"Montants en {scope.currency} seulement : les comptes en {', '.join(left_out)} ne sont pas comptés."
        )
    if uncategorized_count > 0:
        messages.append(
            f"{uncategorized_count} transactions non catégorisées ce mois-ci : "
            "le chiffre mis de côté peut être inexact."
        )
    if suspects > 0:
        messages.append(
            f"{suspects} virements probables non liés : "
            "un virement vers un livret non lié compte à tort comme une dépense."
        )

    return {
        "month": _label(year, month_number),
        "currency": scope.currency,
        "other_currencies": left_out,
        "income": income,
        "expenses": figures["expenses"],
        "saved": figures["saved"],
        "savings_rate": savings_rate,
        "transfers_to_savings": _transfers_to_savings(session, start, end),
        "top_expense_categories": _top_expense_categories(session, start, end),
        "previous": {
            "month": _label(prev_year, prev_month),
            "income": prev_figures["income"],
            "expenses": prev_figures["expenses"],
            "saved": prev_figures["saved"],
        },
        "warnings": {
            "uncategorized_count": uncategorized_count,
            "unlinked_transfer_suspects": suspects,
            "messages": messages,
        },
    }
