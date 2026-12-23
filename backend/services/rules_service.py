"""Rules service: validation, CRUD, preview, application and diagnostics of categorization rules.

A rule targets either a category or, since transfers can be chosen in the interface, a transfer
account (rules.transfer_account_id); application of the latter goes through assign_transfer.
"""

import json
import re
from datetime import date, datetime, timezone

from sqlmodel import Session, or_, select

from backend.models import Account, Category, HELD_LOAN_PARTS, Rule, Transaction
from backend.schemas import RuleCreate, RuleUpdate
from backend.services.categorizer import (
    MatchInput,
    load_active_rules,
    match_counts,
    plain_rules,
    rule_matches,
)
from backend.services import safe_regex
from backend.services.errors import ConflictError, NotFoundError, ValidationError
from backend.services.payee_normalize import normalize_payee
from backend.services.suggestions_service import category_path, discard_pending, pending_ids
from backend.services.transfer_matcher import assign_transfer

_STATUSES = ("active", "disabled", "proposed")

# Why a regex is refused (safe_regex.problem): English for the log, French for the user.
_REGEX_PROBLEMS = {
    "too_long": ("Regex pattern is too long", "Motif regex trop long (200 caractères maximum)."),
    "complex": ("Regex pattern is too complex", "Motif regex trop complexe (quantificateurs imbriqués)."),
    # French for REST too: the rule editor shows this message as it is.
    "unsupported": (
        "Motif regex trop complexe : son évaluation pourrait bloquer NovaCompte. Retirez les "
        "références arrière (\\1), les groupes atomiques ou une partie des répétitions.",
    ) * 2,
}


def _get_rule(session: Session, rule_id: int) -> Rule:
    """Load a rule or raise NotFoundError."""
    rule = session.get(Rule, rule_id)
    if rule is None:
        raise NotFoundError("Rule not found", "Règle introuvable")
    return rule


def _validate(session: Session, payload: RuleCreate) -> None:
    """Check a rule payload; raises ValidationError / NotFoundError.

    Exactly one of category_id and transfer_account_id must be set. The category or account must
    exist, and a transfer account must be open (a closed account can no longer be targeted).
    Regex conditions are compiled and checked for complexity, amounts must be coherent.
    """
    if (payload.category_id is None) == (payload.transfer_account_id is None):
        raise ValidationError(
            "A rule targets either a category or a transfer account",
            "Une règle vise soit une catégorie, soit un compte de virement",
        )
    if payload.category_id is not None and session.get(Category, payload.category_id) is None:
        raise NotFoundError("Category not found", "Catégorie introuvable")
    if payload.transfer_account_id is not None:
        target = session.get(Account, payload.transfer_account_id)
        if target is None:
            raise NotFoundError("Account not found", "Compte introuvable")
        if target.is_closed:
            raise ValidationError(
                "The transfer account is closed",
                "Le compte de virement est clos : une règle ne peut plus le viser",
            )
        # Limited to the target account itself, the rule could never apply (a transfer
        # needs two different accounts), so it is refused instead of silently doing nothing.
        if payload.scope_account_id == payload.transfer_account_id:
            raise ValidationError(
                "A transfer rule cannot be limited to its own target account",
                "Une règle de virement ne peut pas être limitée au compte qu'elle vise",
            )
    if (
        payload.scope_account_id is not None
        and session.get(Account, payload.scope_account_id) is None
    ):
        raise NotFoundError("Account not found", "Compte introuvable")

    conditions = [(payload.match_type, payload.pattern)] + [
        (condition.match_type, condition.pattern) for condition in payload.extra_conditions
    ]
    for match_type, pattern in conditions:
        if match_type != "regex":
            continue
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValidationError(
                f"Invalid regex: {exc}", f"Expression reguliere invalide : {exc}"
            ) from exc
        problem = safe_regex.problem(pattern)
        if problem is not None:
            raise ValidationError(*_REGEX_PROBLEMS[problem])

    if payload.amount_min is not None and payload.amount_min < 0:
        raise ValidationError(
            "amount_min must be >= 0", "Le montant minimum doit être positif ou nul"
        )
    if payload.amount_max is not None and payload.amount_max < 0:
        raise ValidationError(
            "amount_max must be >= 0", "Le montant maximum doit être positif ou nul"
        )
    if (
        payload.amount_min is not None
        and payload.amount_max is not None
        and payload.amount_min > payload.amount_max
    ):
        raise ValidationError(
            "amount_min must be <= amount_max",
            "Le montant minimum doit être inférieur ou égal au montant maximum",
        )


