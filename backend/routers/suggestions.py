"""REST routes for category suggestions awaiting review (/suggestions).

Suggestions come from the categorizer and from Claude (MCP propose_categories); only the
user accepts or rejects them.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Body, Depends
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import SuggestionAcceptRequest
from backend.services import suggestions_service

router = APIRouter(prefix="/suggestions", tags=["suggestions"])


@router.get("")
def list_suggestions(
    status: Literal["pending"] = "pending", session: Session = Depends(get_db_session)
) -> list[dict]:
    return suggestions_service.list_pending(session)


@router.post("/accept-all")
def accept_all_suggestions(session: Session = Depends(get_db_session)) -> dict:
    return suggestions_service.accept_all(session)


@router.post("/{suggestion_id}/accept")
def accept_suggestion(
    suggestion_id: int,
    payload: Optional[SuggestionAcceptRequest] = Body(default=None),
    session: Session = Depends(get_db_session),
) -> dict:
    """Accept a suggestion, optionally with another category chosen by the user."""
    category_id = payload.category_id if payload is not None else None
    return suggestions_service.accept(session, suggestion_id, category_id)


@router.post("/{suggestion_id}/reject")
def reject_suggestion(suggestion_id: int, session: Session = Depends(get_db_session)) -> dict:
    return suggestions_service.reject(session, suggestion_id)
