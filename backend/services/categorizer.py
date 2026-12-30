"""Automatic categorization of an operation: rules first, then the payee memory, then the classifier.

The classifier stays silent for a payee that is usually a transfer on the account (see
usually_a_transfer): it never learns from transfers, so it would file one as an expense.

Shared by the import (preview and commit), the "Appliquer" button of the rules and the
MCP tools. A rule may target a category or a transfer account; the payee memory remembers
the categories the user chose by hand; the classifier (services.classifier) proposes or
applies a category depending on two thresholds kept in the settings.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Callable, Literal, Optional

from sqlalchemy import or_
from sqlmodel import Session, select

from backend.models import Account, PayeeMemory, Rule, Setting, Transaction
from backend.services import classifier, safe_regex
from backend.services.payee_normalize import names_prefix, normalize_payee
from backend.services.safe_regex import regex_complexity_error  # noqa: F401  (part of this module's interface)

AUTO_THRESHOLD_KEY = "classifier_auto_threshold"
SUGGEST_THRESHOLD_KEY = "classifier_suggest_threshold"
DEFAULT_AUTO_THRESHOLD = 0.95
DEFAULT_SUGGEST_THRESHOLD = 0.60

# Sentinel for categorize_with_source(model=...): "fetch the model yourself".
# None is a meaningful value there (no classifier, e.g. not enough training).
_FETCH_MODEL = object()


@dataclass(frozen=True)
class MatchInput:
    """What the rules see of one operation: its account, payees, memo and amount."""
    account_id: int
    normalized_payee: str
    raw_payee: Optional[str]
    memo: Optional[str]
    amount: Optional[float]


# Name of the private attribute used to cache the decoded extra_conditions on
# a loaded Rule: a (source_text, conditions_or_None) tuple. Keeping the source
# text lets the cache notice when extra_conditions is reassigned on the same
# object (e.g. update_rule on a session-identity-mapped row). None means the
# JSON was malformed, which makes the rule non-matching.
_CACHE_ATTR = "_parsed_extra_conditions"


def _field_value(field: str, item: MatchInput) -> str:
    """Text of a rule field (payee, raw_payee or memo) for an operation; an unknown field gives ""."""
    if field == "payee":
        return item.normalized_payee or ""
    if field == "raw_payee":
        return item.raw_payee or ""
    if field == "memo":
        return item.memo or ""
    # Empty/None/unrecognized field values never match anything.
    return ""


def _condition_values(field: str, match_type: str, pattern: str, item: MatchInput) -> tuple[str, ...]:
    """Texts of an operation one condition is compared with: one is enough to match.

    The field itself, and for a payee condition whose text starts with a payment prefix ("CARTE
    DIFFEREE") the payee with its prefix too. The normalized payee has lost it, so a label that
    begins with these very words was never recognized, without any message (C-327). A regex is
    left alone: it was written against the normalized payee.
    """
    value = _field_value(field, item)
    if field == "payee" and match_type != "regex" and item.raw_payee and names_prefix(pattern or ""):
        return (value, normalize_payee(item.raw_payee, keep_prefix=True))
    return (value,)


def _condition_matches(field: str, match_type: str, pattern: str, item: MatchInput) -> bool:
    """Whether one condition (field, match type, pattern) matches an operation.

    Case is ignored. A blank pattern or an empty field never matches. A regex that is invalid
    or that safe_regex cannot evaluate in bounded time counts as no match, so a stored rule
    can neither freeze nor crash a categorization run. An unknown match type falls back to
    "contient".
    """
    if not pattern or not pattern.strip():
        return False
    values = _condition_values(field, match_type, pattern, item)
    return any(value and _text_matches(match_type, pattern, value) for value in values)


def _text_matches(match_type: str, pattern: str, value: str) -> bool:
    """Whether a text satisfies a match type and its pattern (see _condition_matches)."""
    if match_type == "exact":
        return value.strip().upper() == pattern.strip().upper()
    if match_type == "regex":
        try:
            # Bounded time: a stored rule can never freeze the server; one the guard or the
            # engine cannot evaluate matches nothing, and the Rules tab says so.
            return safe_regex.search(pattern, value)
        except re.error:
            # An invalid user-supplied pattern must not crash categorization
            # for every import/apply call; treat it as a non-match instead.
            return False
    if match_type == "commence":
        return value.upper().startswith(pattern.upper())
    # "contient" and any unrecognized match_type fall back to substring
    # match, mirroring qif_parser's tolerant-fallback style elsewhere in
    # the codebase.
    return pattern.upper() in value.upper()


def _extra_conditions(rule: Rule) -> Optional[list[dict]]:
    """Decoded extra_conditions, parsed once per distinct stored text.

    Returns None when the stored JSON is malformed (non-matching rule).
    """
    text = rule.extra_conditions or "[]"
    cached = getattr(rule, _CACHE_ATTR, None)
    if cached is not None and cached[0] == text:
        return cached[1]

    parsed: Optional[list[dict]]
    try:
        decoded = json.loads(text)
    except (TypeError, ValueError):
        parsed = None
    else:
        if isinstance(decoded, list) and all(
            isinstance(entry, dict)
            and isinstance(entry.get("field"), str)
            and isinstance(entry.get("match_type"), str)
            and isinstance(entry.get("pattern"), str)
            for entry in decoded
        ):
            parsed = decoded
        else:
            parsed = None
    object.__setattr__(rule, _CACHE_ATTR, (text, parsed))
    return parsed


def _condition_count(rule: Rule) -> int:
    """Number of text conditions of a rule: the main one plus its extra conditions."""
    extra = _extra_conditions(rule)
    return 1 + (len(extra) if extra else 0)


def _amount_matches(rule: Rule, amount: Optional[float]) -> bool:
    """Whether an amount satisfies the direction (expense / income) and the bounds of a rule.

    A rule without direction nor bounds accepts anything, even no amount; otherwise an
    operation without amount does not match.
    """
    direction = rule.direction or "any"
    has_bounds = rule.amount_min is not None or rule.amount_max is not None
    if direction == "any" and not has_bounds:
        return True
    if amount is None:
        return False
    if direction == "expense":
        if not amount < 0:
            return False
    elif direction == "income":
        if not amount > 0:
            return False
    elif direction != "any":
        # Unrecognized direction: never matches (mirrors unknown field).
        return False
    magnitude = abs(amount)
    if rule.amount_min is not None and magnitude < rule.amount_min:
        return False
    if rule.amount_max is not None and magnitude > rule.amount_max:
        return False
    return True


def plain_rules(rules: list[Rule]) -> list[SimpleNamespace]:
    """Copies of the rules as plain objects, for the loops that test every rule on every operation.

    Reading a column of a mapped object costs far more than a plain attribute, and such a
    loop reads them millions of times. The copies are read-only: nothing writes them back.
    """
    return [SimpleNamespace(**rule.model_dump()) for rule in rules]


def rule_matches(rule: Rule, item: MatchInput) -> bool:
    """Whether a rule matches an operation: account scope, main condition, every extra condition and the amount.

    Malformed extra conditions make the rule non-matching instead of failing.
    """
    if rule.scope_account_id is not None and rule.scope_account_id != item.account_id:
        return False
    if not _condition_matches(rule.field, rule.match_type, rule.pattern, item):
        return False
    extra = _extra_conditions(rule)
    if extra is None:
        return False
    for condition in extra:
        if not _condition_matches(
            condition["field"], condition["match_type"], condition["pattern"], item
        ):
            return False
    return _amount_matches(rule, item.amount)


def match_counts(rules: list[Rule], items: list[MatchInput]) -> dict[int, int]:
    """Number of items each rule matches, each rule alone ({rule id: count}).

    A transfer rule never counts the operations of its own target account (I-037).

    The main condition is tested once per distinct text of its field (a payee comes back
    hundreds of times over the years), the rest only on the operations that pass it.
    """
    by_field: dict[tuple[str, bool], dict[tuple[str, ...], list[MatchInput]]] = {}
    counts: dict[int, int] = {}
    for rule in rules:
        # A payee condition that names a prefix reads a second text (_condition_values).
        kind = (rule.field, rule.match_type != "regex" and names_prefix(rule.pattern or ""))
        groups = by_field.get(kind)
        if groups is None:
            groups = by_field[kind] = {}
            for item in items:
                values = _condition_values(rule.field, rule.match_type, rule.pattern, item)
                groups.setdefault(values, []).append(item)
        counts[rule.id] = sum(
            sum(1 for item in same if rule.transfer_account_id != item.account_id and rule_matches(rule, item))
            for same in groups.values()
            if _condition_matches(rule.field, rule.match_type, rule.pattern, same[0])
        )
    return counts


def load_active_rules(session: Session) -> list[Rule]:
    """Active rules, already sorted in evaluation order.

    Account-scoped rules first (scope_account_id is not None -> False sorts
    first), then higher priority, then more conditions, then ascending id for
    determinism. A rule is active only when status == "active" and enabled.
    """
    rules = session.exec(
        select(Rule).where(Rule.enabled.is_(True), Rule.status == "active")
    ).all()
    return sorted(
        rules,
        key=lambda rule: (
            rule.scope_account_id is None,
            -rule.priority,
            -_condition_count(rule),
            rule.id,
        ),
    )


def closed_account_ids(session: Session) -> set[int]:
    """Ids of the closed accounts (they can no longer be the target of a transfer rule)."""
    return set(session.exec(select(Account.id).where(Account.is_closed.is_(True))).all())


def applicable_rules(rules: list[Rule], account_id: int, closed_ids: set[int]) -> list[Rule]:
    """Rules that can act on an operation of account_id.

    A transfer rule whose target is the operation's own account, or a closed account, can never
    apply. It is dropped here rather than skipped later, so it neither wins over the lower
    priority rules, the payee memory and the classifier, nor makes a preview claim a transfer
    that the commit would not create. Returns the same list when there is nothing to drop.
    """
    if all(rule.transfer_account_id is None for rule in rules):
        return rules
    return [
        rule
        for rule in rules
        if rule.transfer_account_id is None
        or (rule.transfer_account_id != account_id and rule.transfer_account_id not in closed_ids)
    ]


def first_matching_rule(rules: list[Rule], item: MatchInput) -> Optional[Rule]:
    """First rule of the list (already in priority order) that matches the operation, or None."""
    for rule in rules:
        if rule_matches(rule, item):
            return rule
    return None


def apply_rules(
    session: Session,
    account_id: int,
    normalized_payee: str,
    memo: Optional[str],
    *,
    amount: Optional[float] = None,
    raw_payee: Optional[str] = None,
) -> Optional[int]:
    """Category id given by the active rules to one operation, or None.

    Kept for callers that only want a category: a winning transfer rule gives None here.
    """
    item = MatchInput(
        account_id=account_id,
        normalized_payee=normalized_payee,
        raw_payee=raw_payee,
        memo=memo,
        amount=amount,
    )
    rule = first_matching_rule(load_active_rules(session), item)
    return rule.category_id if rule is not None else None


def suggest_from_memory(session: Session, normalized_payee: str) -> Optional[int]:
    """Category the payee memory remembers for a normalized payee, or None.

    When several categories were used, the most used wins, then the most recent.
    """
    if not normalized_payee:
        return None

    memory = session.exec(
        select(PayeeMemory)
        .where(PayeeMemory.normalized_payee == normalized_payee)
        .order_by(PayeeMemory.hit_count.desc(), PayeeMemory.last_used.desc(), PayeeMemory.id.asc())
    ).first()
    return memory.category_id if memory else None


def memory_by_payee(session: Session) -> dict[str, int]:
    """suggest_from_memory for every remembered payee, read in one query (same winner)."""
    rows = session.exec(
        select(PayeeMemory.normalized_payee, PayeeMemory.category_id).order_by(
            PayeeMemory.hit_count.desc(), PayeeMemory.last_used.desc(), PayeeMemory.id.asc()
        )
    ).all()
    remembered: dict[str, int] = {}
    for payee, category_id in rows:
        if payee:
            remembered.setdefault(payee, category_id)
    return remembered


def _habit_conditions() -> tuple:
    """SQL conditions of the operations that tell what a payee usually is (see usually_a_transfer)."""
    return (
        or_(
            Transaction.is_transfer.is_(True),
            (
                Transaction.category_id.is_not(None)
                & or_(
                    Transaction.category_source.is_(None),
                    Transaction.category_source != "classifier",
                )
            ),
        ),
    )


class TransferHabits:
    """usually_a_transfer for a whole run that categorizes operations, without one query per line.

    The history is read once, at the first question. The run then tells what it changes, so
    that a later line gets the answer it would get from the database: categorized() for a new
    category, changed() for an operation that became a transfer (that payee is read again).
    """

    def __init__(self, session: Session) -> None:
        self._session = session
        # (account id, normalized payee) -> [transfers, categorized operations]; None until read.
        self._counts: Optional[dict[tuple[int, str], list[int]]] = None
        self._changed: set[tuple[int, str]] = set()

    def __call__(self, account_id: int, normalized_payee: str) -> bool:
        """Whether this payee is more often a transfer than a categorized operation on the account."""
        if not normalized_payee:
            return False
        key = (account_id, normalized_payee)
        if self._counts is None:
            self._counts = self._read()
        if key in self._changed:
            return usually_a_transfer(self._session, account_id, normalized_payee)
        transfers, categorized = self._counts.get(key, (0, 0))
        return transfers > categorized

    def _read(self) -> dict[tuple[int, str], list[int]]:
        """The counts of every account and payee."""
        rows = self._session.exec(
            select(
                Transaction.account_id, Transaction.normalized_payee, Transaction.payee, Transaction.is_transfer
            ).where(*_habit_conditions())
        ).all()
        counts: dict[tuple[int, str], list[int]] = {}
        for account_id, stored, payee, is_transfer in rows:
            key = (account_id, stored or normalize_payee(payee or ""))
            counts.setdefault(key, [0, 0])[0 if is_transfer else 1] += 1
        return counts

    def categorized(self, account_id: int, normalized_payee: str, source: str) -> None:
        """An uncategorized operation of the run just received a category from source."""
        if self._counts is not None and source != "classifier":
            self._counts.setdefault((account_id, normalized_payee), [0, 0])[1] += 1

    def changed(self, account_id: int, normalized_payee: str) -> None:
        """An operation of this payee changed in a way not counted here: ask the database next time."""
        self._changed.add((account_id, normalized_payee))


def usually_a_transfer(session: Session, account_id: int, normalized_payee: str) -> bool:
    """Whether this payee is, on this account, more often a transfer than a categorized operation.

    The classifier never learns from transfers, so a recurring transfer (the monthly payment
    to another account of the user) is unknown to it and may look like an expense with a
    similar label. This guard makes the classifier abstain for such a payee: the line stays
    uncategorized until its other side is imported and the pair is suggested as a transfer.

    Only the same account counts, because the same label can be a real expense elsewhere.
    Categories set by the classifier itself are not counted, so one past mistake cannot
    outvote the transfers. Rows without normalized_payee (older imports) are normalized here.
    """
    if not normalized_payee:
        return False
    rows = session.exec(
        select(Transaction.normalized_payee, Transaction.payee, Transaction.is_transfer).where(
            Transaction.account_id == account_id,
            or_(
                Transaction.normalized_payee == normalized_payee,
                Transaction.normalized_payee.is_(None),
            ),
            *_habit_conditions(),
        )
    ).all()
    transfers = 0
    categorized = 0
    for stored, payee, is_transfer in rows:
        if (stored or normalize_payee(payee or "")) != normalized_payee:
            continue
        if is_transfer:
            transfers += 1
        else:
            categorized += 1
    return transfers > categorized


@dataclass(frozen=True)
class Categorization:
    """Result of categorize_with_source for one operation.

    category_id is applied (source rule, memory or classifier above the auto threshold);
    suggested_category_id is only proposed (classifier between the two thresholds);
    transfer_account_id replaces category_id when the winning rule targets a transfer.
    """
    category_id: Optional[int]
    source: Optional[Literal["rule", "memory", "classifier"]]
    confidence: Optional[float]
    rule_id: Optional[int]
    suggested_category_id: Optional[int]
    suggested_confidence: Optional[float]
    # Set instead of category_id when the winning rule targets a transfer to this account.
    transfer_account_id: Optional[int] = None


_NOTHING = Categorization(None, None, None, None, None, None)


def _threshold(session: Session, key: str, default: float) -> float:
    """A classifier threshold read from the settings, or the default when missing, unreadable or outside 0..1."""
    setting = session.get(Setting, key)
    if setting is None:
        return default
    try:
        value = float(setting.value)
    except (TypeError, ValueError):
        return default
    # NaN fails this comparison too, so it also falls back to the default.
    if not 0.0 <= value <= 1.0:
        return default
    return value


def get_thresholds(session: Session) -> tuple[float, float]:
    """(auto, suggest) classifier thresholds; missing or invalid settings use the defaults."""
    return (
        _threshold(session, AUTO_THRESHOLD_KEY, DEFAULT_AUTO_THRESHOLD),
        _threshold(session, SUGGEST_THRESHOLD_KEY, DEFAULT_SUGGEST_THRESHOLD),
    )


def categorize_with_source(
    session: Session,
    item: MatchInput,
    *,
    rules: Optional[list[Rule]] = None,
    model: object = _FETCH_MODEL,
    thresholds: Optional[tuple[float, float]] = None,
    recall: Optional[Callable[[str], Optional[int]]] = None,
    habits: Optional[Callable[[int, str], bool]] = None,
) -> Categorization:
    """Chain: rule > exact payee memory > classifier (applied >= auto, proposed >= suggest).

    The classifier neither applies nor proposes anything for a payee that is usually a
    transfer on this account (usually_a_transfer).

    Bulk callers pass `rules`, `model` (NaiveBayes or None to skip the
    classifier) and `thresholds` obtained once, to avoid per-row queries and
    retrains; `recall` (payee memory, see memory_by_payee) and `habits` (see
    TransferHabits) replace the two queries made for each line.
    """
    if rules is None:
        rules = load_active_rules(session)
    rule = first_matching_rule(rules, item)
    if rule is not None:
        return Categorization(
            rule.category_id, "rule", None, rule.id, None, None, transfer_account_id=rule.transfer_account_id
        )

    category_id = (
        recall(item.normalized_payee) if recall is not None else suggest_from_memory(session, item.normalized_payee)
    )
    if category_id is not None:
        return Categorization(category_id, "memory", None, None, None, None)

    if model is _FETCH_MODEL:
        model = classifier.get_model(session)
    if model is None:
        return _NOTHING
    prediction = classifier.classify_with(model, item.normalized_payee, item.memo)
    if prediction is None:
        return _NOTHING
    if (
        habits(item.account_id, item.normalized_payee)
        if habits is not None
        else usually_a_transfer(session, item.account_id, item.normalized_payee)
    ):
        return _NOTHING
    predicted_id, confidence = prediction
    auto, suggest = thresholds if thresholds is not None else get_thresholds(session)
    # An auto threshold of 1.0 disables auto-apply: confidence can round to 1.0.
    if auto < 1.0 and confidence >= auto:
        return Categorization(predicted_id, "classifier", confidence, None, None, None)
    if confidence >= suggest:
        return Categorization(None, None, None, None, predicted_id, confidence)
    return _NOTHING


def categorize_transaction(
    session: Session,
    account_id: int,
    normalized_payee: str,
    memo: Optional[str],
    *,
    amount: Optional[float] = None,
    raw_payee: Optional[str] = None,
) -> Optional[int]:
    """Rules and payee memory only: the classifier never runs here."""
    item = MatchInput(
        account_id=account_id,
        normalized_payee=normalized_payee,
        raw_payee=raw_payee,
        memo=memo,
        amount=amount,
    )
    return categorize_with_source(session, item, model=None).category_id


def feed_payee_memory(session: Session, normalized_payee: str, category_id: int) -> None:
    """Remember that the user gave this category to this payee: +1 use, or a new memory entry.

    Called for manual choices only (auto-categorization does not feed the memory). The caller
    commits.
    """
    existing = session.exec(
        select(PayeeMemory).where(
            PayeeMemory.normalized_payee == normalized_payee, PayeeMemory.category_id == category_id
        )
    ).first()
    if existing:
        existing.hit_count += 1
        existing.last_used = datetime.now(timezone.utc)
        session.add(existing)
    else:
        session.add(
            PayeeMemory(
                normalized_payee=normalized_payee,
                category_id=category_id,
                hit_count=1,
                last_used=datetime.now(timezone.utc),
            )
        )
