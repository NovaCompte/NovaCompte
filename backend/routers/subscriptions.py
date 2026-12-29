"""REST routes of the Abonnements tab (/subscriptions): regular payments followed, proposed, cancelled.

Thin wrappers around subscriptions_service. Every write returns the whole overview, since one decision
moves a payment from a list to another and changes the totals.
"""

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import SubscriptionDecisions, SubscriptionLinks, SubscriptionUpdate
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


@router.get("/{subscription_id}/links")
def get_links(
    subscription_id: int, include_separate: bool = False, text: str = Query("", max_length=200), session: Session = Depends(get_db_session)
) -> dict:
    """Names and operations of a decision, those taken out of it, and those that could belong to it, or that text finds."""
    return subscriptions_service.links(session, subscription_id, include_separate, text)


@router.post("/{subscription_id}/links")
def set_links(
    subscription_id: int, payload: SubscriptionLinks, include_separate: bool = False, session: Session = Depends(get_db_session)
) -> dict:
    """Attach operations to a decision, whose names are then recognized, or take them out of it."""
    change = subscriptions_service.attach if payload.attached else subscriptions_service.detach
    change(session, subscription_id, payload.transaction_ids)
    return subscriptions_service.overview(session, include_separate)


@router.delete("/{subscription_id}/names/{name_id}")
def forget_name(subscription_id: int, name_id: int, include_separate: bool = False, session: Session = Depends(get_db_session)) -> dict:
    """Drop a name learned by attaching an operation."""
    subscriptions_service.forget_name(session, subscription_id, name_id)
    return subscriptions_service.overview(session, include_separate)


@router.delete("/{subscription_id}")
def forget(subscription_id: int, include_separate: bool = False, session: Session = Depends(get_db_session)) -> dict:
    """Drop a decision; its payments are proposed again. No operation is touched."""
    subscriptions_service.forget(session, subscription_id)
    return subscriptions_service.overview(session, include_separate)
