from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, Rule, Transaction
from backend.services import bank_import, import_dispatch

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MINIMAL_QIF_FILE = FIXTURES / "bank_statement_minimal.qif"
CATEGORIZED_QIF_FILE = FIXTURES / "bank_export_categories.qif"
OFX_FILE = FIXTURES / "bank_statement.ofx"


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def account_id(session: Session) -> int:
    account = Account(
        name="Compte courant exemple", type="courant", opening_balance=0.0, opening_date=date(2023, 1, 1)
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def test_minimal_bank_qif_import_matches_verified_counts(session, account_id):
    raw_bytes = MINIMAL_QIF_FILE.read_bytes()
    assert import_dispatch.is_money_dialect(raw_bytes) is False

    analyzed = bank_import.analyze_bank_import(session, account_id, MINIMAL_QIF_FILE.name, raw_bytes)
    assert analyzed["summary"] == {"total": 4, "new": 4, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 4, "transfers": 0}

    committed = bank_import.commit_bank_import(session, analyzed["token"])
    assert committed["summary"]["new"] == 4

    transactions = session.exec(select(Transaction).where(Transaction.account_id == account_id)).all()
    assert len(transactions) == 4
    assert all(t.category_id is None for t in transactions)


def test_bank_qif_import_with_bank_categories_ignores_them(session, account_id):
    raw_bytes = CATEGORIZED_QIF_FILE.read_bytes()
    assert import_dispatch.is_money_dialect(raw_bytes) is False

    analyzed = bank_import.analyze_bank_import(session, account_id, CATEGORIZED_QIF_FILE.name, raw_bytes)
    assert analyzed["summary"] == {"total": 12, "new": 12, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 12, "transfers": 0}
    assert all(line["category_id"] is None for line in analyzed["lines"])

    committed = bank_import.commit_bank_import(session, analyzed["token"])
    assert committed["summary"]["new"] == 12


def test_ofx_import_matches_verified_counts_and_ledger_balance(session, account_id):
    raw_bytes = OFX_FILE.read_bytes()

    analyzed = bank_import.analyze_bank_import(session, account_id, OFX_FILE.name, raw_bytes)
    assert analyzed["summary"] == {"total": 12, "new": 12, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 12, "transfers": 0}
    assert analyzed["ledger_balance"] == 1250.75
    assert analyzed["ledger_balance_date"] == "2024-01-31"

    committed = bank_import.commit_bank_import(session, analyzed["token"])
    assert committed["summary"]["new"] == 12

    transactions = session.exec(select(Transaction).where(Transaction.account_id == account_id)).all()
    assert len(transactions) == 12
    assert all(t.external_id for t in transactions)


def test_reimporting_ofx_file_produces_zero_new_transactions_via_fitid(session, account_id):
    raw_bytes = OFX_FILE.read_bytes()
    first = bank_import.analyze_bank_import(session, account_id, OFX_FILE.name, raw_bytes)
    bank_import.commit_bank_import(session, first["token"])

    second = bank_import.analyze_bank_import(session, account_id, OFX_FILE.name, raw_bytes)
    assert second["summary"]["new"] == 0
    assert second["summary"]["duplicates"] == 12


def test_reimporting_minimal_bank_qif_file_produces_zero_new_transactions_via_fingerprint(session, account_id):
    raw_bytes = MINIMAL_QIF_FILE.read_bytes()
    first = bank_import.analyze_bank_import(session, account_id, MINIMAL_QIF_FILE.name, raw_bytes)
    bank_import.commit_bank_import(session, first["token"])

    second = bank_import.analyze_bank_import(session, account_id, MINIMAL_QIF_FILE.name, raw_bytes)
    assert second["summary"]["new"] == 0
    assert second["summary"]["duplicates"] == 4


def test_bank_qif_import_ignores_bank_category_and_applies_matching_rule(session, account_id):
    category = Category(name="Energie", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    session.add(Rule(field="payee", match_type="contient", pattern="ENERGIE.SOLAIRE", category_id=category.id))
    session.commit()

    raw_bytes = CATEGORIZED_QIF_FILE.read_bytes()
    analyzed = bank_import.analyze_bank_import(session, account_id, CATEGORIZED_QIF_FILE.name, raw_bytes)

    matching_lines = [line for line in analyzed["lines"] if "ENERGIE.SOLAIRE" in line["payee"].upper()]
    assert len(matching_lines) == 1
    matched = matching_lines[0]
    assert matched["category_id"] == category.id
    assert matched["category_path"] is None  # the bank's own "Restaurants, bars..." category is never resolved/stored

    committed = bank_import.commit_bank_import(session, analyzed["token"])
    assert committed["summary"]["uncategorized"] == analyzed["summary"]["total"] - 1
