"""Category suggestions: Claude or the local classifier proposes, the user validates.

`propose` never writes `transactions.category_id`. Only `accept` does, and it
mirrors a manual categorization (payee memory is fed).
"""

from datetime import datetime, timezone

from sqlmodel import Session, select

from backend.models import Account, Category, CategorySuggestion, Transaction
from backend.services.categorizer import feed_payee_memory
from backend.services.errors import ConflictError, NotFoundError, ServiceError, ValidationError
from backend.services.payee_normalize import normalize_payee


def _now() -> datetime:
    """Current UTC time, used for the decision dates of the proposals."""
    return datetime.now(timezone.utc)


# Ids put in one IN (...): far under SQLite's limit of bound values.
_CHUNK = 500


def pending_ids(session: Session) -> set[int]:
    """Ids of the operations that have a pending suggestion."""
    return set(
        session.exec(
            select(CategorySuggestion.transaction_id).where(CategorySuggestion.status == "pending")
        ).all()
    )


def _by_chunks(session: Session, model, column, ids: list[int]) -> list:
    """Rows of model whose column is in ids, read in slices."""
    rows: list = []
    for start in range(0, len(ids), _CHUNK):
        rows.extend(session.exec(select(model).where(column.in_(ids[start:start + _CHUNK]))).all())
    return rows


def discard_pending(session: Session, transaction_id: int) -> None:
    """Mark the pending suggestion of a transaction as rejected. Does not commit."""
    pending = session.exec(
        select(CategorySuggestion).where(
            CategorySuggestion.transaction_id == transaction_id,
            CategorySuggestion.status == "pending",
        )
    ).all()
    now = _now()
    for suggestion in pending:
        suggestion.status = "rejected"
        suggestion.decided_at = now
        session.add(suggestion)


def _refusal_reason(transaction: Transaction | None, category: Category | None) -> str | None:
    """Why a category cannot be proposed for an operation, in French, or None when it can.

    Refused: unknown operation or category, split operation, transfer, archived category.
    """
    if transaction is None:
        return "Transaction introuvable"
    if category is None:
        return "Catégorie introuvable"
    if transaction.is_split:
        return "Transaction ventilée"
    if transaction.is_transfer:
        return "Transaction de transfert"
    if category.is_archived:
        return "Catégorie archivée"
    return None


def classifier_item(transaction_id: int, category_id: int, confidence: float) -> dict:
    """A propose() item for a local classifier prediction."""
    return {
        "transaction_id": transaction_id,
        "category_id": category_id,
        "reason": f"Classifieur local, confiance {round(confidence * 100)} %",
    }


def propose(session: Session, items: list[dict], source: str = "claude") -> dict:
    # Inside a batch, the last line for a transaction wins.
    """Record category proposals (from Claude or the classifier) without applying them.

    items: [{transaction_id, category_id, reason?}]. Within one call the last line of an
    operation wins; a new proposal replaces the pending one of the operation. Lines are
    checked one by one, a refused line does not block the others. Returns
    {accepted: [{transaction_id, suggestion_id}], refused: [{transaction_id, reason}]}.
    """
    last_by_transaction: dict[int, dict] = {}
    for item in items:
        last_by_transaction[item["transaction_id"]] = item

    accepted: list[dict] = []
    refused: list[dict] = []
    created: list[tuple[int, CategorySuggestion]] = []

    # Read once for the whole batch: the classifier can propose thousands of lines.
    ids = list(last_by_transaction)
    transactions = {row.id: row for row in _by_chunks(session, Transaction, Transaction.id, ids)}
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    waiting = pending_ids(session)

    for transaction_id, item in last_by_transaction.items():
        transaction = transactions.get(transaction_id)
        category = categories.get(item["category_id"])
        reason = _refusal_reason(transaction, category)
        if reason is not None:
            refused.append({"transaction_id": transaction_id, "reason": reason})
            continue

        if transaction_id in waiting:
            discard_pending(session, transaction_id)
        suggestion = CategorySuggestion(
            transaction_id=transaction_id,
            category_id=item["category_id"],
            reason=item.get("reason"),
            source=source,
        )
        session.add(suggestion)
        created.append((transaction_id, suggestion))

    session.flush()  # gives the ids, read before the commit expires the objects
    accepted = [{"transaction_id": transaction_id, "suggestion_id": suggestion.id} for transaction_id, suggestion in created]
    session.commit()
    return {"accepted": accepted, "refused": refused}


def category_path(category: Category, categories: dict[int, Category]) -> str:
    """"Parent > Child" of a category (only its name for a root), from a dict of every category by id."""
    if category.parent_id is not None and category.parent_id in categories:
        return f"{categories[category.parent_id].name} > {category.name}"
    return category.name