def _rule_values(payload: RuleCreate) -> dict:
    """Column values of a rule from a RuleCreate / RuleUpdate payload.

    Extra conditions are stored as JSON text. The status comes from the payload, or from the
    older enabled flag when no status is given, and enabled is kept in step with it.
    """
    values = payload.model_dump(exclude={"extra_conditions", "status"})
    values["extra_conditions"] = json.dumps(
        [condition.model_dump() for condition in payload.extra_conditions]
    )
    status = payload.status or ("active" if payload.enabled else "disabled")
    values["status"] = status
    values["enabled"] = status == "active"
    return values


def stored_problem(rule: Rule) -> str | None:
    """French reason why a stored rule is never applied (a regex safe_regex will not run), else None.

    Such a rule matches nothing: without this the user would not know it stopped working.
    """
    conditions = [{"match_type": rule.match_type, "pattern": rule.pattern}]
    conditions += json.loads(rule.extra_conditions or "[]")
    for condition in conditions:
        if condition["match_type"] == "regex" and safe_regex.problem(condition["pattern"]) is not None:
            return "Règle jamais appliquée : son motif regex est trop complexe. Modifiez-le."
    return None


def rule_read(rule: Rule) -> dict:
    """Serialize a rule for RuleRead (extra_conditions decoded to a list).

    "problem" says why the rule is never applied (stored_problem), None for a working rule.
    """
    return {
        "problem": stored_problem(rule),
        "id": rule.id,
        "field": rule.field,
        "match_type": rule.match_type,
        "pattern": rule.pattern,
        "category_id": rule.category_id,
        "transfer_account_id": rule.transfer_account_id,
        "priority": rule.priority,
        "scope_account_id": rule.scope_account_id,
        "enabled": rule.enabled,
        "name": rule.name,
        "note": rule.note,
        "extra_conditions": json.loads(rule.extra_conditions or "[]"),
        "direction": rule.direction,
        "amount_min": rule.amount_min,
        "amount_max": rule.amount_max,
        "status": rule.status,
        "source": rule.source,
        "created_at": rule.created_at,
    }


def list_rules(session: Session) -> list[Rule]:
    """Every rule, whatever its status (proposed, active, disabled)."""
    return list(session.exec(select(Rule)).all())


def create_rule(session: Session, payload: RuleCreate, source: str = "user") -> Rule:
    """Validate and create a rule; source tells who wrote it (user or claude)."""
    _validate(session, payload)
    rule = Rule(**_rule_values(payload), source=source, created_at=datetime.now(timezone.utc))
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


def _condition_key(field: str, match_type: str, pattern: str) -> tuple[str, str, str]:
    # Regex patterns are case-sensitive in meaning (\d vs \D): keep them as written.
    """Comparable form of one condition: case is ignored except in a regex, where it changes the meaning."""
    return (field, match_type, pattern if match_type == "regex" else pattern.casefold())


def _target_key(category_id: int | None, transfer_account_id: int | None) -> tuple[str, int]:
    """Hashable identity of what a rule does: ("c", category id) or ("t", transfer account id)."""
    if category_id is not None:
        return ("c", category_id)
    return ("t", transfer_account_id)


def _rule_signature(
    field: str,
    match_type: str,
    pattern: str,
    extra_conditions: list[dict],
    direction: str,
    amount_min: float | None,
    amount_max: float | None,
    scope_account_id: int | None,
    target: tuple[str, int],
) -> tuple:
    """What a rule does, independently of how it is written: used to spot duplicate rules.

    The conditions form an unordered set (they are all ANDed), so two rules with the same
    conditions in another order, or another case, have the same signature.
    """
    conditions = [{"field": field, "match_type": match_type, "pattern": pattern}]
    conditions += extra_conditions
    return (
        # Main and extra conditions are all ANDed: order and role do not matter.
        frozenset(_condition_key(c["field"], c["match_type"], c["pattern"]) for c in conditions),
        direction,
        amount_min,
        amount_max,
        scope_account_id,
        target,
    )


