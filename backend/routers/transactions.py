"""REST routes for transactions (/transactions): create, edit, delete, split and cross-account search."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from backend.database import get_db_session
from backend.models import Transaction, TransactionSplit
from backend.schemas import (
    TransactionClearedUpdate,
    TransactionCreate,
    TransactionFlagUpdate,
    TransactionRead,
    TransactionSplitRead,
    TransactionSplitsUpdate,
    TransactionUpdate,
)
from backend.services import reconciliation, search, transactions_service

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.post("", response_model=TransactionRead, status_code=201)
def create_transaction(
    payload: TransactionCreate, session: Session = Depends(get_db_session)
) -> Transaction:
    return transactions_service.create_transaction(session, payload)


@router.get("/search")
def search_transactions(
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
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    sort: Literal["date", "payee", "amount", "category"] = "date",
    order: Literal["asc", "desc"] = "desc",
    session: Session = Depends(get_db_session),
) -> dict:
    """Cross-account search by amount, text, dates and category, paginated with limit/offset.

    Items include the editable fields (category_id, category_source, cleared_status) so the
    Transactions tab can edit rows inline in its "Tous les comptes" mode.
    """
    return search.search_transactions(
        session,
        amount=amount,
        tolerance=tolerance,
        direction=direction,
        text=text,
        account_id=account_id,
        date_from=date_from,
        date_to=date_to,
        category_id=category_id,
        uncategorized_only=uncategorized_only,
        flagged_only=flagged_only,
        pending_only=pending_only,
        skip_excluded_accounts=skip_excluded_accounts,
        limit=limit,
        offset=offset,
        include_edit_fields=True,
        sort=sort,
        order=order,
    )


@router.put("/{transaction_id}", response_model=TransactionRead)
def update_transaction(
    transaction_id: int, payload: TransactionUpdate, session: Session = Depends(get_db_session)
) -> TransactionRead:
    """Edit a transaction. Giving a transfer a category turns it back into an ordinary operation."""
    transaction = transactions_service.update_transaction(session, transaction_id, payload)
    return transactions_service.to_read_models(session, [transaction])[0]


@router.put("/{transaction_id}/flag", response_model=TransactionRead)
def set_transaction_flag(
    transaction_id: int,
    payload: TransactionFlagUpdate,
    session: Session = Depends(get_db_session),
) -> Transaction:
    """Set or remove the "!" marker of a transaction (404 unknown id, 422 note over 200 characters)."""
    return transactions_service.set_flag(session, transaction_id, payload.flagged, payload.note)


@router.put("/{transaction_id}/cleared", response_model=TransactionRead)
def set_transaction_cleared(
    transaction_id: int,
    payload: TransactionClearedUpdate,
    session: Session = Depends(get_db_session),
) -> Transaction:
    """Clear or un-clear a transaction; un-clearing a reconciled one needs confirm_reconciled (409 otherwise)."""
    return reconciliation.set_cleared(
        session, transaction_id, payload.cleared, payload.confirm_reconciled
    )


@router.delete("/{transaction_id}", status_code=204)
def delete_transaction(transaction_id: int, session: Session = Depends(get_db_session)) -> None:
    """Delete a transaction with its splits and suggestions, unlinking the other leg of a transfer."""
    transactions_service.delete_transaction(session, transaction_id)


@router.get("/{transaction_id}/splits", response_model=list[TransactionSplitRead])
def list_transaction_splits(
    transaction_id: int, session: Session = Depends(get_db_session)
) -> list[TransactionSplit]:
    return transactions_service.list_splits(session, transaction_id)


@router.put("/{transaction_id}/splits", response_model=list[TransactionSplitRead])
def set_transaction_splits(
    transaction_id: int,
    payload: TransactionSplitsUpdate,
    session: Session = Depends(get_db_session),
) -> list[TransactionSplit]:
    """Replace the split parts of a transaction (ventilation over several categories)."""
    return transactions_service.set_splits(session, transaction_id, payload)
