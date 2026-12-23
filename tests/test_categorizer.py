from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, PayeeMemory, Rule
from backend.services import categorizer


@pytest.fixture
def session(tmp_path: Path) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def category_id(session: Session) -> int:
    category = Category(name="Alimentation", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    return category.id


@pytest.fixture
def other_category_id(session: Session) -> int:
    category = Category(name="Loisirs", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    return category.id


@pytest.fixture
def account_id(session: Session) -> int:
    from datetime import date

    account = Account(name="Compte", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def test_apply_rules_matches_contient_case_insensitively(session, account_id, category_id):
    session.add(Rule(field="payee", match_type="contient", pattern="netflix", category_id=category_id))
    session.commit()

    result = categorizer.apply_rules(session, account_id, "NETFLIX.COM", None)
    assert result == category_id


def test_apply_rules_matches_exact(session, account_id, category_id):
    session.add(Rule(field="payee", match_type="exact", pattern="EDF", category_id=category_id))
    session.commit()

    assert categorizer.apply_rules(session, account_id, "EDF", None) == category_id
    assert categorizer.apply_rules(session, account_id, "EDF ENERGIE", None) is None


def test_apply_rules_matches_regex_on_memo(session, account_id, category_id):
    session.add(Rule(field="memo", match_type="regex", pattern=r"^ABO\s", category_id=category_id))
    session.commit()

    assert categorizer.apply_rules(session, account_id, "SOMEPAYEE", "ABO mensuel") == category_id
    assert categorizer.apply_rules(session, account_id, "SOMEPAYEE", "mensuel ABO") is None


def test_apply_rules_ignores_disabled_rules(session, account_id, category_id):
    session.add(Rule(field="payee", match_type="contient", pattern="NETFLIX", category_id=category_id, enabled=False))
    session.commit()

    assert categorizer.apply_rules(session, account_id, "NETFLIX", None) is None


def test_apply_rules_prefers_account_scoped_rule_over_global(
    session, account_id, category_id, other_category_id
):
    session.add(Rule(field="payee", match_type="contient", pattern="CARREFOUR", category_id=category_id, priority=0))
    session.add(
        Rule(
            field="payee",
            match_type="contient",
            pattern="CARREFOUR",
            category_id=other_category_id,
            priority=0,
            scope_account_id=account_id,
        )
    )
    session.commit()

    assert categorizer.apply_rules(session, account_id, "CARREFOUR MARKET", None) == other_category_id


def test_apply_rules_prefers_higher_priority_within_same_scope(
    session, account_id, category_id, other_category_id
):
    session.add(Rule(field="payee", match_type="contient", pattern="CARREFOUR", category_id=category_id, priority=1))
    session.add(Rule(field="payee", match_type="contient", pattern="CARREFOUR", category_id=other_category_id, priority=5))
    session.commit()

    assert categorizer.apply_rules(session, account_id, "CARREFOUR MARKET", None) == other_category_id


def test_apply_rules_skips_invalid_regex_pattern(session, account_id, category_id):
    session.add(Rule(field="payee", match_type="regex", pattern="[", category_id=category_id))
    session.commit()

    assert categorizer.apply_rules(session, account_id, "ANYTHING", None) is None


def test_apply_rules_valid_regex_still_matches_alongside_invalid_one(
    session, account_id, category_id, other_category_id
):
    session.add(Rule(field="payee", match_type="regex", pattern="[", category_id=category_id, priority=5))
    session.add(
        Rule(field="payee", match_type="regex", pattern=r"^CARREFOUR", category_id=other_category_id, priority=0)
    )
    session.commit()

    assert categorizer.apply_rules(session, account_id, "CARREFOUR MARKET", None) == other_category_id


def test_apply_rules_returns_none_when_nothing_matches(session, account_id):
    assert categorizer.apply_rules(session, account_id, "UNKNOWN PAYEE", None) is None


def test_apply_rules_never_matches_unrecognized_field(session, account_id, category_id):
    session.add(Rule(field="", match_type="contient", pattern="CARREFOUR", category_id=category_id))
    session.commit()

    assert categorizer.apply_rules(session, account_id, "CARREFOUR MARKET", None) is None


def test_suggest_from_memory_returns_highest_hit_count(session, category_id, other_category_id):
    session.add(PayeeMemory(normalized_payee="CARREFOUR", category_id=other_category_id, hit_count=1))
    session.add(PayeeMemory(normalized_payee="CARREFOUR", category_id=category_id, hit_count=5))
    session.commit()

    assert categorizer.suggest_from_memory(session, "CARREFOUR") == category_id


def test_suggest_from_memory_returns_none_when_no_match(session):
    assert categorizer.suggest_from_memory(session, "UNKNOWN") is None


def test_categorize_transaction_prefers_rules_over_memory(session, account_id, category_id, other_category_id):
    session.add(Rule(field="payee", match_type="contient", pattern="CARREFOUR", category_id=category_id))
    session.add(PayeeMemory(normalized_payee="CARREFOUR MARKET", category_id=other_category_id, hit_count=9))
    session.commit()

    assert categorizer.categorize_transaction(session, account_id, "CARREFOUR MARKET", None) == category_id


def test_categorize_transaction_falls_back_to_memory(session, account_id, category_id):
    session.add(PayeeMemory(normalized_payee="CARREFOUR MARKET", category_id=category_id, hit_count=1))
    session.commit()

    assert categorizer.categorize_transaction(session, account_id, "CARREFOUR MARKET", None) == category_id


def test_categorize_transaction_returns_none_when_nothing_matches(session, account_id):
    assert categorizer.categorize_transaction(session, account_id, "TOTALLY UNKNOWN", None) is None


def test_feed_payee_memory_creates_new_row(session, category_id):
    categorizer.feed_payee_memory(session, "NOUVEAU PAYEE", category_id)
    session.commit()

    memory = session.exec(select(PayeeMemory)).first()
    assert memory.normalized_payee == "NOUVEAU PAYEE"
    assert memory.hit_count == 1
    assert memory.last_used is not None


def test_feed_payee_memory_increments_existing_row(session, category_id):
    session.add(
        PayeeMemory(
            normalized_payee="CARREFOUR",
            category_id=category_id,
            hit_count=2,
            last_used=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )
    )
    session.commit()

    categorizer.feed_payee_memory(session, "CARREFOUR", category_id)
    session.commit()

    memory = session.exec(select(PayeeMemory)).first()
    assert memory.hit_count == 3


def test_categorize_with_source_returns_transfer_account(session: Session):
    account = Account(name="Livret", type="epargne", opening_date=datetime(2026, 1, 1).date())
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(
        Rule(field="payee", match_type="contient", pattern="LIVRET", category_id=None, transfer_account_id=account.id)
    )
    session.commit()

    result = categorizer.categorize_with_source(
        session, categorizer.MatchInput(account_id=99, normalized_payee="VIR LIVRET", raw_payee=None, memo=None, amount=-5.0),
        model=None,
    )

    assert result.category_id is None
    assert result.source == "rule"
    assert result.transfer_account_id == account.id


def test_category_rule_result_has_no_transfer_account(session: Session, category_id: int):
    session.add(Rule(field="payee", match_type="contient", pattern="CARREFOUR", category_id=category_id))
    session.commit()

    result = categorizer.categorize_with_source(
        session, categorizer.MatchInput(account_id=1, normalized_payee="CARREFOUR", raw_payee=None, memo=None, amount=-5.0),
        model=None,
    )

    assert result.category_id == category_id
    assert result.transfer_account_id is None