def propose_rule(session: Session, payload: RuleCreate, note: str) -> Rule:
    """Create an inactive rule proposed by Claude; the user activates it in the app."""
    note = (note or "").strip()
    if not note:
        raise ValidationError("The reason (note) is required", "La raison (note) est obligatoire.")
    if not payload.pattern.strip():
        raise ValidationError("The pattern must not be blank", "Le motif ne peut pas être vide.")
    _validate(session, payload)
    if payload.category_id is not None and session.get(Category, payload.category_id).is_archived:
        raise ConflictError("Category is archived", "Catégorie archivée.")

    wanted = _rule_signature(
        payload.field,
        payload.match_type,
        payload.pattern,
        [condition.model_dump() for condition in payload.extra_conditions],
        payload.direction,
        payload.amount_min,
        payload.amount_max,
        payload.scope_account_id,
        _target_key(payload.category_id, payload.transfer_account_id),
    )
    for existing in list_rules(session):
        signature = _rule_signature(
            existing.field,
            existing.match_type,
            existing.pattern,
            json.loads(existing.extra_conditions or "[]"),
            existing.direction,
            existing.amount_min,
            existing.amount_max,
            existing.scope_account_id,
            _target_key(existing.category_id, existing.transfer_account_id),
        )
        if signature == wanted:
            raise ConflictError(
                f"An identical rule already exists (id {existing.id})",
                f"Une règle identique existe déjà (id {existing.id}).",
            )

    proposed = payload.model_copy(update={"status": "proposed", "note": note})
    return create_rule(session, proposed, source="claude")


_FIELD_LABELS = {"payee": "Libellé", "memo": "Mémo", "raw_payee": "Libellé brut"}
_MATCH_LABELS = {
    "contient": "contient",
    "exact": "est exactement",
    "commence": "commence par",
    "regex": "correspond a",
}


def conditions_text(rule: Rule) -> str:
    """Rule conditions in plain French, e.g. "Libelle contient TESLA et Memo contient ABO"."""
    conditions = [{"field": rule.field, "match_type": rule.match_type, "pattern": rule.pattern}]
    conditions += json.loads(rule.extra_conditions or "[]")
    return " et ".join(
        f"{_FIELD_LABELS.get(c['field'], c['field'])} "
        f"{_MATCH_LABELS.get(c['match_type'], c['match_type'])} {c['pattern']}"
        for c in conditions
    )


def update_rule(session: Session, rule_id: int, payload: RuleUpdate) -> Rule:
    """Validate and replace every editable field of a rule (its source and creation date are kept)."""
    rule = _get_rule(session, rule_id)
    _validate(session, payload)
    for field, value in _rule_values(payload).items():
        setattr(rule, field, value)
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


def delete_rule(session: Session, rule_id: int) -> None:
    """Delete a rule; operations already categorized by it keep their category."""
    rule = _get_rule(session, rule_id)
    session.delete(rule)
    session.commit()


# Fields Claude may change on an existing rule (update_rule tool); status stays the user's.
PATCHABLE_FIELDS = (
    "field", "match_type", "pattern", "category_id", "transfer_account_id", "extra_conditions",
    "direction", "amount_min", "amount_max", "scope_account_id", "priority", "name",
)
# Fields a change can empty again (None, or [] for the extra conditions).
CLEARABLE_FIELDS = ("amount_min", "amount_max", "scope_account_id", "name", "extra_conditions")


def append_note(rule: Rule, text: str, today: date | None = None) -> None:
    """Add a dated line "JJ/MM/AAAA, Claude : text" under the rule's note, keeping what is there.

    The note is the rule's memory of why it changed: the Rules tab shows it, so the user can
    read later why Claude edited or disabled it.
    """
    line = f"{(today or date.today()).strftime('%d/%m/%Y')}, Claude : {text.strip()}"
    rule.note = f"{rule.note}\n{line}" if rule.note else line


