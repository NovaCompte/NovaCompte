"""REST routes of the Abonnements tab (/subscriptions): regular payments followed, proposed, cancelled.

Thin wrappers around subscriptions_service. Every write returns the whole overview, since one decision
moves a payment from a list to another and changes the totals.
"""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import SubscriptionDecisions, SubscriptionUpdate
from backend.services import subscriptions_service

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])


@router.get("")
def get_overview(include_separate: bool = False, session: Session = Depends(get_db_session)) -> dict:
    """Followed payments, proposals, cancelled and dismissed ones, cost and alerts.

    include_separate also reads the accounts tracked separately.
    """
    return subscriptions_service.overview(session, include_separate)


@router.get("/alerts")
def get_alerts(session: Session = Depends(get_db_session)) -> dict:
    """What the dashboard shows: the alerts, and how many regular payments wait for a decision."""
    return subscriptions_service.dashboard_alerts(session)


@router.post("")
def decide(payload: SubscriptionDecisions, include_separate: bool = False, session: Session = Depends(get_db_session)) -> dict:
    """Follow or dismiss proposals, or follow an expense added by hand; all or nothing."""
    subscriptions_service.decide(session, [item.model_dump() for item in payload.decisions])
    return subscriptions_service.overview(session, include_separate)


@router.patch("/{subscription_id}")
def update(
    subscription_id: int, payload: SubscriptionUpdate, include_separate: bool = False, session: Session = Depends(get_db_session)
) -> dict:
    """Change the name, kind, rhythm, note or status of a decision, or silence its alerts (seen)."""
    subscriptions_service.update(session, subscription_id, payload.model_dump(exclude_unset=True))
    return subscriptions_service.overview(session, include_separate)


@router.delete("/{subscription_id}")
def forget(subscription_id: int, include_separate: bool = False, session: Session = Depends(get_db_session)) -> dict:
    """Drop a decision; its payments are proposed again. No operation is touched."""
    subscriptions_service.forget(session, subscription_id)
    return subscriptions_service.overview(session, include_separate)
