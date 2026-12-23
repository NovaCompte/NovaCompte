"""REST routes for payees (/payees): list, rename preview and rename/merge."""

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import PayeeRenamePreviewRequest, PayeeRenameRequest
from backend.services import payees

router = APIRouter(prefix="/payees", tags=["payees"])


@router.get("")
def list_payees(
    q: str | None = None,
    limit: int = Query(500, ge=1, le=5000),
    session: Session = Depends(get_db_session),
) -> list[dict]:
    """Distinct payees with their transaction count, optionally filtered by text `q`."""
    return payees.list_payees(session, q=q, limit=limit)


@router.post("/rename-preview")
def rename_preview(
    payload: PayeeRenamePreviewRequest, session: Session = Depends(get_db_session)
) -> dict:
    """Number of transactions a rename of `from_names` would change."""
    return payees.rename_preview(session, payload.from_names)


@router.post("/rename")
def rename(payload: PayeeRenameRequest, session: Session = Depends(get_db_session)) -> dict:
    """Rename every transaction of `from_names` to `to_name` (merging several payees into one)."""
    return payees.rename_payees(session, payload.from_names, payload.to_name)