def patch_rule(
    session: Session, rule_id: int, changes: dict, clear: list[str], reason: str
) -> tuple[Rule, str]:
    """Change some fields of a rule for Claude, keep the others, and note why. Commits.

    changes holds the given fields (PATCHABLE_FIELDS), clear the fields to empty
    (CLEARABLE_FIELDS). Giving category_id drops the transfer account and the reverse, so a
    rule can switch target in one call. The status, source and creation date are kept: a
    proposed or disabled rule stays so. The whole rule is validated again as in the editor.
    Returns the rule and its conditions text before the change, for Claude's report.
    """
    unknown = (set(changes) - set(PATCHABLE_FIELDS)) | (set(clear) - set(CLEARABLE_FIELDS))
    if unknown:
        raise ValidationError(
            f"Unknown fields: {sorted(unknown)}", f"Champs inconnus : {', '.join(sorted(unknown))}"
        )
    if set(changes) & set(clear):
        raise ValidationError(
            "A field cannot be both changed and cleared",
            "Un champ ne peut pas être à la fois changé et vide",
        )
    if not changes and not clear:
        raise ValidationError("Nothing to change", "Rien a changer")
    rule = _get_rule(session, rule_id)
    before = conditions_text(rule)
    merged = {key: value for key, value in rule_read(rule).items() if key in RuleUpdate.model_fields}
    merged.update(changes)
    for field in clear:
        merged[field] = [] if field == "extra_conditions" else None
    if changes.get("category_id") is not None:
        merged["transfer_account_id"] = None
    if changes.get("transfer_account_id") is not None:
        merged["category_id"] = None
    payload = RuleUpdate(**merged)
    _validate(session, payload)
    for field, value in _rule_values(payload).items():
        setattr(rule, field, value)
    append_note(rule, f"modifiée. {reason}")
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule, before


def disable_rule_with_note(session: Session, rule_id: int, reason: str) -> Rule:
    """Disable a rule and write why in its note (Claude's disable_rule tool). Commits.

    Nothing else changes: the operations it categorized keep their category, and the user can
    turn it back on from the Rules tab.
    """
    rule = set_status(session, rule_id, "disabled")
    append_note(rule, f"désactivée. {reason}")
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


def delete_rule_with_backup(session: Session, rule_id: int) -> dict:
    """Delete a rule after a backup of the database (Claude's delete_rule tool). Commits.

    Returns {deleted, name, conditions_text, backup}; the backup is None when the database
    has no file (tests in memory).
    """
    from backend import database
    from backend.services.backup import create_backup

    rule = _get_rule(session, rule_id)
    summary = {"deleted": rule.id, "name": rule.name, "conditions_text": conditions_text(rule)}
    backup = None
    if database.DB_PATH is not None and database.DB_PATH.exists():
        backup = create_backup(database.DB_PATH, database.BACKUPS_DIR, "avant suppression de regle").name
    delete_rule(session, rule_id)
    return {**summary, "backup": backup}


def set_status(session: Session, rule_id: int, status: str) -> Rule:
    """Set the status of a rule (proposed, active or disabled) and keep enabled in step.

    Activating does not apply the rule to the operations already present: "Appliquer" does.
    """
    if status not in _STATUSES:
        raise ValidationError("Invalid status", "Statut invalide")
    rule = _get_rule(session, rule_id)
    rule.status = status
    rule.enabled = status == "active"
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


# ---------------------------------------------------------------------------
# Preview, apply and audit
# ---------------------------------------------------------------------------


def _normalized(transaction: Transaction) -> str:
    """Normalized payee of an operation, computed on the fly for older rows that have none stored."""
    return transaction.normalized_payee or normalize_payee(transaction.payee)


# What the rules and their reports read of an operation: loading these columns alone is several
# times faster than building one mapped object per operation of the whole history.
_READ_COLUMNS = (
    "id", "date", "account_id", "amount", "payee", "normalized_payee", "raw_payee", "memo", "category_id",
)


