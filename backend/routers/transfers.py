"""REST routes for transfers between accounts (/transfers): link, unlink, suggestions, dismiss a suggestion."""

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from backend.database import get_db_session
from backend.models import Transaction
from backend.schemas import (
    TransferAssignRead,
    TransferAssignRequest,
    TransferDismissRequest,
    TransferLinkRequest,
    TransferSuggestionRead,
    TransferUnlinkRequest,
)
from backend.services.transfer_matcher import (
    AMOUNT_TOLERANCE,
    assign_transfer,
    clear_transfer,
    dismiss_transfer_pair,
    link_bracket_transfers,
    link_pair,
    suggest_heuristic_transfers,
)

router = APIRouter(prefix="/transfers", tags=["transfers"])


def _clear_stale_link(session: Session, tx: Transaction, new_partner_id: int) -> None:
    """Before relinking, free the former partner of tx when it is not the new partner."""
    if tx.linked_transaction_id is not None and tx.linked_transaction_id != new_partner_id:
        stale_partner = session.get(Transaction, tx.linked_transaction_id)
        if stale_partner is not None:
            stale_partner.is_transfer = False
            stale_partner.linked_transaction_id = None
            session.add(stale_partner)


@router.post("/link")
def link_transfer(payload: TransferLinkRequest, session: Session = Depends(get_db_session)) -> dict:
    """Link two transactions as the two sides of one transfer.

    Any previous link of either side is undone first. 422 when linking a transaction to itself,
    or a pair that cannot be one transfer (the list of suggestions may be out of date): a split
    operation, two operations of the same account, or amounts that are not opposite.
    """
    if payload.transaction_id == payload.linked_transaction_id:
        raise HTTPException(status_code=422, detail="Cannot link a transaction to itself")

    transaction = session.get(Transaction, payload.transaction_id)
    other = session.get(Transaction, payload.linked_transaction_id)
    if transaction is None or other is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    refusal = None
    if transaction.is_split or other.is_split:
        refusal = "Une opération ventilée ne peut pas être un virement."
    elif transaction.account_id == other.account_id:
        refusal = "Un virement relie deux comptes différents."
    elif abs(transaction.amount + other.amount) >= AMOUNT_TOLERANCE:
        refusal = "Un virement relie deux montants opposés."
    if refusal is not None:
        raise HTTPException(status_code=422, detail=refusal)

    _clear_stale_link(session, transaction, other.id)
    _clear_stale_link(session, other, transaction.id)

    link_pair(session, transaction, other)
    session.commit()
    return {"transaction_id": transaction.id, "linked_transaction_id": other.id}


@router.post("/assign", response_model=TransferAssignRead)
def assign_transfer_route(
    payload: TransferAssignRequest, session: Session = Depends(get_db_session)
) -> dict:
    """Make a transaction a transfer to an account.

    Links the opposite operation when the target account has it, otherwise leaves the
    transaction pending (linked at the next import of the target account), or creates the
    opposite operation when create_mirror is true. A debit toward a Credit (loan) or Carte
    (card) account always gets its mirror. 404 for an unknown transaction or account,
    422 for a split transaction, a closed target or the transaction's own account.
    """
    return assign_transfer(
        session, payload.transaction_id, payload.target_account_id, payload.create_mirror
    )


@router.post("/unlink")
def unlink_transfer(payload: TransferUnlinkRequest, session: Session = Depends(get_db_session)) -> dict:
    """Undo a transfer: both sides stop being transfers, and a pending target is forgotten."""
    clear_transfer(session, payload.transaction_id)
    return {"transaction_id": payload.transaction_id}


@router.get("/suggestions", response_model=list[TransferSuggestionRead])
def get_transfer_suggestions(session: Session = Depends(get_db_session)) -> list[dict]:
    """Probable transfer pairs (VIR label, opposite amounts, 3 days apart at most)."""
    return suggest_heuristic_transfers(session)


@router.post("/dismiss")
def dismiss_transfer(payload: TransferDismissRequest, session: Session = Depends(get_db_session)) -> dict:
    """Set a probable pair aside: it is not a transfer and is no longer suggested."""
    dismiss_transfer_pair(session, payload.transaction_id, payload.other_transaction_id)
    return {"dismissed": True}


@router.post("/relink-brackets")
def relink_brackets(session: Session = Depends(get_db_session)) -> dict:
    """Link again the transfers named in imported files ([Account] in QIF)."""
    return {"linked": link_bracket_transfers(session)}
