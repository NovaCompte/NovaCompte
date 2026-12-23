from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, ImportBatch, PayeeMemory, Transaction, TransactionSplit
from backend.services import qif_money_import
from backend.services.seed_categories import seed_categories_from_csv

MONEY_FILE = Path(__file__).resolve().parent / "fixtures" / "money_export.qif"


FIXTURE_CATEGORIES = Path(__file__).parent / "fixtures" / "money_export_categories.csv"
"""Categories of tests/fixtures/money_export.qif (all but the deliberately unknown one)."""

@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        # The fixture's own category tree, so the test never depends on the shipped default list.
        seed_categories_from_csv(db_session, FIXTURE_CATEGORIES)
        yield db_session


@pytest.fixture
def account_id(session: Session) -> int:
    account = Account(
        name="Compte courant exemple", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def test_first_import_of_money_file_matches_verified_counts(session, account_id):
    raw_bytes = MONEY_FILE.read_bytes()

    analyzed = qif_money_import.analyze_money_import(session, account_id, MONEY_FILE.name, raw_bytes)
    assert analyzed["summary"] == {
        "total": 27,
        "new": 27,
        "duplicates": 0,
        "uncategorized": 3,
        "transfers": 4,
    }

    committed = qif_money_import.commit_money_import(session, analyzed["token"])
    assert committed["summary"] == {"total": 27, "new": 27, "duplicates": 0, "uncategorized": 3}

    transactions = session.exec(select(Transaction).where(Transaction.account_id == account_id)).all()
    assert len(transactions) == 27
    assert all("�" not in (t.payee or "") for t in transactions), "CP1252 characters were not mangled"
    assert any("ÉTÉ" in (t.payee or "") for t in transactions), "accented capitals survived the CP1252 decoding"
    assert sum(1 for t in transactions if t.is_transfer) == 4
    assert sum(1 for t in transactions if t.is_split) == 2

    splits = session.exec(select(TransactionSplit)).all()
    assert len(splits) == 5

    batch = session.get(ImportBatch, committed["import_batch_id"])
    assert batch.detected_encoding == "cp1252"
    assert batch.format == "QIF"

    memories = session.exec(select(PayeeMemory)).all()
    assert len(memories) > 0


def test_reimporting_the_same_file_produces_zero_new_transactions(session, account_id):
    raw_bytes = MONEY_FILE.read_bytes()
    first = qif_money_import.analyze_money_import(session, account_id, MONEY_FILE.name, raw_bytes)
    qif_money_import.commit_money_import(session, first["token"])

    second = qif_money_import.analyze_money_import(session, account_id, MONEY_FILE.name, raw_bytes)
    assert second["summary"]["new"] == 0
    assert second["summary"]["duplicates"] == 27

    committed_again = qif_money_import.commit_money_import(session, second["token"])
    assert committed_again["summary"]["new"] == 0

    transactions = session.exec(select(Transaction).where(Transaction.account_id == account_id)).all()
    assert len(transactions) == 27
