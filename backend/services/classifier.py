"""Naive Bayes classifier that learns categories from the operations already categorized.

Trained on the payee words, pairs of payee words and memo words of the eligible
operations (categorized, not split, not a transfer, not categorized by the classifier
itself, category not archived). The trained model is cached per database and retrained
only when the fingerprint of the eligible operations changes.
"""

import math
import re
from collections import Counter, defaultdict

from sqlalchemy import func, or_
from sqlmodel import Session, select

from backend.models import Category, Transaction
from backend.services.payee_normalize import normalize_payee

MIN_TRAINING = 20
DEFAULT_THRESHOLDS = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99)
NOT_ENOUGH_MESSAGE = "Pas assez d'opérations catégorisées (20 minimum)."
SPLIT_NON_WORD = re.compile(r"[\W_]+")

# (database key) -> (fingerprint, trained model); never shared between databases.
_CACHE: dict[object, tuple[tuple, "NaiveBayes"]] = {}


def _words(text: str | None) -> list[str]:
    """Upper-case words of a text, keeping words of two letters or more without digits (dates and amounts are noise)."""
    words = SPLIT_NON_WORD.split((text or "").upper())
    return [w for w in words if len(w) >= 2 and not any(c.isdigit() for c in w)]


def tokenize(normalized_payee: str | None, memo: str | None) -> list[str]:
    """Tokens of an operation: payee words, pairs of consecutive payee words and memo words prefixed with "m:"."""
    payee_words = _words(normalized_payee)
    bigrams = [f"{a}_{b}" for a, b in zip(payee_words, payee_words[1:])]
    return payee_words + bigrams + [f"m:{w}" for w in _words(memo)]


class NaiveBayes:
    """Multinomial naive Bayes over tokens, with Laplace smoothing; labels are category ids."""
    def __init__(self) -> None:
        """Start untrained: no prior, no token count."""
        self.priors: dict[int, float] = {}
        self.counts: dict[int, Counter] = {}
        self.totals: dict[int, int] = {}
        self.vocabulary: set[str] = set()

    def fit(self, samples: list[tuple[list[str], int]]) -> None:
        """Learn the log priors and the token counts per category from (tokens, category id) samples."""
        counts: dict[int, Counter] = defaultdict(Counter)
        class_sizes: Counter = Counter()
        for tokens, label in samples:
            counts[label].update(tokens)
            class_sizes[label] += 1
        self.counts = dict(counts)
        self.totals = {label: sum(c.values()) for label, c in self.counts.items()}
        self.vocabulary = {token for c in self.counts.values() for token in c}
        total = sum(class_sizes.values())
        self.priors = {label: math.log(n / total) for label, n in class_sizes.items()}

    def predict(self, tokens: list[str]) -> list[tuple[int, float]]:
        """Categories ranked by probability for these tokens: [(category id, probability)], best first.

        Tokens never seen in training are ignored; with none left the answer is []. The scores
        are turned into probabilities that add up to 1.
        """
        seen = [t for t in tokens if t in self.vocabulary]
        if not seen:
            return []
        size = len(self.vocabulary)
        scores = {}
        for label, prior in self.priors.items():
            denominator = self.totals[label] + size
            counter = self.counts[label]
            scores[label] = prior + sum(math.log((counter[t] + 1) / denominator) for t in seen)
        best = max(scores.values())
        weights = {label: math.exp(score - best) for label, score in scores.items()}
        norm = sum(weights.values())
        return sorted(((label, w / norm) for label, w in weights.items()), key=lambda x: -x[1])


def _eligible_filter():
    """SQL conditions of the operations the classifier may learn from."""
    return (
        Transaction.category_id.is_not(None),
        Transaction.is_split.is_(False),
        Transaction.is_transfer.is_(False),
        # Never train on its own output (NULL = legacy rows of unknown origin).
        or_(Transaction.category_source.is_(None), Transaction.category_source != "classifier"),
        Transaction.category_id.in_(select(Category.id).where(Category.is_archived.is_(False))),
    )


def _fingerprint(session: Session) -> tuple:
    """Cheap summary (count and two sums) of the eligible operations: it changes when the training data changes."""
    row = session.exec(
        select(
            func.count(Transaction.id),
            func.total(Transaction.category_id),
            func.total(Transaction.id * Transaction.category_id),
        ).where(*_eligible_filter())
    ).one()
    return tuple(row)


def _eligible_samples(session: Session) -> list[tuple]:
    """Training samples (tokens, category id) of the eligible operations, oldest first."""
    rows = session.exec(
        select(Transaction).where(*_eligible_filter()).order_by(Transaction.date, Transaction.id)
    ).all()
    return [
        (tokenize(t.normalized_payee or normalize_payee(t.payee), t.memo), t.category_id)
        for t in rows
    ]


def _cache_key(session: Session) -> object:
    """Key of the model cache for a session's database (its URL), so two databases never share a model."""
    bind = session.get_bind()
    url = getattr(bind, "url", None)
    return str(url) if url is not None else id(bind)


def reset_cache() -> None:
    """Forget every trained model (tests, and after the database file changed)."""
    _CACHE.clear()


def get_model(session: Session) -> NaiveBayes | None:
    """Trained model for this database, or None below MIN_TRAINING samples.

    Bulk callers fetch it once and reuse it with classify_with, so the
    fingerprint query and any retrain happen once per call, not per row.
    """
    fingerprint = _fingerprint(session)
    if fingerprint[0] < MIN_TRAINING:
        return None
    key = _cache_key(session)
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == fingerprint:
        return cached[1]
    model = NaiveBayes()
    model.fit(_eligible_samples(session))
    _CACHE[key] = (fingerprint, model)
    return model


def classify_with(
    model: NaiveBayes, normalized_payee: str | None, memo: str | None
) -> tuple[int, float] | None:
    """Best (category id, probability) of an already trained model for an operation, or None."""
    ranking = model.predict(tokenize(normalized_payee, memo))
    return ranking[0] if ranking else None


def classify(
    session: Session, normalized_payee: str | None, memo: str | None
) -> tuple[int, float] | None:
    """Best (category id, probability) for an operation with the model of this database, or None when there is no model yet."""
    model = get_model(session)
    return classify_with(model, normalized_payee, memo) if model is not None else None


def evaluate(session: Session, thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS) -> dict:
    """Precision and coverage of the classifier at several thresholds, for the Classifieur screen.

    Trains on the oldest 90 % of the eligible operations and tests on the newest 10 %. Each
    row gives, for one threshold, the share of test operations it would decide (coverage)
    and the share of those it gets right (precision).
    """
    samples = _eligible_samples(session)
    if len(samples) < MIN_TRAINING:
        return {"train_size": len(samples), "test_size": 0, "rows": [], "message": NOT_ENOUGH_MESSAGE}
    split = min(int(len(samples) * 0.9), len(samples) - 1)
    model = NaiveBayes()
    model.fit(samples[:split])
    outcomes = []
    for tokens, label in samples[split:]:
        ranking = model.predict(tokens)
        outcomes.append((ranking[0][1], ranking[0][0] == label) if ranking else None)
    rows = []
    for threshold in thresholds:
        covered = [o for o in outcomes if o is not None and o[0] >= threshold]
        correct = sum(1 for _, ok in covered if ok)
        rows.append(
            {
                "threshold": threshold,
                "coverage": round(len(covered) / len(outcomes), 3),
                "precision": round(correct / len(covered), 3) if covered else None,
            }
        )
    return {"train_size": split, "test_size": len(outcomes), "rows": rows}
