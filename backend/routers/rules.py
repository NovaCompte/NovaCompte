"""REST routes for categorization rules (/rules): CRUD, preview, bulk application and diagnostics."""

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, Query
from sqlmodel import Session, func, select

from backend.database import get_db_session
from backend.models import Transaction
from backend.schemas import (
    RuleApplyRequest,
    RuleCreate,
    RuleRead,
    RuleReadWithCounts,
    RuleUpdate,
)
from backend.services import rules_service, suggestions_service
from backend.services.categorizer import (
    applicable_rules,
    closed_account_ids,
    MatchInput,
    TransferHabits,
    categorize_with_source,
    get_thresholds,
    load_active_rules,
    memory_by_payee,
    plain_rules,
)
from backend.services.classifier import get_model
from backend.services.errors import NotFoundError, ValidationError
from backend.services.payee_normalize import normalize_payee
from backend.services.transfer_matcher import assign_transfer
from backend.services.uncategorized import uncategorized_conditions

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("", response_model=list[RuleReadWithCounts], response_model_exclude_unset=True)
def list_rules(with_counts: bool = False, session: Session = Depends(get_db_session)) -> list[dict]:
    """Every rule; with_counts adds match_count, the number of operations each rule matches today."""
    rows = [rules_service.rule_read(rule) for rule in rules_service.list_rules(session)]
    if with_counts:
        counts = rules_service.rule_match_counts(session)
        for row in rows:
            row["match_count"] = counts.get(row["id"], 0)
    return rows


@router.post("", response_model=RuleRead, status_code=201)
def create_rule(payload: RuleCreate, session: Session = Depends(get_db_session)) -> dict:
    """Create a rule from the editor (source user); 422 for an invalid payload."""
    return rules_service.rule_read(rules_service.create_rule(session, payload))


@router.post("/preview")
def preview_rule(payload: RuleCreate, session: Session = Depends(get_db_session)) -> dict:
    """Operations an unsaved rule would categorize, for the live preview of the editor; nothing is written."""
    return rules_service.preview_rule(session, payload)


# Static paths stay above the /{rule_id} routes so they are never read as an id.
@router.get("/conflicts")
def rule_conflicts(session: Session = Depends(get_db_session)) -> list[dict]:
    """Operations matched by active rules of at least two different categories (Diagnostic view)."""
    return rules_service.rule_conflicts(session)


@router.get("/unrecognized-payees")
def unrecognized_payees(
    limit: int = Query(100, ge=1, le=500), session: Session = Depends(get_db_session)
) -> list[dict]:
    """Uncategorized operations grouped by normalized payee, at most limit groups (Diagnostic view)."""
    return rules_service.unrecognized_payees(session, limit=limit)


@router.get("/draft-from-transaction/{transaction_id}")
def draft_from_transaction(
    transaction_id: int, session: Session = Depends(get_db_session)
) -> dict:
    """A rule draft pre-filled from an operation (first 3 words of its payee without digits), for "Creer une regle"."""
    return rules_service.draft_from_transaction(session, transaction_id)


@router.put("/{rule_id}", response_model=RuleRead)
def update_rule(
    rule_id: int, payload: RuleUpdate, session: Session = Depends(get_db_session)
) -> dict:
    """Replace every editable field of a rule; 404 unknown id, 422 invalid payload."""
    return rules_service.rule_read(rules_service.update_rule(session, rule_id, payload))


@router.delete("/{rule_id}", status_code=204)
def delete_rule(rule_id: int, session: Session = Depends(get_db_session)) -> None:
    """Delete a rule; categorized operations keep their category."""
    rules_service.delete_rule(session, rule_id)


@router.post("/{rule_id}/apply")
def apply_rule(
    rule_id: int,
    payload: RuleApplyRequest = Body(default_factory=RuleApplyRequest),
    session: Session = Depends(get_db_session),
) -> dict:
    """Apply a rule to the operations present: uncategorized ones only, or all with include_categorized."""
    return rules_service.apply_rule(
        session, rule_id, include_categorized=payload.include_categorized
    )


