from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Transaction
from backend.services import bank_import, import_dispatch, qif_money_import

MONEY_SAMPLE = (
    "!Type:Bank\r\n"
    "D20/03'2019\r\n"
    "T0.00\r\n"
    "PSolde initial\r\n"
    "^\r\n"
    "D05/01'2024\r\n"
    "T-30.00\r\n"
    "PCARTE 03/01/24 Restaurant Le Test\r\n"
    "^\r\n"
).encode("cp1252")

BANK_QIF_SAMPLE = (
    "!Type:Bank\r\n"
    "D03/06/26\r\n"
    "T-388.43\r\n"
    "PPRLV Axa Banque Financement\r\n"
    "^\r\n"
).encode("utf-8")

OFX_SAMPLE_HEADER = b"OFXHEADER:100\r\nDATA:OFXSGML\r\n<OFX></OFX>\r\n"


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        yield db_session


def test_is_money_dialect_true_for_solde_initial_first_record():
    assert import_dispatch.is_money_dialect(MONEY_SAMPLE) is True


def test_is_money_dialect_false_for_bank_qif():
    assert import_dispatch.is_money_dialect(BANK_QIF_SAMPLE) is False


def test_analyze_import_routes_money_qif_to_money_importer(session):
    result = import_dispatch.analyze_import(session, 1, "money.qif", MONEY_SAMPLE)
    assert result["summary"]["total"] == 1


def test_analyze_import_routes_bank_qif_to_bank_importer(session):
    result = import_dispatch.analyze_import(session, 1, "releve.qif", BANK_QIF_SAMPLE)
    assert result["summary"] == {"total": 1, "new": 1, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 1, "transfers": 0}


def test_analyze_import_routes_ofx_to_bank_importer(session):
    result = import_dispatch.analyze_import(session, 1, "comptes.ofx", OFX_SAMPLE_HEADER)
    assert result["summary"] == {"total": 0, "new": 0, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 0, "transfers": 0}
    assert "ledger_balance" in result


def test_commit_import_routes_to_matching_importer_by_token(session):
    money_analysis = import_dispatch.analyze_import(session, 1, "money.qif", MONEY_SAMPLE)
    bank_analysis = import_dispatch.analyze_import(session, 1, "releve.qif", BANK_QIF_SAMPLE)

    import_dispatch.commit_import(session, money_analysis["token"])
    import_dispatch.commit_import(session, bank_analysis["token"])

    transactions = session.exec(select(Transaction).where(Transaction.account_id == 1)).all()
    assert len(transactions) == 2


def test_commit_import_calls_bank_committer_for_a_bank_qif_token(session, monkeypatch):
    # Both importers cache their uploads under the same cache folder with the
    # same ".qif" extension, so this must be routed by inspecting the cached
    # meta's "kind" key -- not by trying qif_money_import first and falling
    # back on FileNotFoundError, which would wrongly find bank_import's
    # meta+data files sitting in the same directory and "succeed" through
    # the wrong code path.
    bank_analysis = import_dispatch.analyze_import(session, 1, "releve.qif", BANK_QIF_SAMPLE)

    calls = []
    monkeypatch.setattr(
        bank_import,
        "commit_bank_import",
        lambda s, t, include=None, edits=None: calls.append(("bank", t)) or {"import_batch_id": 1, "summary": {}},
    )
    monkeypatch.setattr(
        qif_money_import,
        "commit_money_import",
        lambda s, t: calls.append(("money", t)) or {"import_batch_id": 1, "summary": {}},
    )

    import_dispatch.commit_import(session, bank_analysis["token"])

    assert calls == [("bank", bank_analysis["token"])]


def test_commit_import_calls_money_committer_for_a_money_qif_token(session, monkeypatch):
    money_analysis = import_dispatch.analyze_import(session, 1, "money.qif", MONEY_SAMPLE)

    calls = []
    monkeypatch.setattr(
        bank_import,
        "commit_bank_import",
        lambda s, t, include=None, edits=None: calls.append(("bank", t)) or {"import_batch_id": 1, "summary": {}},
    )
    monkeypatch.setattr(
        qif_money_import,
        "commit_money_import",
        lambda s, t: calls.append(("money", t)) or {"import_batch_id": 1, "summary": {}},
    )

    import_dispatch.commit_import(session, money_analysis["token"])

    assert calls == [("money", money_analysis["token"])]


def test_commit_import_with_unknown_token_raises_file_not_found(session):
    with pytest.raises(FileNotFoundError):
        import_dispatch.commit_import(session, "does-not-exist")


def test_commit_import_with_malformed_token_raises_file_not_found_without_filesystem_access(session):
    # A token containing ".." or "/" does not match ^[0-9a-f]{32}$ and must
    # be rejected by the regex check up front, before commit_import ever
    # builds a path from it and calls .exists()/.read_text() -- this is the
    # class of input Finding 1 flagged as a filesystem-probing surface.
    with pytest.raises(FileNotFoundError):
        import_dispatch.commit_import(session, "../../../etc/passwd")
