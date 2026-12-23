from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import create_db_engine, init_db, migrate_transactions_category_source
from backend.models import Account, Category, CategorySuggestion, PayeeMemory, Rule, Transaction
from backend.schemas import (
    RuleCreate,
    TransactionCreate,
    TransactionRead,
    TransactionSplitCreate,
    TransactionSplitsUpdate,
    TransactionUpdate,
)
from backend.services import (
    bank_import,
    categories_service,
    qif_money_import,
    rules_service,
    suggestions_service,
    transactions_service,
)
from backend.services.categorizer import MatchInput, categorize_with_source
from backend.services.payee_normalize import normalize_payee
from tests.security_helpers import TEST_KEY


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "bank_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "money_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


@pytest.fixture
def account(session: Session) -> Account:
    account = Account(name="Courant", type="courant", opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(session: Session, name: str) -> Category:
    category = Category(name=name, kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _create(session: Session, account: Account, category_id: int | None = None) -> Transaction:
    return transactions_service.create_transaction(
        session,
        TransactionCreate(
            account_id=account.id,
            date=date(2025, 1, 5),
            amount=-12.0,
            payee="BOULANGERIE",
            category_id=category_id,
        ),
    )


def _update_payload(transaction: Transaction, **overrides) -> TransactionUpdate:
    data = {
        "date": transaction.date,
        "amount": transaction.amount,
        "payee": transaction.payee,
        "memo": transaction.memo,
        "category_id": transaction.category_id,
    }
    data.update(overrides)
    return TransactionUpdate(**data)


def test_manual_edit_sets_manual(session: Session, account: Account):
    food = _category(session, "Alimentation")
    other = _category(session, "Autre")

    created = _create(session, account, category_id=food.id)
    assert created.category_source == "manual"

    uncategorized = _create(session, account)
    assert uncategorized.category_source is None

    updated = transactions_service.update_transaction(
        session, uncategorized.id, _update_payload(uncategorized, category_id=other.id)
    )
    assert updated.category_source == "manual"

    cleared = transactions_service.update_transaction(
        session, uncategorized.id, _update_payload(updated, category_id=None)
    )
    assert cleared.category_id is None
    assert cleared.category_source is None


def test_unchanged_category_keeps_source(session: Session, account: Account):
    food = _category(session, "Alimentation")
    transaction = _create(session, account, category_id=food.id)
    transaction.category_source = "rule"
    session.add(transaction)
    session.commit()

    updated = transactions_service.update_transaction(
        session, transaction.id, _update_payload(transaction, memo="note")
    )

    assert updated.memo == "note"
    assert updated.category_id == food.id
    assert updated.category_source == "rule"

    uncategorized = _create(session, account)
    uncategorized.category_source = "import"
    session.add(uncategorized)
    session.commit()
    untouched = transactions_service.update_transaction(
        session, uncategorized.id, _update_payload(uncategorized, memo="x")
    )
    assert untouched.category_source == "import"


def test_set_splits_does_not_change_parent_source(session: Session, account: Account):
    food = _category(session, "Alimentation")
    transaction = _create(session, account, category_id=food.id)

    transactions_service.set_splits(
        session,
        transaction.id,
        TransactionSplitsUpdate(
            splits=[
                TransactionSplitCreate(category_id=food.id, amount=-7.0),
                TransactionSplitCreate(category_id=food.id, amount=-5.0),
            ]
        ),
    )

    session.expire_all()
    assert session.get(Transaction, transaction.id).category_source == "manual"


def test_transaction_read_exposes_category_source(session: Session, account: Account):
    food = _category(session, "Alimentation")
    transaction = _create(session, account, category_id=food.id)

    assert TransactionRead.model_validate(transaction).category_source == "manual"


MONEY_QIF = (
    "!Type:Bank\r\n"
    "D05/01'2024\r\n"
    "T-30.00\r\n"
    "PCARTE Restaurant Le Test\r\n"
    "LAlimentation:Restaurant\r\n"
    "^\r\n"
    "D06/01'2024\r\n"
    "T-12.00\r\n"
    "PCARTE Inconnu Sans Categorie\r\n"
    "^\r\n"
).encode("cp1252")


def test_money_import_sets_import(session: Session, account: Account):
    parent = Category(name="Alimentation", kind="depense")
    session.add(parent)
    session.commit()
    session.refresh(parent)
    session.add(Category(name="Restaurant", kind="depense", parent_id=parent.id))
    session.commit()

    analyzed = qif_money_import.analyze_money_import(session, account.id, "m.qif", MONEY_QIF)
    qif_money_import.commit_money_import(session, analyzed["token"])

    by_payee = {
        t.payee: t for t in session.exec(select(Transaction).where(Transaction.account_id == account.id))
    }
    assert by_payee["CARTE Restaurant Le Test"].category_id is not None
    assert by_payee["CARTE Restaurant Le Test"].category_source == "import"
    assert by_payee["CARTE Inconnu Sans Categorie"].category_id is None
    assert by_payee["CARTE Inconnu Sans Categorie"].category_source is None


BANK_QIF = (
    "!Type:Bank\r\n"
    "D03/06/26\r\n"
    "T-20.00\r\n"
    "PPRLV Axa Banque Financement\r\n"
    "^\r\n"
    "D04/06/26\r\n"
    "T-8.00\r\n"
    "PCARTE Boulangerie Dupont\r\n"
    "^\r\n"
    "D05/06/26\r\n"
    "T-5.00\r\n"
    "PCARTE Totalement Inconnu\r\n"
    "^\r\n"
).encode("utf-8")


def test_bank_import_rule_and_memory_sources(session: Session, account: Account):
    insurance = _category(session, "Assurance")
    bread = _category(session, "Boulangerie")
    session.add(
        Rule(field="payee", match_type="contient", pattern="AXA", category_id=insurance.id)
    )
    session.add(
        PayeeMemory(
            normalized_payee=normalize_payee("CARTE Boulangerie Dupont"),
            category_id=bread.id,
            hit_count=1,
        )
    )
    session.commit()

    analyzed = bank_import.analyze_bank_import(session, account.id, "r.qif", BANK_QIF)

    sources = {line["amount"]: line["category_source"] for line in analyzed["lines"]}
    assert sources == {-20.0: "rule", -8.0: "memory", -5.0: None}
    assert set(analyzed["summary"]) == {"total", "new", "duplicates", "probable_duplicates", "mirrors", "uncategorized", "transfers"}

    bank_import.commit_bank_import(session, analyzed["token"])
    stored = {
        t.amount: (t.category_id, t.category_source)
        for t in session.exec(select(Transaction).where(Transaction.account_id == account.id))
    }
    assert stored == {
        -20.0: (insurance.id, "rule"),
        -8.0: (bread.id, "memory"),
        -5.0: (None, None),
    }


def test_accepted_suggestion_sets_suggestion(session: Session, account: Account):
    food = _category(session, "Alimentation")
    transaction = _create(session, account)
    suggestions_service.propose(
        session, [{"transaction_id": transaction.id, "category_id": food.id, "reason": "r"}]
    )
    suggestion = session.exec(select(CategorySuggestion)).one()

    suggestions_service.accept(session, suggestion.id)

    session.expire_all()
    refreshed = session.get(Transaction, transaction.id)
    assert refreshed.category_id == food.id
    assert refreshed.category_source == "suggestion"


def test_apply_rule_sets_rule(session: Session, account: Account):
    insurance = _category(session, "Assurance")
    other = _category(session, "Autre")
    free = _create(session, account)
    manual = _create(session, account, category_id=other.id)
    for transaction in (free, manual):
        transaction.payee = "AXA FRANCE"
        transaction.normalized_payee = "AXA FRANCE"
        session.add(transaction)
    session.commit()
    rule = rules_service.create_rule(
        session,
        RuleCreate(field="payee", match_type="contient", pattern="AXA", category_id=insurance.id),
    )

    assert rules_service.apply_rule(session, rule.id) == {"updated": 1}
    session.expire_all()
    assert session.get(Transaction, free.id).category_source == "rule"
    assert session.get(Transaction, manual.id).category_source == "manual"

    assert rules_service.apply_rule(session, rule.id, include_categorized=True) == {"updated": 1}
    session.expire_all()
    assert session.get(Transaction, manual.id).category_source == "rule"


def _create_old_transactions_table(engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE transactions (
                id INTEGER NOT NULL PRIMARY KEY,
                account_id INTEGER NOT NULL,
                date DATE NOT NULL,
                amount FLOAT NOT NULL,
                raw_payee VARCHAR NOT NULL,
                payee VARCHAR NOT NULL,
                category_id INTEGER
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO transactions (id, account_id, date, amount, raw_payee, payee, category_id) "
            "VALUES (1, 1, '2024-01-01', -1.0, 'X', 'X', 3)"
        )


def test_migration_adds_category_source(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_transactions_table(engine)

    migrate_transactions_category_source(engine)
    migrate_transactions_category_source(engine)

    columns = {column["name"]: column for column in inspect(engine).get_columns("transactions")}
    assert "category_source" in columns
    assert columns["category_source"]["nullable"] is True
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT category_source FROM transactions").scalar() is None

    init_db(engine)
    assert "category_source" in [c["name"] for c in inspect(engine).get_columns("transactions")]


def test_migration_on_fresh_db_is_noop(tmp_path: Path):
    engine = create_db_engine(tmp_path / "fresh.db", TEST_KEY)

    migrate_transactions_category_source(engine)
    assert not inspect(engine).has_table("transactions")

    init_db(engine)
    assert "category_source" in [c["name"] for c in inspect(engine).get_columns("transactions")]


def test_categorize_with_source_reports_rule_memory_or_none(session: Session, account: Account):
    insurance = _category(session, "Assurance")
    bread = _category(session, "Boulangerie")
    session.add(Rule(field="payee", match_type="contient", pattern="AXA", category_id=insurance.id))
    session.add(PayeeMemory(normalized_payee="BOULANGERIE", category_id=bread.id, hit_count=1))
    session.commit()

    def categorize(payee: str) -> tuple:
        item = MatchInput(
            account_id=account.id, normalized_payee=payee, raw_payee=None, memo=None, amount=None
        )
        result = categorize_with_source(session, item)
        return result.category_id, result.source

    assert categorize("AXA FRANCE") == (insurance.id, "rule")
    assert categorize("BOULANGERIE") == (bread.id, "memory")
    assert categorize("INCONNU") == (None, None)


def test_deleting_category_clears_source(session: Session, account: Account):
    food = _category(session, "Alimentation")
    transaction = _create(session, account, category_id=food.id)
    assert transaction.category_source == "manual"

    categories_service.delete_category(session, food.id)

    session.expire_all()
    refreshed = session.get(Transaction, transaction.id)
    assert refreshed.category_id is None
    assert refreshed.category_source is None
