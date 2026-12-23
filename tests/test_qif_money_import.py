from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, ImportBatch, PayeeMemory, Transaction, TransactionSplit
from backend.services import qif_money_import

SAMPLE = (
    "!Type:Bank\r\n"
    "D20/03'2019\r\n"
    "T0.00\r\n"
    "PSolde initial\r\n"
    "L[Compte]\r\n"
    "^\r\n"
    "D05/01'2024\r\n"
    "T-30.00\r\n"
    "PCARTE 03/01/24 Restaurant Le Test\r\n"
    "LAlimentation:Restaurant\r\n"
    "^\r\n"
    "D06/01'2024\r\n"
    "T-50.00\r\n"
    "PVIR SEPA Vers Compte Epargne\r\n"
    "L[Compte Epargne]\r\n"
    "^\r\n"
    "D07/01'2024\r\n"
    "T-100.00\r\n"
    "PCARTE Multi Achat\r\n"
    "LAlimentation\r\n"
    "SAlimentation:Restaurant\r\n"
    "$-60.00\r\n"
    "SAlimentation\r\n"
    "$-40.00\r\n"
    "^\r\n"
    "D05/01'2024\r\n"
    "T-30.00\r\n"
    "PCARTE 03/01/24 Restaurant Le Test\r\n"
    "LAlimentation:Restaurant\r\n"
    "^\r\n"
).encode("cp1252")


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def account_id(session: Session) -> int:
    account = Account(name="Compte", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


@pytest.fixture
def seeded_categories(session: Session) -> None:
    parent = Category(name="Alimentation", kind="depense")
    session.add(parent)
    session.commit()
    session.refresh(parent)
    session.add(Category(name="Restaurant", kind="depense", parent_id=parent.id))
    session.commit()


def test_analyze_returns_preview_with_expected_summary(session, account_id, seeded_categories):
    result = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)

    assert result["summary"] == {"total": 4, "new": 4, "duplicates": 0, "uncategorized": 0, "transfers": 1}
    assert len(result["lines"]) == 4
    assert result["token"]

    plain_line = result["lines"][0]
    assert plain_line["payee"] == "CARTE 03/01/24 Restaurant Le Test"
    assert plain_line["category_id"] is not None
    assert plain_line["is_duplicate"] is False


def test_analyze_does_not_dedup_two_genuinely_identical_lines_in_the_same_file(session, account_id, seeded_categories):
    result = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)

    restaurant_lines = [line for line in result["lines"] if line["payee"].endswith("Restaurant Le Test")]
    assert len(restaurant_lines) == 2
    assert all(line["is_duplicate"] is False for line in restaurant_lines)


def test_analyze_caches_upload_for_commit(session, account_id, seeded_categories):
    result = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)

    assert (qif_money_import.cache_dir() / f"{result['token']}.qif").exists()
    assert (qif_money_import.cache_dir() / f"{result['token']}.json").exists()


def test_commit_writes_transactions_splits_batch_and_payee_memory(session, account_id, seeded_categories):
    analyzed = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)

    result = qif_money_import.commit_money_import(session, analyzed["token"])

    assert result["summary"] == {"total": 4, "new": 4, "duplicates": 0, "uncategorized": 0}

    transactions = session.exec(select(Transaction).where(Transaction.account_id == account_id)).all()
    assert len(transactions) == 4
    assert sum(1 for t in transactions if t.is_transfer) == 1
    assert sum(1 for t in transactions if t.is_split) == 1

    split_transaction = next(t for t in transactions if t.is_split)
    splits = session.exec(
        select(TransactionSplit).where(TransactionSplit.transaction_id == split_transaction.id)
    ).all()
    assert len(splits) == 2

    batch = session.get(ImportBatch, result["import_batch_id"])
    assert batch.count_new == 4
    assert batch.count_duplicates == 0
    assert batch.filename == "sample.qif"
    assert batch.format == "QIF"

    memories = session.exec(select(PayeeMemory)).all()
    assert len(memories) == 1
    assert memories[0].hit_count == 2


def test_commit_archives_file_and_clears_cache(session, account_id, seeded_categories):
    analyzed = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)
    token = analyzed["token"]

    qif_money_import.commit_money_import(session, token)

    assert not (qif_money_import.cache_dir() / f"{token}.qif").exists()
    assert not (qif_money_import.cache_dir() / f"{token}.json").exists()
    archived = list(qif_money_import.imports_dir().glob("*sample.qif.enc"))
    assert len(archived) == 1


def test_commit_unknown_token_raises_file_not_found(session):
    with pytest.raises(FileNotFoundError):
        qif_money_import.commit_money_import(session, "does-not-exist")


def test_reanalyze_after_commit_flags_everything_as_duplicate(session, account_id, seeded_categories):
    analyzed = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)
    qif_money_import.commit_money_import(session, analyzed["token"])

    reanalyzed = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)

    assert reanalyzed["summary"]["new"] == 0
    assert reanalyzed["summary"]["duplicates"] == 4


def test_opening_balance_record_is_excluded_from_preview(session, account_id, seeded_categories):
    result = qif_money_import.analyze_money_import(session, account_id, "sample.qif", SAMPLE)

    assert all(line["payee"] != "Solde initial" for line in result["lines"])


def test_commit_sanitizes_path_traversal_filename(session, account_id, seeded_categories):
    analyzed = qif_money_import.analyze_money_import(
        session, account_id, "../../evil.qif", SAMPLE
    )

    qif_money_import.commit_money_import(session, analyzed["token"])

    assert not (qif_money_import.imports_dir().parent.parent / "evil.qif").exists()
    archived = list(qif_money_import.imports_dir().glob("*"))
    assert len(archived) == 1
    assert archived[0].parent == qif_money_import.imports_dir()
    assert ".." not in archived[0].name
    assert archived[0].name.endswith("_evil.qif.enc")


def test_commit_rejects_non_hex_token_without_touching_filesystem(session, tmp_path):
    outside_marker = tmp_path / "etc_passwd_marker"

    with pytest.raises(FileNotFoundError):
        qif_money_import.commit_money_import(session, "../../etc/passwd")

    assert not outside_marker.exists()
    assert not qif_money_import.cache_dir().exists() or list(qif_money_import.cache_dir().glob("*")) == []


def test_commit_links_bracket_transfer_when_target_leg_already_exists(session, seeded_categories):
    source_account = Account(name="Compte", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    target_account = Account(name="Compte Epargne", type="epargne", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(source_account)
    session.add(target_account)
    session.commit()
    session.refresh(source_account)
    session.refresh(target_account)

    target_leg = Transaction(
        account_id=target_account.id,
        date=date(2024, 1, 6),
        amount=50.0,
        raw_payee="VIR RECU",
        payee="VIR RECU",
    )
    session.add(target_leg)
    session.commit()
    session.refresh(target_leg)

    analyzed = qif_money_import.analyze_money_import(session, source_account.id, "sample.qif", SAMPLE)
    qif_money_import.commit_money_import(session, analyzed["token"])

    session.refresh(target_leg)
    source_leg = session.exec(
        select(Transaction).where(
            Transaction.account_id == source_account.id, Transaction.transfer_target_name == "Compte Epargne"
        )
    ).one()
    assert source_leg.linked_transaction_id == target_leg.id
    assert target_leg.linked_transaction_id == source_leg.id
