"""Payee management: list, rename and merge (rename several names into one)."""

from collections import Counter
from datetime import datetime, timezone

from sqlmodel import Session, select

from backend.models import Category, Transaction
from backend.services.errors import ValidationError
from backend.services.search import fold_text
from backend.services.suggestions_service import category_path


def list_payees(session: Session, q: str | None = None, limit: int = 500) -> list[dict]:
    """Group transactions by exact `payee`.

    `q` is matched without case or accents. Rows are sorted by `count` desc then
    `payee`. A split transaction counts once with its full amount and its own
    `category_id` (split parts are ignored). `top_category_path` is the most
    frequent category among the categorized transactions of the group.
    """
    needle = fold_text(q.strip()) if q else ""
    groups: dict[str, dict] = {}
    rows = session.exec(
        select(
            Transaction.payee,
            Transaction.amount,
            Transaction.date,
            Transaction.account_id,
            Transaction.category_id,
        )
    ).all()
    for payee, amount, day, account_id, category_id in rows:
        group = groups.get(payee)
        if group is None:
            if needle and needle not in fold_text(payee):
                continue
            group = groups[payee] = {
                "count": 0,
                "total": 0.0,
                "last_date": day,
                "accounts": set(),
                "categories": Counter(),
            }
        group["count"] += 1
        group["total"] += amount
        if day > group["last_date"]:
            group["last_date"] = day
        group["accounts"].add(account_id)
        if category_id is not None:
            group["categories"][category_id] += 1

    categories = {category.id: category for category in session.exec(select(Category)).all()}
    result = []
    for payee, group in groups.items():
        top_path = None
        known = [
            (-count, category_path(categories[category_id], categories))
            for category_id, count in group["categories"].items()
            if category_id in categories
        ]
        if known:
            top_path = min(known)[1]
        result.append(
            {
                "payee": payee,
                "count": group["count"],
                "total": round(group["total"], 2),
                "last_date": group["last_date"].isoformat(),
                "accounts": len(group["accounts"]),
                "top_category_path": top_path,
            }
        )
    result.sort(key=lambda row: (-row["count"], row["payee"]))
    return result[: max(0, limit)]


def _clean_from_names(from_names: list[str]) -> list[str]:
    """Deduplicate the source names, keeping order; raise ValidationError when empty."""
    names = list(dict.fromkeys(from_names))
    if not names:
        raise ValidationError(
            "At least one payee is required", "Au moins un bénéficiaire est requis."
        )
    return names


def rename_preview(session: Session, from_names: list[str]) -> dict:
    """Number of transactions whose payee is one of `from_names`."""
    names = _clean_from_names(from_names)
    transactions = session.exec(select(Transaction.id).where(Transaction.payee.in_(names))).all()
    return {"transactions": len(transactions)}


def rename_payees(session: Session, from_names: list[str], to_name: str) -> dict:
    """Set `payee` to `to_name` on every transaction named in `from_names`.

    Only `payee` changes (never `raw_payee` or `normalized_payee`). Transactions
    already named `to_name` are left untouched and not counted.
    """
    target = to_name.strip()
    if not target:
        raise ValidationError(
            "New payee name is required", "Le nouveau nom du bénéficiaire est obligatoire."
        )
    names = _clean_from_names(from_names)
    now = datetime.now(timezone.utc)
    updated = 0
    for transaction in session.exec(select(Transaction).where(Transaction.payee.in_(names))).all():
        if transaction.payee == target:
            continue
        transaction.payee = target
        transaction.updated_at = now
        session.add(transaction)
        updated += 1
    session.commit()
    return {"updated": updated}
