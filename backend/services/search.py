"""Transaction search: "have I already paid 21.20 EUR, what was it?"."""

import unicodedata
from datetime import date
from typing import Literal

from sqlalchemy import func
from sqlmodel import Session, select

from backend.models import Account, Category, CategorySuggestion, Transaction
from backend.services.suggestions_service import category_path
from backend.services.uncategorized import (
    excluded_account_ids,
    pending_transfer_conditions,
    uncategorized_conditions,
)
from backend.services.transfer_matcher import transfer_fields

_EPSILON = 1e-9
_MAX_LIMIT = 500


def _sorted_matches(matches: list, sort: str, order: str, categories: dict) -> list:
    """Re-sort search matches (already date desc, id desc) on another key.

    sorted() is stable, so equal keys keep the newest first order; payee and category names
    are compared without case or accents.
    """
    if sort == "date":
        return matches if order == "desc" else list(reversed(matches))
    if sort == "amount":
        def key(t):
            return t.amount
    elif sort == "payee":
        def key(t):
            return _fold(t.payee)
    else:
        def key(t):
            return _fold(categories[t.category_id].name) if t.category_id in categories else ""
    return sorted(matches, key=key, reverse=(order == "desc"))


def fold_text(value: str | None) -> str:
    """Lowercase and strip accents so that "CAFE" matches "café"."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


_fold = fold_text


def search_transactions(
    session: Session,
    *,
    amount: float | None = None,
    tolerance: float = 0.01,
    direction: Literal["any", "expense", "income"] = "any",
    text: str | None = None,
    account_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    category_id: int | None = None,
    uncategorized_only: bool = False,
    flagged_only: bool = False,
    pending_only: bool = False,
    skip_excluded_accounts: bool = False,
    limit: int = 50,
    offset: int = 0,
    include_edit_fields: bool = False,
    sort: Literal["date", "payee", "amount", "category"] = "date",
    order: Literal["asc", "desc"] = "desc",
) -> dict:
    """Search transactions by amount, text and filters.

    `amount` is an absolute value (a negative value is taken as its absolute
    value); `direction` restricts the sign: "expense" keeps amounts < 0,
    "income" keeps amounts > 0, "any" ignores the sign. `text` is matched
    without case or accents (literal substring, no wildcard) against payee,
    raw payee and memo. `uncategorized_only` keeps the uncategorized transactions as the
    counters define them (services.uncategorized). `flagged_only` keeps the lines marked "!". `pending_only`
    keeps the transfers still waiting for their other side. `skip_excluded_accounts` leaves out
    the accounts flagged exclude_from_uncategorized, so uncategorized_only gives the lines the
    Summary alert counts (services.uncategorized.counted_total). `limit` is clamped to [1, 500]. Results are
    sorted by date desc then id desc; `total` counts all matches, `items`
    holds `limit` rows after skipping the first `offset` (negative is 0).
    `include_edit_fields` adds `category_id`, `category_source` and
    `cleared_status` to each item (for inline editing in the UI).
    `sort`/`order` re-sort the matches before paging (payee and category
    names without case or accents); ties keep the date desc order.
    """
    limit = max(1, min(limit, _MAX_LIMIT))
    offset = max(0, offset)

    statement = select(Transaction)
    if account_id is not None:
        statement = statement.where(Transaction.account_id == account_id)
    if date_from is not None:
        statement = statement.where(Transaction.date >= date_from)
    if date_to is not None:
        statement = statement.where(Transaction.date <= date_to)
    if category_id is not None:
        statement = statement.where(Transaction.category_id == category_id)
    if uncategorized_only:
        statement = statement.where(*uncategorized_conditions())
    if flagged_only:
        statement = statement.where(Transaction.flagged.is_(True))
    if pending_only:
        statement = statement.where(*pending_transfer_conditions())
    if skip_excluded_accounts:
        excluded = excluded_account_ids(session)
        if excluded:
            statement = statement.where(Transaction.account_id.not_in(excluded))
    if direction == "expense":
        statement = statement.where(Transaction.amount < 0)
    elif direction == "income":
        statement = statement.where(Transaction.amount > 0)

    target = abs(amount) if amount is not None else None
    if target is not None:
        margin = tolerance + _EPSILON
        statement = statement.where(
            func.abs(Transaction.amount).between(target - margin, target + margin)
        )
    statement = statement.order_by(Transaction.date.desc(), Transaction.id.desc())

    needle = _fold(text) if text else ""
    matches: list[Transaction] = []
    for transaction in session.exec(statement).all():
        if target is not None and abs(abs(transaction.amount) - target) > tolerance + _EPSILON:
            continue
        if needle and not any(
            needle in _fold(field)
            for field in (transaction.payee, transaction.raw_payee, transaction.memo)
        ):
            continue
        matches.append(transaction)

    categories = {category.id: category for category in session.exec(select(Category)).all()}
    matches = _sorted_matches(matches, sort, order, categories)
    page = matches[offset : offset + limit]
    accounts = {account.id: account.name for account in session.exec(select(Account)).all()}

    pending_by_transaction: dict[int, CategorySuggestion] = {}
    page_ids = [transaction.id for transaction in page]
    if page_ids:
        pending_rows = session.exec(
            select(CategorySuggestion)
            .where(
                CategorySuggestion.status == "pending",
                CategorySuggestion.transaction_id.in_(page_ids),
            )
            .order_by(CategorySuggestion.id)
        ).all()
        for suggestion in pending_rows:
            pending_by_transaction[suggestion.transaction_id] = suggestion

    items = []
    for transaction in page:
        category = categories.get(transaction.category_id)
        suggestion = pending_by_transaction.get(transaction.id)
        suggested_category = categories.get(suggestion.category_id) if suggestion else None
        items.append(
            {
                "id": transaction.id,
                "date": transaction.date.isoformat(),
                "amount": float(transaction.amount),
                "account_id": transaction.account_id,
                "account_name": accounts.get(transaction.account_id),
                "payee": transaction.payee,
                "memo": transaction.memo,
                "category_path": category_path(category, categories) if category else None,
                "is_transfer": transaction.is_transfer,
                "is_split": transaction.is_split,
                "flagged": transaction.flagged,
                "flag_note": transaction.flag_note,
                "pending_suggestion": (
                    {
                        "id": suggestion.id,
                        "category_path": (
                            category_path(suggested_category, categories)
                            if suggested_category
                            else None
                        ),
                        "reason": suggestion.reason,
                    }
                    if suggestion
                    else None
                ),
            }
        )
    fields = transfer_fields(session, page)
    for item, transaction in zip(items, page):
        item.update(fields[transaction.id])
    if include_edit_fields:
        for item, transaction in zip(items, page):
            item["category_id"] = transaction.category_id
            item["category_source"] = transaction.category_source
            item["cleared_status"] = transaction.cleared_status
    return {"total": len(matches), "items": items}