def list_pending(session: Session) -> list[dict]:
    """Pending proposals, oldest first, with what the "A valider" view shows: operation, account, category path, source and reason."""
    rows = session.exec(
        select(CategorySuggestion, Transaction, Account, Category)
        .join(Transaction, Transaction.id == CategorySuggestion.transaction_id)
        .join(Account, Account.id == Transaction.account_id)
        .join(Category, Category.id == CategorySuggestion.category_id)
        .where(CategorySuggestion.status == "pending")
        .order_by(CategorySuggestion.created_at, CategorySuggestion.id)
    ).all()
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    return [
        {
            "id": suggestion.id,
            "transaction_id": transaction.id,
            "date": transaction.date.isoformat(),
            "account_id": account.id,
            "account_name": account.name,
            "payee": transaction.payee,
            "memo": transaction.memo,
            "amount": transaction.amount,
            "category_id": category.id,
            "category_path": category_path(category, categories),
            "reason": suggestion.reason,
            "source": suggestion.source,
            "created_at": suggestion.created_at.isoformat(),
        }
        for suggestion, transaction, account, category in rows
    ]


def _get_suggestion(session: Session, suggestion_id: int) -> CategorySuggestion:
    """Load a proposal or raise NotFoundError."""
    suggestion = session.get(CategorySuggestion, suggestion_id)
    if suggestion is None:
        raise NotFoundError("Proposition introuvable")
    return suggestion


def _require_pending(suggestion: CategorySuggestion) -> None:
    """Raise ConflictError when the proposal was already accepted or rejected."""
    if suggestion.status != "pending":
        raise ConflictError(f"Proposition déjà traitée ({suggestion.status})")


def _result(suggestion: CategorySuggestion) -> dict:
    """Short serialization of a decided proposal: id, transaction_id, category_id, status, decided_at."""
    return {
        "id": suggestion.id,
        "transaction_id": suggestion.transaction_id,
        "category_id": suggestion.category_id,
        "status": suggestion.status,
        "decided_at": suggestion.decided_at.isoformat() if suggestion.decided_at else None,
    }


def accept(session: Session, suggestion_id: int, category_id: int | None = None) -> dict:
    """Apply a pending proposal: the operation takes the category (or category_id when the user picked another).

    The category must exist and not be archived; the operation must still be neither split nor
    a transfer. The category source becomes "suggestion" and the payee memory is fed, as for a
    manual choice.
    """
    suggestion = _get_suggestion(session, suggestion_id)
    _require_pending(suggestion)

    final_category_id = category_id if category_id is not None else suggestion.category_id
    category = session.get(Category, final_category_id)
    if category is None:
        raise ValidationError("Catégorie introuvable")
    if category.is_archived:
        raise ValidationError("Catégorie archivée")

    transaction = session.get(Transaction, suggestion.transaction_id)
    if transaction is None:
        raise NotFoundError("Transaction introuvable")
    if transaction.is_split:
        raise ValidationError("Transaction ventilée")
    if transaction.is_transfer:
        raise ValidationError("Transaction de transfert")

    transaction.category_id = final_category_id
    transaction.category_source = "suggestion"
    transaction.updated_at = _now()
    session.add(transaction)
    feed_payee_memory(
        session,
        transaction.normalized_payee or normalize_payee(transaction.payee),
        final_category_id,
    )

    suggestion.status = "accepted"
    suggestion.decided_at = _now()
    session.add(suggestion)
    session.commit()
    session.refresh(suggestion)
    return _result(suggestion)


def reject(session: Session, suggestion_id: int) -> dict:
    """Mark a pending proposal as rejected; the operation does not change."""
    suggestion = _get_suggestion(session, suggestion_id)
    _require_pending(suggestion)
    suggestion.status = "rejected"
    suggestion.decided_at = _now()
    session.add(suggestion)
    session.commit()
    session.refresh(suggestion)
    return _result(suggestion)


def accept_all(session: Session) -> dict:
    """Accept every pending proposal, oldest first, each in its own transaction.

    A proposal that can no longer apply (split meanwhile, archived category...) is rolled back
    and reported in failed, without stopping the others. Returns {accepted, failed}.
    """
    pending_ids = session.exec(
        select(CategorySuggestion.id)
        .where(CategorySuggestion.status == "pending")
        .order_by(CategorySuggestion.created_at, CategorySuggestion.id)
    ).all()

    accepted = 0
    failed: list[dict] = []
    for suggestion_id in pending_ids:
        try:
            accept(session, suggestion_id)
            accepted += 1
        except ServiceError as error:
            session.rollback()
            failed.append({"id": suggestion_id, "message": error.message})
    return {"accepted": accepted, "failed": failed}
