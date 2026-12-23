"""REST route of the classifier: its evaluation for the Classifieur view of the Regles tab."""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend.database import get_db_session
from backend.services import classifier

router = APIRouter(prefix="/classifier", tags=["classifier"])


@router.get("/evaluate")
def evaluate_classifier(session: Session = Depends(get_db_session)) -> dict:
    """Precision and coverage of the classifier at several thresholds (see classifier.evaluate)."""
    return classifier.evaluate(session)
