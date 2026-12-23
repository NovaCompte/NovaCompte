"""Import history and undo: list import batches, preview and perform the deletion of a batch."""

from sqlmodel import Session, func, select

from backend import database
from backend.models import (
    Account,
    CategorySuggestion,
    ImportBatch,
    PortfolioOperation,
    Transaction,
    TransactionSplit,
)
from backend.services.backup import create_backup
from backend.services.errors import ConflictError, NotFoundError
from backend.services.transactions_service import delete_transaction_rows

_MODIFIED_SOURCES = ("manual", "suggestion")


def _get_batch(session: Session, batch_id: int) -> ImportBatch:
    """Return an import batch or raise NotFoundError."""
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        raise NotFoundError("Import batch not found", "Lot d'import introuvable")
    return batch


def _undoable_batch(session: Session, batch_id: int) -> ImportBatch:
    """Return the batch, or raise ConflictError for a Money import of an account with securities.

    Its buys and sales belong to no batch: deleting only its operations would leave a false account.
    """
    batch = _get_batch(session, batch_id)
    journal = select(PortfolioOperation.id).where(PortfolioOperation.account_id == batch.account_id).limit(1)
    if batch.format == "MNY" and session.exec(journal).first() is not None:
        message = "Cet import Money contient des titres : il ne s'annule pas compte par compte. Restaurez la sauvegarde faite avant l'import."
        raise ConflictError(message, message)
    return batch


def _batch_transactions(session: Session, batch_id: int) -> list[Transaction]:
    """Transactions still attached to an import batch."""
    return list(
        session.exec(select(Transaction).where(Transaction.import_batch_id == batch_id)).all()
    )


def list_batches(session: Session, account_id: int | None = None) -> list[dict]:
    """Import batches, newest first, with the account name and the number of transactions remaining.

    `remaining` drops when transactions of the batch are deleted one by one; 0 means nothing left to undo.
    """
    statement = select(ImportBatch, Account.name).join(Account, Account.id == ImportBatch.account_id)
    if account_id is not None:
        statement = statement.where(ImportBatch.account_id == account_id)
    statement = statement.order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
    rows = session.exec(statement).all()

    remaining_by_batch = dict(
        session.exec(
            select(Transaction.import_batch_id, func.count())
            .where(Transaction.import_batch_id.is_not(None))
            .group_by(Transaction.import_batch_id)
        ).all()
    )
    return [
        {
            "id": batch.id,
            "account_id": batch.account_id,
            "account_name": account_name,
            "filename": batch.filename,
            "format": batch.format,
            "imported_at": batch.imported_at,
            "count_total": batch.count_total,
            "count_new": batch.count_new,
            "count_duplicates": batch.count_duplicates,
            "count_uncategorized": batch.count_uncategorized,
            "remaining": remaining_by_batch.get(batch.id, 0),
        }
        for batch, account_name in rows
    ]


def undo_preview(session: Session, batch_id: int) -> dict:
    """Counts shown before undoing an import: transactions, modified since import, reconciled, transfers
    linked to other accounts, splits and suggestions that would be deleted.

    A category set by the user (manual or accepted suggestion) or a split the user edited (which
    marks the operation manual) counts as modified; the splits and transfer links made by the
    import itself do not.
    """
    _undoable_batch(session, batch_id)
    transactions = _batch_transactions(session, batch_id)
    ids = {transaction.id for transaction in transactions}

    # Splits and transfer links are created by the import itself: only the user's choices count.
    modified = sum(
        1 for transaction in transactions if transaction.category_source in _MODIFIED_SOURCES
    )
    reconciled = sum(
        1 for transaction in transactions if transaction.cleared_status == "reconciled"
    )
    linked_outside = sum(
        1
        for transaction in transactions
        if transaction.linked_transaction_id is not None
        and transaction.linked_transaction_id not in ids
    )
    splits = suggestions = 0
    if ids:
        splits = session.exec(
            select(func.count())
            .select_from(TransactionSplit)
            .where(TransactionSplit.transaction_id.in_(ids))
        ).one()
        suggestions = session.exec(
            select(func.count())
            .select_from(CategorySuggestion)
            .where(CategorySuggestion.transaction_id.in_(ids))
        ).one()

    return {
        "batch_id": batch_id,
        "transactions": len(transactions),
        "modified_since_import": modified,
        "reconciled": reconciled,
        "linked_transfers_outside": linked_outside,
        "splits": splits,
        "suggestions": suggestions,
    }


def undo_import(session: Session, batch_id: int) -> dict:
    """Undo an import: back up the database, delete its transactions (with splits and suggestions,
    unlinking transfer legs outside the batch) and the batch itself.

    Returns the deletion counts and the backup file name.
    """
    batch = _undoable_batch(session, batch_id)
    backup_path = create_backup(database.DB_PATH, database.BACKUPS_DIR)
    transactions = _batch_transactions(session, batch_id)
    result = delete_transaction_rows(session, transactions)
    session.delete(batch)
    session.commit()
    return {**result, "backup": backup_path.name}
