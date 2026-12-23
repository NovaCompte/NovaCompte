"""REST route of the Summary tab (/summary)."""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend.database import get_db_session
from backend.services.summary import build_summary

router = APIRouter(tags=["summary"])


@router.get("/summary")
def get_summary(session: Session = Depends(get_db_session)) -> dict:
    return build_summary(session)
