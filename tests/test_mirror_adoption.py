"""Bank import adopts the mirror of a transfer created by the app (I-034).

A mirror is the opposite operation created in the target account by "Creer l'operation en
face" (assign_transfer with create_mirror). When that account later receives its statement,
the bank line must take the mirror's place instead of arriving next to it.
"""

from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Transaction
from backend.services import bank_import
from backend.services.transfer_matcher import assign_transfer


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        db_session.add(Account(id=1, name="Boursorama", type="courant", opening_date=date(2026, 1, 1)))
        db_session.add(Account(id=2, name="Fortuneo", type="courant", opening_date=date(2026, 1, 1)))
        db_session.commit()
        yield db_session


def _qif(*records: tuple[str, str, str]) -> bytes:
    """A bank QIF made of (dd/mm/yyyy, amount, payee) records."""
    body = "".join(f"D{day}\r\nT{amount}\r\nP{payee}\r\n^\r\n" for day, amount, payee in records)
    return ("!Type:Bank\r\n" + body).encode("utf-8")


def _ofx(*records: tuple[str, str, str, str]) -> bytes:
    """A minimal OFX made of (yyyymmdd, amount, name, fitid) records."""
    body = "".join(
        f"<STMTTRN><TRNTYPE>OTHER<DTPOSTED>{day}<TRNAMT>{amount}<FITID>{fitid}<NAME>{name}</STMTTRN>"
        for day, amount, name, fitid in records
    )
    return (
        "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\n\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS>"
        f"<BANKTRANLIST>{body}</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
    ).encode("latin-1")


def _transfer_with_mirror(session: Session, day: date = date(2026, 12, 2)) -> tuple[Transaction, Transaction]:
    """A -201 Boursorama operation made a transfer to Fortuneo with its mirror created."""
    source = Transaction(account_id=1, date=day, amount=-201.0, payee="VIR SEPA DURAND", raw_payee="VIR SEPA DURAND")
    session.add(source)
    session.commit()
    session.refresh(source)
    result = assign_transfer(session, source.id, 2, create_mirror=True)
    assert result["state"] == "mirror_created"
    mirror = session.get(Transaction, result["linked_transaction_id"])
    return source, mirror


def test_preview_marks_the_line_that_matches_a_mirror(session):
    _, mirror = _transfer_with_mirror(session)

    analyzed = bank_import.analyze_bank_import(
        session, 2, "f.qif", _qif(("02/12/2026", "201.00", "VIR M DURAND GASPARD"))
    )

    line = analyzed["lines"][0]
    assert line["mirror_of"]["id"] == mirror.id
    assert line["is_probable_duplicate"] is False
    assert analyzed["summary"]["mirrors"] == 1
    assert analyzed["summary"]["new"] == 0


def test_commit_replaces_the_mirror_with_the_bank_line(session):
    source, mirror = _transfer_with_mirror(session)
    analyzed = bank_import.analyze_bank_import(
        session, 2, "f.qif", _qif(("03/12/2026", "201.00", "VIR M DURAND GASPARD"))
    )

    committed = bank_import.commit_bank_import(session, analyzed["token"])

    rows = session.exec(select(Transaction).where(Transaction.account_id == 2)).all()
    assert [row.id for row in rows] == [mirror.id]
    adopted = rows[0]
    assert adopted.payee == "VIR M DURAND GASPARD"
    assert adopted.raw_payee == "VIR M DURAND GASPARD"
    assert adopted.date == date(2026, 12, 3)
    assert adopted.dedup_hash is not None
    assert adopted.is_transfer is True
    assert adopted.linked_transaction_id == source.id
    # Not tied to the batch: undoing the import must not delete one side of the transfer.
    assert adopted.import_batch_id is None
    assert committed["summary"]["mirrors"] == 1
    assert committed["summary"]["new"] == 0


def test_adopted_mirror_is_an_exact_duplicate_at_the_next_import(session):
    _transfer_with_mirror(session)
    raw = _qif(("02/12/2026", "201.00", "VIR M DURAND GASPARD"))
    bank_import.commit_bank_import(session, bank_import.analyze_bank_import(session, 2, "f.qif", raw)["token"])

    again = bank_import.analyze_bank_import(session, 2, "f.qif", raw)

    assert again["lines"][0]["is_duplicate"] is True
    assert again["lines"][0]["mirror_of"] is None


def test_ofx_line_adopts_the_mirror_with_its_fitid(session):
    _, mirror = _transfer_with_mirror(session)
    analyzed = bank_import.analyze_bank_import(
        session, 2, "f.ofx", _ofx(("20261202", "201.00", "VIR M DURAND GASPARD", "FIT1"))
    )

    bank_import.commit_bank_import(session, analyzed["token"])

    session.refresh(mirror)
    assert mirror.external_id == "FIT1"
    assert mirror.payee == "VIR M DURAND GASPARD"


def test_included_line_is_imported_apart_and_mirror_kept(session):
    _, mirror = _transfer_with_mirror(session)
    analyzed = bank_import.analyze_bank_import(
        session, 2, "f.qif", _qif(("02/12/2026", "201.00", "VIR M DURAND GASPARD"))
    )

    committed = bank_import.commit_bank_import(session, analyzed["token"], include_lines=[0])

    rows = session.exec(select(Transaction).where(Transaction.account_id == 2)).all()
    assert len(rows) == 2
    session.refresh(mirror)
    assert mirror.payee == "Virement : Boursorama"
    assert committed["summary"]["new"] == 1
    assert committed["summary"]["mirrors"] == 0


def test_no_adoption_for_other_amount_far_date_or_imported_operation(session):
    _transfer_with_mirror(session)
    # An operation imported earlier, also a linked transfer: never a mirror.
    imported = bank_import.analyze_bank_import(session, 2, "f.qif", _qif(("20/11/2026", "50.00", "VIR X")))
    bank_import.commit_bank_import(session, imported["token"])

    analyzed = bank_import.analyze_bank_import(
        session,
        2,
        "f.qif",
        _qif(
            ("02/12/2026", "200.00", "VIR M DURAND GASPARD"),
            ("10/12/2026", "201.00", "VIR M DURAND GASPARD"),
            ("21/11/2026", "50.00", "VIR Y"),
        ),
    )

    assert [line["mirror_of"] for line in analyzed["lines"]] == [None, None, None]


def test_one_mirror_is_adopted_by_one_line_only_the_closest(session):
    _, mirror = _transfer_with_mirror(session)

    analyzed = bank_import.analyze_bank_import(
        session,
        2,
        "f.qif",
        _qif(
            ("04/12/2026", "201.00", "VIR A"),
            ("02/12/2026", "201.00", "VIR B"),
        ),
    )

    assert analyzed["lines"][0]["mirror_of"] is None
    assert analyzed["lines"][1]["mirror_of"]["id"] == mirror.id
    assert analyzed["summary"]["new"] == 1
