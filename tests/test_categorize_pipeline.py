from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import get_db_session
from backend.main import app
from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    PayeeMemory,
    Rule,
    Setting,
    Transaction,
)
from backend.services import bank_import, classifier, suggestions_service
from backend.services.categorizer import (
    Categorization,
    MatchInput,
    categorize_with_source,
    get_thresholds,
)


@pytest.fixture(autouse=True)
def fresh_cache():
    classifier.reset_cache()
    yield
    classifier.reset_cache()


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'pipeline.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as db_session:
        yield db_session


def add(session: Session, obj):
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


@pytest.fixture
def account(session: Session) -> Account:
    return add(session, Account(name="Courant", type="courant", opening_date=date(2026, 1, 1)))


@pytest.fixture
def cats(session: Session) -> dict[str, Category]:
    return {
        name: add(session, Category(name=name, kind="depense"))
        for name in ("Courses", "Train", "Assurance")
    }


def make_tx(session, account, payee, category=None, day=0, **kwargs) -> Transaction:
    return add(
        session,
        Transaction(
            account_id=account.id,
            date=date(2026, 1, 1) + timedelta(days=day),
            amount=-10.0,
            raw_payee=payee,
            payee=payee,
            normalized_payee=payee,
            category_id=category.id if category else None,
            **kwargs,
        ),
    )


def seed(session, account, cats):
    """Training set: "CARREFOUR MARKET PARIS" is confidently Courses (> 0.95),
    "PARIS BILLET" leans Train (about 0.71) and "AMAZON" is a coin toss (about 0.55)."""
    for i in range(30):
        make_tx(session, account, f"CARREFOUR MARKET {i:03d} PARIS", cats["Courses"], day=i)
        make_tx(session, account, f"SNCF {i:03d} BILLET", cats["Train"], day=i)
    for i in range(8):
        make_tx(session, account, "AMAZON MARKETPLACE", cats["Courses"], day=i)
    for i in range(4):
        make_tx(session, account, "AMAZON MARKETPLACE", cats["Train"], day=i)


def item(account, payee) -> MatchInput:
    return MatchInput(
        account_id=account.id, normalized_payee=payee, raw_payee=payee, memo=None, amount=-10.0
    )


def test_rule_beats_memory_and_classifier(session, account, cats):
    seed(session, account, cats)
    rule = add(
        session,
        Rule(field="payee", match_type="contient", pattern="CARREFOUR", category_id=cats["Assurance"].id),
    )
    add(session, PayeeMemory(normalized_payee="CARREFOUR MARKET PARIS", category_id=cats["Train"].id))

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert result == Categorization(
        category_id=cats["Assurance"].id,
        source="rule",
        confidence=None,
        rule_id=rule.id,
        suggested_category_id=None,
        suggested_confidence=None,
    )


def test_memory_beats_classifier(session, account, cats):
    seed(session, account, cats)
    add(session, PayeeMemory(normalized_payee="CARREFOUR MARKET PARIS", category_id=cats["Train"].id))

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert result.category_id == cats["Train"].id
    assert result.source == "memory"
    assert result.rule_id is None
    assert result.suggested_category_id is None


def test_classifier_above_auto_threshold_applied(session, account, cats):
    seed(session, account, cats)

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert result.category_id == cats["Courses"].id
    assert result.source == "classifier"
    assert result.confidence >= 0.95
    assert result.suggested_category_id is None
    assert result.suggested_confidence is None


def test_classifier_between_thresholds_suggested(session, account, cats):
    seed(session, account, cats)

    result = categorize_with_source(session, item(account, "PARIS BILLET"))

    assert result.category_id is None
    assert result.source is None
    assert result.confidence is None
    assert result.suggested_category_id == cats["Train"].id
    assert 0.60 <= result.suggested_confidence < 0.95


def test_classifier_below_suggest_threshold_nothing(session, account, cats):
    seed(session, account, cats)

    result = categorize_with_source(session, item(account, "AMAZON"))

    assert result == Categorization(None, None, None, None, None, None)