def _eligible(session: Session, write: bool = False) -> list[tuple[Transaction, MatchInput]]:
    """Eligible transactions (not split, not transfer, not a held loan installment), most recent first.

    An installment held without bank operation (HELD_LOAN_PARTS) only lowers a debt: a category
    would make it an expense or an income in the reports.

    Loaded once per call; each is paired with the MatchInput the rules see. With write, the
    mapped objects (to change them); else read-only rows of _READ_COLUMNS.
    """
    columns = (Transaction,) if write else tuple(getattr(Transaction, name) for name in _READ_COLUMNS)
    transactions = session.exec(
        select(*columns)
        .where(
            Transaction.is_split.is_(False),
            Transaction.is_transfer.is_(False),
            or_(Transaction.loan_part.is_(None), Transaction.loan_part.not_in(HELD_LOAN_PARTS)),
        )
        .order_by(Transaction.date.desc(), Transaction.id.desc())
    ).all()
    return [
        (
            transaction,
            MatchInput(
                account_id=transaction.account_id,
                normalized_payee=_normalized(transaction),
                raw_payee=transaction.raw_payee,
                memo=transaction.memo,
                amount=transaction.amount,
            ),
        )
        for transaction in transactions
    ]


def _categories_by_id(session: Session) -> dict[int, Category]:
    """Every category by id, loaded once for path lookups."""
    return {category.id: category for category in session.exec(select(Category)).all()}


def _path_or_none(category_id: int | None, categories: dict[int, Category]) -> str | None:
    """"Parent > Child" path of a category id, or None for no or an unknown category."""
    category = categories.get(category_id) if category_id is not None else None
    return category_path(category, categories) if category else None


def _account_names(session: Session) -> dict[int, str]:
    """Account names by id, to label "Virement : <account>" targets."""
    return {account.id: account.name for account in session.exec(select(Account)).all()}


def _target_path(rule: Rule, categories: dict[int, Category], accounts: dict[int, str]) -> str | None:
    """What a rule does in plain words: a category path or "Virement : <account>"."""
    if rule.transfer_account_id is not None:
        return f"Virement : {accounts.get(rule.transfer_account_id, '?')}"
    return _path_or_none(rule.category_id, categories)


def preview_rule(session: Session, draft: RuleCreate, sample_size: int = 20) -> dict:
    """Dry run of an unsaved draft rule over eligible transactions.

    A transfer rule skips the operations of its target account, as applying it does.
    """
    _validate(session, draft)
    # In-memory only: never added to the session. Status is irrelevant here.
    rule = Rule(**_rule_values(draft), source="user")

    categories = _categories_by_id(session)
    accounts = {account.id: account for account in session.exec(select(Account)).all()}

    match_count = 0
    uncategorized_count = 0
    would_change_count = 0
    samples: list[dict] = []
    for transaction, item in _eligible(session):
        if draft.transfer_account_id == item.account_id or not rule_matches(rule, item):
            continue
        match_count += 1
        if transaction.category_id is None:
            uncategorized_count += 1
        elif draft.category_id is None or transaction.category_id != draft.category_id:
            # A transfer rule also replaces an existing category (a transfer has none).
            would_change_count += 1
        if len(samples) < sample_size:
            account = accounts.get(transaction.account_id)
            samples.append(
                {
                    "transaction_id": transaction.id,
                    "date": transaction.date.isoformat(),
                    "account_name": account.name if account else None,
                    "payee": transaction.payee,
                    "memo": transaction.memo,
                    "amount": transaction.amount,
                    "current_category_path": _path_or_none(transaction.category_id, categories),
                }
            )
    return {
        "match_count": match_count,
        "uncategorized_count": uncategorized_count,
        "would_change_count": would_change_count,
        "samples": samples,
    }


def apply_rule(session: Session, rule_id: int, include_categorized: bool = False) -> dict:
    """Set the rule category on matching eligible transactions.

    Without include_categorized, only uncategorized transactions are touched. A rule that
    targets a transfer account makes each match a transfer to that account instead (linked
    when the other side exists, otherwise pending); matches in that account itself, or
    when the account has been closed since, are skipped.
    """
    rule = _get_rule(session, rule_id)
    if rule.status != "active" or not rule.enabled:
        raise ConflictError("Rule is not active", "La règle n'est pas active")

    now = datetime.now(timezone.utc)
    updated = 0
    waiting = pending_ids(session)
    matcher = plain_rules([rule])[0]
    # One commit for the whole run: a failure leaves nothing half done.
    for transaction, item in _eligible(session, write=True):
        if matcher.transfer_account_id is not None:
            if transaction.is_transfer or transaction.account_id == rule.transfer_account_id:
                continue
            if transaction.category_id is not None and not include_categorized:
                continue
            if not rule_matches(matcher, item):
                continue
            try:
                assign_transfer(session, transaction.id, rule.transfer_account_id, commit=False)
            except (NotFoundError, ValidationError):
                continue
            updated += 1
            continue
        if transaction.category_id == matcher.category_id:
            continue
        if transaction.category_id is not None and not include_categorized:
            continue
        if not rule_matches(matcher, item):
            continue
        transaction.category_id = matcher.category_id
        transaction.category_source = "rule"
        transaction.updated_at = now
        session.add(transaction)
        if transaction.id in waiting:
            discard_pending(session, transaction.id)
        updated += 1
    session.commit()
    return {"updated": updated}


