"""Duplicate detection for imported transactions.

Two levels:
- exact duplicates: hash fingerprint (QIF) and bank external ids (OFX FITID);
- probable duplicates: same account, same amount, close dates and similar payees. They catch
  the same operation coming back with a payee written differently, for example truncated to
  32 characters by one export format ("CARTE ... STUDIO PHOTO CB*12" against "... CB*1234") or
  reworded ("VIR VIREMENT COMPTE COMMUN" against "VIR Compte commun").
"""

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date, timedelta

from sqlmodel import Session, select

from backend.models import Account, Transaction
from backend.services.account_types import CARD_SETTLEMENT_WINDOW_DAYS, is_card

# Largest gap in days between an incoming line and an existing operation for a probable duplicate.
# Banks may book the same operation one or two days apart from one export to another.
PROBABLE_DUPLICATE_MAX_DAYS = 3
# Share of the significant words of the shorter payee that must be found in the other one.
PROBABLE_DUPLICATE_MIN_SCORE = 0.75
# A refund may come weeks after its purchase; past this gap the two are no longer compared.
REFUND_MAX_DAYS = 120
# Words that every bank label carries: left out of the comparison so that "VIR SEPA DUPONT"
# and "VIR SEPA MARTIN" are not taken for the same operation.
_GENERIC_WORDS = frozenset(
    {
        "vir", "virement", "sepa", "inst", "prlv", "prelevement", "carte", "cb", "avoir",
        "retrait", "dab", "ech", "m", "mme", "mr", "mlle", "ou", "et", "de", "du", "des",
        "la", "le", "les", "fr",
    }
)


def compute_dedup_hash(account_id: int, txn_date: date, amount: float, raw_payee: str) -> str:
    """Return the SHA-256 fingerprint used to spot a transaction already imported.

    The fingerprint is "account_id|ISO date|amount with 2 decimals|raw payee stripped and lowercased".
    The memo is deliberately left out so a bank that rewrites memos does not create duplicates.
    """
    fingerprint = f"{account_id}|{txn_date.isoformat()}|{amount:.2f}|{raw_payee.strip().lower()}"
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()


def find_existing_hashes(session: Session, account_id: int) -> set[str]:
    """Return every non-null dedup hash already stored for this account."""
    statement = select(Transaction.dedup_hash).where(
        Transaction.account_id == account_id, Transaction.dedup_hash.is_not(None)
    )
    return set(session.exec(statement).all())


def find_existing_hash_counts(session: Session, account_id: int) -> Counter:
    """How many operations of the account carry each dedup hash.

    A count, not a set: two identical operations (two coffees the same day) share their hash, and
    a statement holding both must import the second when only one is in the database. Each line of
    the file consumes one, see take_duplicate.
    """
    statement = select(Transaction.dedup_hash).where(
        Transaction.account_id == account_id, Transaction.dedup_hash.is_not(None)
    )
    return Counter(session.exec(statement).all())


def take_duplicate(existing: Counter, dedup_hash: str) -> bool:
    """Tell whether an operation of the database still answers for this line, and consume it."""
    if existing[dedup_hash] <= 0:
        return False
    existing[dedup_hash] -= 1
    return True


def find_existing_external_ids(session: Session, account_id: int) -> set[str]:
    """Return every non-null external id (OFX FITID) already stored for this account."""
    statement = select(Transaction.external_id).where(
        Transaction.account_id == account_id, Transaction.external_id.is_not(None)
    )
    return set(session.exec(statement).all())


def significant_words(payee: str | None) -> set[str]:
    """Words of a payee that tell operations apart: lowercased, without accents.

    Left out: generic bank words (_GENERIC_WORDS), one-letter words and words made only of
    digits (the card date "01/11/26" is shared by every card payment of that day).
    """
    text = unicodedata.normalize("NFKD", payee or "").encode("ascii", "ignore").decode("ascii").lower()
    return {
        word
        for word in re.findall(r"[a-z0-9]+", text)
        if len(word) >= 2 and not word.isdigit() and word not in _GENERIC_WORDS
    }


def _words_match(left: str, right: str) -> bool:
    """Two words match when equal or when one starts with the other (a truncated label)."""
    return left.startswith(right) or right.startswith(left)