def test_classifier_respects_threshold_settings(session, account, cats):
    seed(session, account, cats)
    add(session, Setting(key="classifier_auto_threshold", value="0.7"))
    add(session, Setting(key="classifier_suggest_threshold", value="0.5"))

    applied = categorize_with_source(session, item(account, "PARIS BILLET"))
    suggested = categorize_with_source(session, item(account, "AMAZON"))

    assert get_thresholds(session) == (0.7, 0.5)
    assert (applied.category_id, applied.source) == (cats["Train"].id, "classifier")
    assert suggested.suggested_category_id == cats["Courses"].id


@pytest.mark.parametrize("value", ["abc", "1.5"])
def test_invalid_threshold_setting_uses_default(session, value):
    add(session, Setting(key="classifier_auto_threshold", value=value))
    add(session, Setting(key="classifier_suggest_threshold", value=value))

    assert get_thresholds(session) == (0.95, 0.60)


def test_bank_commit_creates_classifier_suggestions(session, account, cats):
    seed(session, account, cats)
    raw = (
        "!Type:Bank\r\n"
        "D10/07/2026\r\nT-20.00\r\nPPARIS BILLET\r\n^\r\n"
        "D11/07/2026\r\nT-30.00\r\nPCARREFOUR MARKET PARIS\r\n^\r\n"
        "D12/07/2026\r\nT-40.00\r\nPAMAZON\r\n^\r\n"
    ).encode("utf-8")

    analyzed = bank_import.analyze_bank_import(session, account.id, "releve.qif", raw)

    assert analyzed["summary"] == {
        "total": 3, "new": 3, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 2, "transfers": 0,
    }
    billet, carrefour, amazon = analyzed["lines"]
    assert billet["category_id"] is None
    assert billet["category_source"] is None
    assert billet["suggested_category_id"] == cats["Train"].id
    assert 0.60 <= billet["suggested_confidence"] < 0.95
    assert carrefour["category_id"] == cats["Courses"].id
    assert carrefour["category_source"] == "classifier"
    assert carrefour["confidence"] >= 0.95
    assert amazon["suggested_category_id"] is None

    committed = bank_import.commit_bank_import(session, analyzed["token"])

    assert committed["suggested_count"] == 1
    assert committed["summary"] == {"total": 3, "new": 3, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 2}
    stored = {
        t.payee: t
        for t in session.exec(
            select(Transaction).where(Transaction.import_batch_id == committed["import_batch_id"])
        ).all()
    }
    assert stored["PARIS BILLET"].category_id is None
    assert stored["CARREFOUR MARKET PARIS"].category_source == "classifier"
    suggestions = session.exec(select(CategorySuggestion)).all()
    assert len(suggestions) == 1
    suggestion = suggestions[0]
    assert suggestion.transaction_id == stored["PARIS BILLET"].id
    assert suggestion.category_id == cats["Train"].id
    assert suggestion.source == "classifier"
    assert suggestion.status == "pending"
    expected = round(billet["suggested_confidence"] * 100)
    assert suggestion.reason == f"Classifieur local, confiance {expected} %"


def test_rules_apply_creates_classifier_suggestions(engine, session, account, cats):
    seed(session, account, cats)
    billet = make_tx(session, account, "PARIS BILLET")
    carrefour = make_tx(session, account, "CARREFOUR MARKET PARIS")
    # Another payee than the billet: a transfer with the same payee would silence the
    # classifier for it (usually_a_transfer, C-200).
    transfer = make_tx(session, account, "SNCF BILLET", is_transfer=True)

    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    try:
        client = TestClient(app)
        first = client.post("/rules/apply")
        second = client.post("/rules/apply")
    finally:
        app.dependency_overrides.clear()

    # The transfer is not "uncategorized" (a transfer has no category): only the billet remains.
    assert first.json() == {"updated": 1, "remaining_uncategorized": 1}
    assert second.json() == {"updated": 0, "remaining_uncategorized": 1}
    session.expire_all()
    assert session.get(Transaction, carrefour.id).category_source == "classifier"
    suggestions = session.exec(select(CategorySuggestion)).all()
    assert [(s.transaction_id, s.category_id, s.source, s.status) for s in suggestions] == [
        (billet.id, cats["Train"].id, "classifier", "pending")
    ]
    assert transfer.id not in [s.transaction_id for s in suggestions]