@router.post("/{rule_id}/activate", response_model=RuleRead)
def activate_rule(rule_id: int, session: Session = Depends(get_db_session)) -> dict:
    """Make a rule active (a proposed rule is accepted this way); it is not applied to the operations present."""
    return rules_service.rule_read(rules_service.set_status(session, rule_id, "active"))


@router.post("/{rule_id}/disable", response_model=RuleRead)
def disable_rule(rule_id: int, session: Session = Depends(get_db_session)) -> dict:
    """Make a rule inactive; it no longer categorizes imports."""
    return rules_service.rule_read(rules_service.set_status(session, rule_id, "disabled"))


@router.post("/apply")
def apply_rules_to_uncategorized(session: Session = Depends(get_db_session)) -> dict:
    """Categorize every uncategorized, non-split, non-transfer transaction (rules, memory, classifier).

    A rule that targets a transfer account makes the transaction a transfer instead (linked or
    pending). Rows that became a transfer earlier in the run are skipped, and transfer rules that
    cannot apply to a row (its own account, a closed account) are left out of its matching.
    One commit for the whole run: a failure leaves nothing half done.
    Returns {"updated": n, "remaining_uncategorized": n}.
    """
    transactions = session.exec(select(Transaction).where(*uncategorized_conditions())).all()
    # A pending suggestion (Claude's or an earlier run's) is left alone: the
    # classifier does not replace it on every apply.
    already_pending = suggestions_service.pending_ids(session)
    # Loaded once: the writes below would otherwise retrain the model per row.
    rules = plain_rules(load_active_rules(session))
    remembered = memory_by_payee(session)
    habits = TransferHabits(session)
    closed_ids = closed_account_ids(session)
    model = get_model(session)
    thresholds = get_thresholds(session)

    now = datetime.now(timezone.utc)
    updated = 0
    to_suggest: list[dict] = []
    for transaction in transactions:
        if transaction.is_transfer:
            # Became a transfer earlier in this run (as the other side of one): rules do not apply.
            continue
        normalized_payee = transaction.normalized_payee or normalize_payee(transaction.payee)
        item = MatchInput(
            account_id=transaction.account_id,
            normalized_payee=normalized_payee,
            raw_payee=transaction.raw_payee,
            memo=transaction.memo,
            amount=transaction.amount,
        )
        result = categorize_with_source(
            session,
            item,
            rules=applicable_rules(rules, transaction.account_id, closed_ids),
            # The classifier never handles transfers (it is not trained on them).
            model=None if transaction.is_transfer else model,
            thresholds=thresholds,
            recall=remembered.get,
            habits=habits,
        )
        if result.transfer_account_id is not None:
            try:
                done = assign_transfer(session, transaction.id, result.transfer_account_id, commit=False)
            except (NotFoundError, ValidationError):
                continue  # own account or closed target: the rule does not apply to this one
            habits.changed(transaction.account_id, normalized_payee)
            if done["linked_transaction_id"] is not None:
                other = session.get(Transaction, done["linked_transaction_id"])
                habits.changed(other.account_id, other.normalized_payee or normalize_payee(other.payee))
            updated += 1
        elif result.category_id is not None:
            transaction.category_id = result.category_id
            transaction.category_source = result.source
            transaction.normalized_payee = normalized_payee
            transaction.updated_at = now
            session.add(transaction)
            if transaction.id in already_pending:
                suggestions_service.discard_pending(session, transaction.id)
            habits.categorized(transaction.account_id, normalized_payee, result.source)
            updated += 1
        elif result.suggested_category_id is not None and transaction.id not in already_pending:
            to_suggest.append(
                suggestions_service.classifier_item(
                    transaction.id, result.suggested_category_id, result.suggested_confidence
                )
            )

    session.commit()
    if to_suggest:
        suggestions_service.propose(session, to_suggest, source="classifier")
    # Counted in one query: reading the loaded rows after the commit reloaded them one by one.
    remaining = session.exec(
        select(func.count()).select_from(Transaction).where(*uncategorized_conditions())
    ).one()
    return {"updated": updated, "remaining_uncategorized": remaining}