def payee_similarity(left: str | None, right: str | None) -> float:
    """Share (0 to 1) of the significant words of the shorter payee found in the other one.

    0 when either payee has no significant word, so two labels made only of generic words
    are never declared similar.
    """
    left_words = significant_words(left)
    right_words = significant_words(right)
    if not left_words or not right_words:
        return 0.0
    shorter, longer = sorted((left_words, right_words), key=len)
    matched = sum(1 for word in shorter if any(_words_match(word, other) for other in longer))
    return matched / len(shorter)


def is_refund(amount: float, day: date, payee: str | None, purchases: Iterable[tuple[date, float, str | None]]) -> bool:
    """True when an income of a card gives back one of its purchases, so it is not the settlement.

    Same amount as an earlier purchase (REFUND_MAX_DAYS at most) and a similar payee. The words of the
    label alone are not enough: some banks call the settlement itself "remboursement".
    """
    return amount > 0 and any(
        abs(spent + amount) < 0.005
        and timedelta(0) <= day - when <= timedelta(days=REFUND_MAX_DAYS)
        and payee_similarity(payee, shop) >= PROBABLE_DUPLICATE_MIN_SCORE
        for when, spent, shop in purchases
    )


def purchases_around(session: Session, account_id: int, low: date, high: date) -> list[tuple[date, float, str | None]]:
    """(date, amount, payee) of the expenses of a card that a refund dated from low to high may give back."""
    return [
        (when, amount, raw_payee or payee)
        for when, amount, raw_payee, payee in session.exec(
            select(Transaction.date, Transaction.amount, Transaction.raw_payee, Transaction.payee).where(
                Transaction.account_id == account_id,
                Transaction.amount < 0,
                Transaction.date >= low - timedelta(days=REFUND_MAX_DAYS),
                Transaction.date <= high,
            )
        ).all()
    ]


def _date_window(lines: list[dict], max_days: int = PROBABLE_DUPLICATE_MAX_DAYS) -> tuple[date, date]:
    """First and last date an existing operation may have to match one of these preview lines."""
    dates = [date.fromisoformat(line["date"]) for line in lines]
    window = timedelta(days=max_days)
    return min(dates) - window, max(dates) + window


def find_mirrors_to_adopt(session: Session, account_id: int, lines: list[dict]) -> None:
    """Mark the preview lines that are the bank's copy of a transfer mirror created by the app (I-034).

    A mirror is the opposite operation that "Creer l'operation en face" (assign_transfer with
    create_mirror) writes in the target account: a linked transfer with no import batch, no
    dedup_hash and no external_id, labelled "Virement : <account>". When that account later
    receives its statement, the bank line has the same amount but another payee, so neither the
    fingerprint nor find_probable_duplicates (which needs similar payees) recognizes it, and the
    transfer would be counted twice. A line not flagged is_duplicate matches a mirror of the
    account with the same amount at most PROBABLE_DUPLICATE_MAX_DAYS days apart, whatever its
    payee; matching is one to one, closest date first. On a card account the gap goes up to
    CARD_SETTLEMENT_WINDOW_DAYS: the statement may date the settlement days before the debit; and
    the refund of a purchase, of the account or of the same file, is never the settlement (C-329).
    Generated loan operations (loan_part) are left out: their credit account never receives a
    statement.

    Sets on every line mirror_of (None or {id, date, payee, amount} of the mirror). Run before
    find_probable_duplicates, which then ignores these lines and mirrors. Modifies lines in place.
    """
    for line in lines:
        line["mirror_of"] = None
    open_lines = [line for line in lines if not line["is_duplicate"]]
    if not open_lines:
        return
    account = session.get(Account, account_id)
    card = account is not None and is_card(account.type)
    max_days = CARD_SETTLEMENT_WINDOW_DAYS if card else PROBABLE_DUPLICATE_MAX_DAYS
    low, high = _date_window(open_lines, max_days)
    mirrors = session.exec(
        select(Transaction).where(
            Transaction.account_id == account_id,
            Transaction.is_transfer.is_(True),
            Transaction.linked_transaction_id.is_not(None),
            Transaction.import_batch_id.is_(None),
            Transaction.dedup_hash.is_(None),
            Transaction.external_id.is_(None),
            Transaction.loan_part.is_(None),
            Transaction.date >= low,
            Transaction.date <= high,
        )
    ).all()
    purchases = []
    if card and mirrors:
        purchases = purchases_around(session, account_id, low, high) + [
            (date.fromisoformat(line["date"]), line["amount"], line["payee"]) for line in lines if line["amount"] < 0
        ]
    pairs = []
    for line_position, line in enumerate(open_lines):
        line_date = date.fromisoformat(line["date"])
        if is_refund(line["amount"], line_date, line["payee"], purchases):
            continue
        for mirror in mirrors:
            gap = abs((mirror.date - line_date).days)
            if round(mirror.amount - line["amount"], 2) == 0 and gap <= max_days:
                pairs.append((gap, line_position, mirror.id, mirror))
    taken_lines: set[int] = set()
    taken_mirrors: set[int] = set()
    for _gap, line_position, mirror_id, mirror in sorted(pairs, key=lambda pair: pair[:3]):
        if line_position in taken_lines or mirror_id in taken_mirrors:
            continue
        taken_lines.add(line_position)
        taken_mirrors.add(mirror_id)
        open_lines[line_position]["mirror_of"] = {
            "id": mirror.id,
            "date": mirror.date.isoformat(),
            "payee": mirror.payee,
            "amount": mirror.amount,
        }