def rule_match_counts(session: Session) -> dict[int, int]:
    """Eligible transactions matched by each rule (any status), each rule alone."""
    rules = plain_rules(list_rules(session))
    return match_counts(rules, [item for _, item in _eligible(session)])


def rules_overview(session: Session) -> list[dict]:
    """Every rule in plain terms (conditions text, category path, match count), by id."""
    categories = _categories_by_id(session)
    accounts = _account_names(session)
    counts = rule_match_counts(session)
    return [
        {
            "id": rule.id,
            "name": rule.name,
            "conditions_text": conditions_text(rule),
            "category_path": _target_path(rule, categories, accounts),
            "status": rule.status,
            "source": rule.source,
            "match_count": counts.get(rule.id, 0),
            "note": rule.note,
            "direction": rule.direction,
            "amount_min": rule.amount_min,
            "amount_max": rule.amount_max,
            "scope_account_id": rule.scope_account_id,
            "priority": rule.priority,
            **({"problem": problem} if (problem := stored_problem(rule)) else {}),
        }
        for rule in sorted(list_rules(session), key=lambda r: r.id)
    ]


def rule_conflicts(session: Session, limit: int = 100) -> list[dict]:
    """Transactions matched by active rules of at least two different categories."""
    rules = plain_rules(load_active_rules(session))
    categories = _categories_by_id(session)
    accounts = _account_names(session)
    conflicts: list[dict] = []
    for transaction, item in _eligible(session):
        if len(conflicts) >= limit:
            break
        matching = [
            rule for rule in rules
            if rule.transfer_account_id != item.account_id and rule_matches(rule, item)
        ]
        if len({_target_key(rule.category_id, rule.transfer_account_id) for rule in matching}) < 2:
            continue
        conflicts.append(
            {
                "transaction_id": transaction.id,
                "date": transaction.date.isoformat(),
                "payee": transaction.payee,
                "memo": transaction.memo,
                "amount": transaction.amount,
                "rules": [
                    {
                        "id": rule.id,
                        "category_path": _target_path(rule, categories, accounts),
                    }
                    for rule in matching
                ],
                "winner_rule_id": matching[0].id,
            }
        )
    return conflicts


def draft_from_transaction(session: Session, transaction_id: int) -> dict:
    """Pre-filled rule draft from a transaction (first 3 words without digits)."""
    transaction = session.get(Transaction, transaction_id)
    if transaction is None:
        raise NotFoundError("Transaction not found", "Opération introuvable")
    normalized = _normalized(transaction)
    words = [word for word in normalized.split() if not any(c.isdigit() for c in word)]
    return {
        "field": "payee",
        "match_type": "contient",
        "pattern": " ".join(words[:3]) or normalized,
        "category_id": transaction.category_id,
        "scope_account_id": None,
    }


def unrecognized_payees(session: Session, limit: int = 100) -> list[dict]:
    """Uncategorized eligible transactions grouped by normalized payee."""
    groups: dict[str, dict] = {}
    # Most recent first: the first transaction seen in a group is its latest.
    for transaction, item in _eligible(session):
        if transaction.category_id is not None or not item.normalized_payee:
            continue
        group = groups.get(item.normalized_payee)
        if group is None:
            groups[item.normalized_payee] = {
                "normalized_payee": item.normalized_payee,
                "count": 1,
                "total": transaction.amount,
                "last_date": transaction.date.isoformat(),
                "sample_transaction_id": transaction.id,
            }
        else:
            group["count"] += 1
            group["total"] += transaction.amount
    rows = sorted(groups.values(), key=lambda g: (-g["count"], g["normalized_payee"]))
    for row in rows:
        row["total"] = round(row["total"], 2)
    return rows[:limit]
