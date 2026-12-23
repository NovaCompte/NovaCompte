"""Probable duplicates at bank import: same operation with a payee truncated or reworded."""

from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Transaction
from backend.services import bank_import
from backend.services.dedup import payee_similarity


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        db_session.add(Account(id=1, name="Courant", type="courant", opening_date=date(2026, 1, 1)))
        db_session.commit()
        yield db_session


def _qif(*records: tuple[str, str, str]) -> bytes:
    """A bank QIF made of (dd/mm/yyyy, amount, payee) records."""
    body = "".join(f"D{day}\r\nT{amount}\r\nP{payee}\r\n^\r\n" for day, amount, payee in records)
    return ("!Type:Bank\r\n" + body).encode("utf-8")


def _existing(session: Session, day: date, amount: float, payee: str) -> Transaction:
    transaction = Transaction(account_id=1, date=day, amount=amount, payee=payee, raw_payee=payee)
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


@pytest.mark.parametrize(
    ("incoming", "existing"),
    [
        ("CARTE 01/11/26 LUMYS PHOTO CB*3793", "CARTE 01/11/26 LUMYS PHOTO CB*37"),
        ("VIR SEPA DURAND Gaspard", "VIR DURAND GASPARD TRANSITION"),
        ("VIR Compte commun", "VIR VIREMENT COMPTE COMMUN"),
        ("VIR SEPA CURIE CYRIL", "VIR SEPA M CURIE CYRIL"),
        ("PRLV SEPA PayPal Europe S.a.r.l. et Cie", "PRLV SEPA PayPal Europe S.a.r.l."),
        ("PRLV SEPA AXA ASSURANCES IARD MUTUELLE", "PRLV SEPA AXA ASSURANCES IARD MU"),
        ("PRLV SEPA AXA", "Prlv Sepa Axa | PRLV SEPA AXA"),
    ],
)
def test_reworded_or_truncated_payees_are_similar(incoming, existing):
    assert payee_similarity(incoming, existing) >= 0.75


@pytest.mark.parametrize(
    ("incoming", "existing"),
    [
        ("CARTE 02/11/26 BOULANGERIE CB*3793", "CARTE 02/11/26 PHARMACIE CB*3793"),
        ("VIR SEPA JEAN DUPONT", "VIR SEPA PAUL MARTIN"),
        ("VIR SEPA", "PRLV SEPA"),
    ],
)
def test_different_payees_are_not_similar(incoming, existing):
    assert payee_similarity(incoming, existing) < 0.75


def test_truncated_payee_is_flagged_probable_duplicate_and_not_counted_new(session):
    old = _existing(session, date(2026, 11, 2), -15.0, "CARTE 01/11/26 LUMYS PHOTO CB*37")

    analyzed = bank_import.analyze_bank_import(
        session, 1, "r.qif", _qif(("02/11/2026", "-15.00", "CARTE 01/11/26 LUMYS PHOTO CB*3793"))
    )

    line = analyzed["lines"][0]
    assert line["is_duplicate"] is False
    assert line["is_probable_duplicate"] is True
    assert line["duplicate_of"]["id"] == old.id
    assert analyzed["summary"]["new"] == 0
    assert analyzed["summary"]["probable_duplicates"] == 1


def test_probable_duplicate_requires_same_amount_and_close_date(session):
    _existing(session, date(2026, 11, 2), -15.0, "CARTE 01/11/26 LUMYS PHOTO CB*37")

    analyzed = bank_import.analyze_bank_import(
        session,
        1,
        "r.qif",
        _qif(
            ("02/11/2026", "-16.00", "CARTE 01/11/26 LUMYS PHOTO CB*3793"),
            ("10/11/2026", "-15.00", "CARTE 09/11/26 LUMYS PHOTO CB*3793"),
        ),
    )

    assert [line["is_probable_duplicate"] for line in analyzed["lines"]] == [False, False]
    assert analyzed["summary"]["new"] == 2


def test_one_existing_operation_absorbs_only_one_line(session):
    _existing(session, date(2026, 11, 9), -19.5, "CARTE 06/11/26 BREAK PADEL CLUB")

    analyzed = bank_import.analyze_bank_import(
        session,
        1,
        "r.qif",
        _qif(
            ("09/11/2026", "-19.50", "CARTE 06/11/26 BREAK PADEL CLUB CB*3793"),
            ("09/11/2026", "-19.50", "CARTE 06/11/26 BREAK PADEL CLUB CB*3793"),
        ),
    )

    assert sorted(line["is_probable_duplicate"] for line in analyzed["lines"]) == [False, True]
    assert analyzed["summary"]["new"] == 1


def test_commit_skips_probable_duplicates_unless_included(session):
    _existing(session, date(2026, 11, 2), -201.0, "VIR DURAND GASPARD TRANSITION")
    _existing(session, date(2026, 11, 2), -1340.0, "VIR VIREMENT COMPTE COMMUN")
    raw = _qif(
        ("02/11/2026", "-201.00", "VIR SEPA DURAND Gaspard"),
        ("02/11/2026", "-1340.00", "VIR Compte commun"),
        ("03/11/2026", "59.99", "AVOIR 02/11/26 Amazon.fr CB*3793"),
    )

    analyzed = bank_import.analyze_bank_import(session, 1, "r.qif", raw)
    assert analyzed["summary"]["probable_duplicates"] == 2
    committed = bank_import.commit_bank_import(session, analyzed["token"], include_lines=[1])

    assert committed["summary"]["new"] == 2
    assert committed["summary"]["probable_duplicates"] == 1
    payees = sorted(t.payee for t in session.exec(select(Transaction).where(Transaction.import_batch_id.is_not(None))))
    assert payees == ["AVOIR 02/11/26 Amazon.fr CB*3793", "VIR Compte commun"]


def test_exact_duplicate_operation_is_not_reused_as_probable_candidate(session):
    first = bank_import.analyze_bank_import(
        session, 1, "r.qif", _qif(("09/11/2026", "-100.00", "CARTE 08/11/26 BREAK PADEL CLUB CB*3793"))
    )
    bank_import.commit_bank_import(session, first["token"])

    second = bank_import.analyze_bank_import(
        session,
        1,
        "r.qif",
        _qif(
            ("09/11/2026", "-100.00", "CARTE 08/11/26 BREAK PADEL CLUB CB*3793"),
            ("09/11/2026", "-100.00", "CARTE 08/11/26 BREAK PADEL CLUB"),
        ),
    )

    assert [line["is_duplicate"] for line in second["lines"]] == [True, False]
    assert second["lines"][1]["is_probable_duplicate"] is False