def find_probable_duplicates(session: Session, account_id: int, lines: list[dict]) -> None:
    """Mark the preview lines that probably repeat an operation already in the account.

    Considers only the lines not already flagged is_duplicate, nor matched to a mirror by
    find_mirrors_to_adopt (when it ran); the mirrors those lines adopt are not candidates
    either. A line is a probable duplicate
    of an existing operation of the account with the same amount, at most
    PROBABLE_DUPLICATE_MAX_DAYS days apart and a payee_similarity of at least
    PROBABLE_DUPLICATE_MIN_SCORE. Matching is one to one: an existing operation absorbs at
    most one line, so two real identical payments in the file against one in the database
    leave the second one new. Operations already matched exactly by a line of the file
    (same dedup_hash or external_id) are not candidates.

    Sets on every line is_probable_duplicate (bool) and duplicate_of (None or {id, date,
    payee, amount} of the existing operation). Modifies lines in place, returns nothing.
    """
    for line in lines:
        line["is_probable_duplicate"] = False
        line["duplicate_of"] = None
    open_lines = [line for line in lines if not line["is_duplicate"] and not line.get("mirror_of")]
    if not open_lines:
        return

    dates = [date.fromisoformat(line["date"]) for line in open_lines]
    low, high = _date_window(open_lines)
    candidates = session.exec(
        select(Transaction).where(
            Transaction.account_id == account_id,
            Transaction.date >= low,
            Transaction.date <= high,
        )
    ).all()
    exact_keys = {line["dedup_hash"] for line in lines if line["is_duplicate"] and line["dedup_hash"]}
    exact_keys |= {line["external_id"] for line in lines if line["is_duplicate"] and line["external_id"]}
    adopted = {line["mirror_of"]["id"] for line in lines if line.get("mirror_of")}
    available = [
        candidate
        for candidate in candidates
        if candidate.dedup_hash not in exact_keys
        and candidate.external_id not in exact_keys
        and candidate.id not in adopted
    ]

    # Every acceptable (line, operation) pair, best first: closest date, then most similar payee.
    pairs = []
    # Indexed by amount in cents: a full history imported again made millions of comparisons.
    by_cents: dict[int, list[Transaction]] = defaultdict(list)
    for candidate in available:
        by_cents[round(candidate.amount * 100)].append(candidate)
    for line_position, (line, line_date) in enumerate(zip(open_lines, dates)):
        cents = round(line["amount"] * 100)
        # The neighbouring cents too: the exact test below stays the reference.
        for candidate in (c for key in (cents - 1, cents, cents + 1) for c in by_cents.get(key, ())):
            if round(candidate.amount - line["amount"], 2) != 0:
                continue
            gap = abs((candidate.date - line_date).days)
            if gap > PROBABLE_DUPLICATE_MAX_DAYS:
                continue
            score = payee_similarity(line["payee"], candidate.raw_payee or candidate.payee)
            if score >= PROBABLE_DUPLICATE_MIN_SCORE:
                pairs.append((gap, -score, line_position, candidate.id, candidate))

    taken_lines: set[int] = set()
    taken_candidates: set[int] = set()
    for _gap, _score, line_position, candidate_id, candidate in sorted(pairs, key=lambda pair: pair[:4]):
        if line_position in taken_lines or candidate_id in taken_candidates:
            continue
        taken_lines.add(line_position)
        taken_candidates.add(candidate_id)
        line = open_lines[line_position]
        line["is_probable_duplicate"] = True
        line["duplicate_of"] = {
            "id": candidate.id,
            "date": candidate.date.isoformat(),
            "payee": candidate.payee,
            "amount": candidate.amount,
        }
