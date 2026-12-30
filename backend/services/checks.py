"""Data health checks, exposed to Claude through the MCP check_data tool."""

from sqlalchemy import exists
from sqlmodel import Session, SQLModel, func, select

from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    ImportBatch,
    Transaction,
    TransactionSplit,
)
from backend.services.card_checks import positive_cards
from backend.services.transfer_matcher import suggest_heuristic_transfers
from backend.services.uncategorized import excluded_condition, uncategorized_conditions

PROBABLE_TRANSFERS_LIMIT = 20
SPLIT_TOLERANCE = 0.01
ORPHAN_IDS_LIMIT = 20


def _uncategorized_by_account(session: Session) -> list[dict]:
    """Count of uncategorized, non-split, non-transfer transactions per account, largest first.

    Accounts flagged exclude_from_uncategorized and closed accounts are left out, as in the Summary alert.
    """
    rows = session.exec(
        select(Account.id, Account.name, func.count(Transaction.id))
        .join(Transaction, Transaction.account_id == Account.id)
        .where(*uncategorized_conditions(), ~excluded_condition())
        .group_by(Account.id, Account.name)
    ).all()
    entries = [
        {"account_id": account_id, "account_name": name, "count": count}
        for account_id, name, count in rows
        if count > 0
    ]
    entries.sort(key=lambda entry: (-entry["count"], entry["account_id"]))
    return entries


def _split_mismatches(session: Session) -> list[dict]:
    """Split transactions whose parts do not add up to the amount (tolerance SPLIT_TOLERANCE, 0.01)."""
    split_sums = dict(
        session.exec(
            select(TransactionSplit.transaction_id, func.sum(TransactionSplit.amount)).group_by(
                TransactionSplit.transaction_id
            )
        ).all()
    )
    split_transactions = session.exec(
        select(Transaction).where(Transaction.is_split.is_(True)).order_by(Transaction.id)
    ).all()

    mismatches = []
    for transaction in split_transactions:
        splits_sum = round(split_sums.get(transaction.id) or 0.0, 2)
        amount = round(transaction.amount, 2)
        if round(abs(splits_sum - amount), 2) >= SPLIT_TOLERANCE:
            mismatches.append(
                {
                    "transaction_id": transaction.id,
                    "amount": amount,
                    "splits_sum": splits_sum,
                }
            )
    return mismatches


def _last_import_by_account(session: Session) -> list[dict]:
    """Date of the last import of each open account (None when never imported)."""
    last_imports = dict(
        session.exec(
            select(ImportBatch.account_id, func.max(ImportBatch.imported_at)).group_by(
                ImportBatch.account_id
            )
        ).all()
    )
    accounts = session.exec(
        select(Account).where(Account.is_closed.is_(False)).order_by(Account.sort_order, Account.id)
    ).all()
    entries = []
    for account in accounts:
        last_import = last_imports.get(account.id)
        entries.append(
            {
                "account_id": account.id,
                "account_name": account.name,
                "last_import_at": last_import.isoformat() if last_import else None,
            }
        )
    return entries


def _split_parts_without_category(session: Session) -> list[dict]:
    """Split parts with no category, or with a category id that does not exist.

    A split operation never counts as uncategorized (its parts carry the categories), so a
    part without category was invisible: Money imports can bring some, and two parts with
    category_id 0 were found on the rebuilt base (turned into NULL by migrate_split_category_zero).
    One entry per part: {transaction_id, split_id, amount, category_id}.
    """
    rows = session.exec(
        select(TransactionSplit)
        .outerjoin(Category, Category.id == TransactionSplit.category_id)
        .where(Category.id.is_(None))
        .order_by(TransactionSplit.transaction_id, TransactionSplit.id)
    ).all()
    return [
        {
            "transaction_id": split.transaction_id,
            "split_id": split.id,
            "amount": round(split.amount, 2),
            "category_id": split.category_id,
        }
        for split in rows
    ]


def _orphan_references(session: Session) -> list[dict]:
    """Rows whose foreign key names a row that does not exist, one entry per column concerned.

    SQLite does not enforce the foreign keys of this application (existing bases may hold such
    orphans, which enforcement would turn into errors), so they are only reported. Read only.
    Each entry: {table, column, references, count, row_ids (first ORPHAN_IDS_LIMIT)}.
    """
    found = []
    for table in SQLModel.metadata.sorted_tables:
        for foreign_key in sorted(table.foreign_keys, key=lambda key: key.parent.name):
            column = foreign_key.parent
            referenced = foreign_key.column.table.alias()  # a table may reference itself
            row_id = list(table.primary_key.columns)[0]
            rows = session.exec(
                select(row_id)
                .where(column.is_not(None), ~exists().where(referenced.c[foreign_key.column.name] == column))
                .order_by(row_id)
            ).all()
            if rows:
                found.append(
                    {
                        "table": table.name,
                        "column": column.name,
                        "references": foreign_key.column.table.name,
                        "count": len(rows),
                        "row_ids": list(rows[:ORPHAN_IDS_LIMIT]),
                    }
                )
    return found


def check_data(session: Session) -> dict:
    """Run every check and return one dict.

    Keys: uncategorized_by_account, pending_suggestions, probable_transfers (count and the
    first PROBABLE_TRANSFERS_LIMIT, 20), accounts_without_availability, split_mismatches,
    split_parts_without_category, orphan_references, positive_cards (see
    card_checks), last_import_by_account. Accounts tracked separately are not
    listed without availability: it has no effect on them.
    """
    pending_suggestions = session.exec(
        select(func.count(CategorySuggestion.id)).where(CategorySuggestion.status == "pending")
    ).one()
    transfers = suggest_heuristic_transfers(session)
    accounts_without_availability = session.exec(
        select(Account)
        .where(
            Account.is_closed.is_(False),
            Account.tracked_separately.is_(False),
            Account.availability.is_(None),
        )
        .order_by(Account.sort_order, Account.id)
    ).all()

    return {
        "uncategorized_by_account": _uncategorized_by_account(session),
        "pending_suggestions": pending_suggestions,
        "probable_transfers": {
            "count": len(transfers),
            "items": transfers[:PROBABLE_TRANSFERS_LIMIT],
        },
        "accounts_without_availability": [
            {"id": account.id, "name": account.name} for account in accounts_without_availability
        ],
        "split_mismatches": _split_mismatches(session),
        "split_parts_without_category": _split_parts_without_category(session),
        "orphan_references": _orphan_references(session),
        "positive_cards": positive_cards(session),
        "last_import_by_account": _last_import_by_account(session),
    }