def test_pending_list_includes_source(session, account, cats):
    claude_tx = make_tx(session, account, "BOULANGERIE")
    local_tx = make_tx(session, account, "PRESSING")
    suggestions_service.propose(
        session, [{"transaction_id": claude_tx.id, "category_id": cats["Courses"].id}]
    )
    suggestions_service.propose(
        session,
        [{"transaction_id": local_tx.id, "category_id": cats["Courses"].id}],
        source="classifier",
    )

    rows = suggestions_service.list_pending(session)

    assert {row["transaction_id"]: row["source"] for row in rows} == {
        claude_tx.id: "claude",
        local_tx.id: "classifier",
    }


def test_auto_threshold_of_one_disables_auto_apply(session, account, cats, monkeypatch):
    seed(session, account, cats)
    add(session, Setting(key="classifier_auto_threshold", value="1"))
    monkeypatch.setattr(classifier, "classify_with", lambda model, payee, memo: (cats["Courses"].id, 1.0))

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert get_thresholds(session)[0] == 1.0
    assert result.category_id is None
    assert result.source is None
    assert result.suggested_category_id == cats["Courses"].id
    assert result.suggested_confidence == 1.0


def test_rules_apply_discards_pending_suggestion_of_categorized_row(engine, session, account, cats):
    add(
        session,
        Rule(field="payee", match_type="contient", pattern="BOULANGERIE", category_id=cats["Courses"].id),
    )
    row = make_tx(session, account, "BOULANGERIE DUPONT")
    suggestions_service.propose(
        session, [{"transaction_id": row.id, "category_id": cats["Train"].id}]
    )
    before = session.get(Transaction, row.id).updated_at

    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    try:
        response = TestClient(app).post("/rules/apply")
    finally:
        app.dependency_overrides.clear()

    assert response.json() == {"updated": 1, "remaining_uncategorized": 0}
    session.expire_all()
    assert session.exec(select(CategorySuggestion)).one().status == "rejected"
    stored = session.get(Transaction, row.id)
    assert stored.category_id == cats["Courses"].id
    assert stored.updated_at is not None and stored.updated_at != before


def test_classifier_abstains_for_payee_usually_a_transfer_on_the_account(session, account, cats):
    """C-200: a label that is a transfer every month must not be classified as an expense."""
    seed(session, account, cats)
    for day in range(3):
        make_tx(session, account, "CARREFOUR MARKET PARIS", day=day, is_transfer=True)

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert result == Categorization(None, None, None, None, None, None)


def test_classifier_abstains_for_legacy_transfer_without_normalized_payee(session, account, cats):
    seed(session, account, cats)
    legacy = make_tx(session, account, "VIR SEPA Carrefour Market Paris", is_transfer=True)
    legacy.normalized_payee = None
    add(session, legacy)

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert result == Categorization(None, None, None, None, None, None)


def test_classifier_ignores_transfers_of_another_account(session, account, cats):
    seed(session, account, cats)
    other = add(session, Account(name="Livret", type="epargne", opening_date=date(2026, 1, 1)))
    make_tx(session, other, "CARREFOUR MARKET PARIS", is_transfer=True)

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert result.source == "classifier"
    assert result.category_id == cats["Courses"].id


def test_classifier_still_applies_when_payee_is_mostly_categorized(session, account, cats):
    seed(session, account, cats)
    make_tx(session, account, "CARREFOUR MARKET PARIS", is_transfer=True)
    make_tx(session, account, "CARREFOUR MARKET PARIS", cats["Courses"], day=1)
    make_tx(session, account, "CARREFOUR MARKET PARIS", cats["Courses"], day=2)

    result = categorize_with_source(session, item(account, "CARREFOUR MARKET PARIS"))

    assert result.source == "classifier"
    assert result.category_id == cats["Courses"].id
