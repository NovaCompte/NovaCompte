"""Real-life variety of the bank files fed to the import: encodings, OFX flavours, QIF sections.

Each test is a file a bank or an exporter can produce, and checks that it is either read right
or refused with a message: never read wrong, never emptied without a word.
"""

import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend import database
from backend.database import get_db_session
from backend.main import app
from backend.models import Account, ImportBatch, Transaction
from backend.services import bank_import, dedup, import_dispatch, ofx_parser, qif_money_import, qif_parser
from backend.services.errors import ValidationError

_HEADER = "OFXHEADER:100\r\nENCODING:USASCII\r\nCHARSET:1252\r\n\r\n"
_COFFEE = "D01/06/2026\nT-1.50\nPCAFE\n^\n"


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A file database with one account (id 1); import folders under tmp_path."""
    db_engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(db_engine)
    for module in (bank_import, qif_money_import):
        monkeypatch.setattr(module, "cache_dir", lambda: tmp_path / "import_cache")
        monkeypatch.setattr(module, "imports_dir", lambda: tmp_path / "imports")
    with Session(db_engine) as setup:
        setup.add(Account(id=1, name="Courant", type="courant", opening_date=date(2020, 1, 1)))
        setup.commit()
    return db_engine


@pytest.fixture
def session(engine):
    """A session on the test database."""
    with Session(engine) as db_session:
        yield db_session


def _trn(amount="-1.50", fitid="A", name="CAFE", day="20260101", memo=None) -> str:
    """One STMTTRN block; a None field is left out of the block."""
    fields = {"DTPOSTED": day, "TRNAMT": amount, "FITID": fitid, "NAME": name, "MEMO": memo}
    body = "".join(f"<{tag}>{value}\r\n" for tag, value in fields.items() if value is not None)
    return f"<STMTTRN>\r\n{body}</STMTTRN>\r\n"


def _ofx(body: str, header: str = _HEADER, account: str = "1") -> str:
    """An OFX text holding one statement."""
    return f"{header}<OFX><STMTTRS><BANKACCTFROM><ACCTID>{account}</BANKACCTFROM>{body}</STMTTRS></OFX>"


def _qif(*records: str) -> bytes:
    """A bank QIF file."""
    return ("!Type:Bank\n" + "".join(records)).encode("utf-8")


def _analyze(session, raw: bytes) -> list[dict]:
    """Preview lines of a file for account 1."""
    return import_dispatch.analyze_import(session, 1, "releve.dat", raw)["lines"]


def _import(session, raw: bytes) -> dict:
    """Analyze then commit a file into account 1; return the commit summary."""
    analyzed = import_dispatch.analyze_import(session, 1, "releve.dat", raw)
    return bank_import.commit_bank_import(session, analyzed["token"])["summary"]


@pytest.mark.parametrize(
    "raw",
    [
        _ofx(_trn(name="ÁVILA Péage"), "OFXHEADER:100\r\nENCODING:UTF-8\r\n\r\n").encode("utf-8"),
        _ofx(_trn(name="ÁVILA Péage")).encode("cp1252"),
        b"\xef\xbb\xbf" + _ofx(_trn(name="ÁVILA Péage")).encode("utf-8"),
        b'<?xml version="1.0" encoding="UTF-8"?>\r\n<?OFX OFXHEADER="200" VERSION="211"?>\r\n'
        + _ofx(_trn(name="ÁVILA Péage"), "").encode("utf-8"),
    ],
    ids=["utf-8", "cp1252", "utf-8 with BOM", "XML OFX 2"],
)
def test_ofx_is_read_whatever_its_encoding_or_flavour(session, raw):
    assert [(line["payee"], line["amount"]) for line in _analyze(session, raw)] == [("ÁVILA Péage", -1.5)]


@pytest.mark.parametrize(
    "written, amount", [("-12,50", -12.5), ("-1 234,56", -1234.56), ("+1.234,56", 1234.56), ("-1,234.56", -1234.56)]
)
def test_ofx_amount_with_a_decimal_comma_or_grouping(session, written, amount):
    assert _analyze(session, _ofx(_trn(amount=written)).encode("cp1252"))[0]["amount"] == amount


def test_ofx_entities_are_decoded_in_payee_and_memo(session):
    line = _analyze(session, _ofx(_trn(name="M&amp;S &lt;LYON&gt;", memo="A &amp; B")).encode("cp1252"))[0]

    assert (line["payee"], line["memo"]) == ("M&S <LYON>", "A & B")


def test_ofx_line_without_a_name_is_labelled_by_its_memo(session):
    _import(session, _ofx(_trn(name=None, memo="PRLV EDF")).encode("cp1252"))

    operation = session.exec(select(Transaction)).one()
    assert (operation.payee, operation.memo) == ("PRLV EDF", None)


def test_ofx_empty_fitid_does_not_make_the_next_lines_duplicates(session):
    _import(session, _ofx(_trn(fitid="", name="LOYER", amount="-500")).encode("cp1252"))

    summary = _import(session, _ofx(_trn(fitid="", name="EDF", amount="-60", day="20260301")).encode("cp1252"))

    assert (summary["new"], summary["duplicates"]) == (1, 0)


def test_ofx_without_fitid_is_not_imported_twice_even_without_a_comparable_payee(session):
    raw = _ofx(_trn(fitid=None, name="VIR 12345")).encode("cp1252")
    _import(session, raw)

    assert _import(session, raw)["new"] == 0


@pytest.mark.parametrize("balance", ["<BALAMT>\r\n<DTASOF>20260101", "<BALAMT>12,30\r\n<DTASOF>"])
def test_ofx_unreadable_balance_does_not_refuse_the_operations(session, balance):
    raw = _ofx(_trn() + f"<LEDGERBAL>{balance}\r\n</LEDGERBAL>").encode("cp1252")

    assert len(_analyze(session, raw)) == 1


def test_ofx_with_two_accounts_is_refused_instead_of_mixed_into_one(session):
    second = "<STMTTRS><BANKACCTFROM><ACCTID>2</BANKACCTFROM>" + _trn(fitid="B") + "</STMTTRS>"
    raw = _ofx(_trn()).replace("</OFX>", second + "</OFX>").encode("cp1252")

    with pytest.raises(ValidationError, match="plusieurs comptes"):
        _analyze(session, raw)


def test_ofx_operation_without_a_date_is_refused_with_a_message(session):
    with pytest.raises(ValidationError, match="sans date ou sans montant"):
        _analyze(session, _ofx(_trn(day=None)).encode("cp1252"))


@pytest.mark.parametrize("raw", [b"a;b;c\n1;2;3\n", b"<html><body>Erreur</body></html>"], ids=["csv", "html"])
def test_a_file_that_is_neither_ofx_nor_qif_is_refused_instead_of_previewed_empty(session, raw):
    with pytest.raises(ValidationError, match="OFX, QIF ou CSV"):
        _analyze(session, raw)


def test_qif_last_operation_without_its_closing_mark_is_not_lost(session):
    lines = _analyze(session, _qif(_COFFEE, "D02/06/2026\nT-7\nPBOULANGERIE\n"))

    assert [line["payee"] for line in lines] == ["CAFE", "BOULANGERIE"]


def test_qif_with_bom_and_no_header_keeps_its_first_date(session):
    assert _analyze(session, b"\xef\xbb\xbf" + _COFFEE.encode("utf-8"))[0]["date"] == "2026-06-01"


def test_qif_account_and_category_blocks_are_not_read_as_operations(session):
    raw = (
        "!Type:Cat\nNAlimentation\nDCourses du foyer\nE\n^\n"
        "!Account\nNCourant\nTBank\n^\n!Type:Bank\n" + _COFFEE
    ).encode("utf-8")

    assert [line["payee"] for line in _analyze(session, raw)] == ["CAFE"]


def test_qif_with_two_accounts_is_refused_instead_of_mixed_into_one(session):
    raw = "".join(f"!Account\nN{name}\nTBank\n^\n!Type:Bank\n{_COFFEE}" for name in ("Courant", "Livret")).encode()

    with pytest.raises(ValidationError, match="plusieurs comptes"):
        _analyze(session, raw)


def test_qif_securities_file_is_refused(session):
    with pytest.raises(ValidationError, match="titres"):
        _analyze(session, b"!Type:Invst\nD01/06/2026\nNBuy\nYAIR LIQUIDE\nT-100\n^\n")


def test_qif_operation_without_amount_is_refused_with_a_message(session):
    with pytest.raises(ValidationError, match="sans date ou sans montant"):
        _analyze(session, _qif("D01/06/2026\nPCAFE\n^\n"))


def test_second_identical_operation_of_an_overlapping_statement_is_imported(session):
    _import(session, _qif(_COFFEE))

    summary = _import(session, _qif(_COFFEE, _COFFEE))

    assert (summary["new"], summary["duplicates"]) == (1, 1)
    assert len(session.exec(select(Transaction)).all()) == 2
    assert _import(session, _qif(_COFFEE, _COFFEE))["new"] == 0


def test_second_identical_operation_of_a_money_export_is_imported(session):
    opening = "D01/01/2026\nT0.00\nPSolde initial\n^\n"
    for records, expected in ((_COFFEE, 1), (_COFFEE * 2, 1)):
        analyzed = import_dispatch.analyze_import(session, 1, "money.qif", _qif(opening, records))
        assert qif_money_import.commit_money_import(session, analyzed["token"])["summary"]["new"] == expected


def test_import_stays_done_when_the_file_cannot_be_archived(session, monkeypatch):
    def refuse(data, folder, filename):
        raise PermissionError("held by a sync client")

    monkeypatch.setattr(bank_import, "_write_copy", refuse)

    assert _import(session, _qif(_COFFEE))["new"] == 1
    assert len(session.exec(select(ImportBatch)).all()) == 1


def test_a_very_long_file_name_is_shortened_for_the_archive(session, tmp_path):
    analyzed = import_dispatch.analyze_import(session, 1, "r" * 300 + ".qif", _qif(_COFFEE))

    bank_import.commit_bank_import(session, analyzed["token"])

    (archived,) = (tmp_path / "imports").iterdir()
    assert len(archived.name) <= 150 and archived.name.endswith(".qif.enc")


def test_analyzing_a_file_for_an_unknown_account_is_404(engine):
    def override():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override
    try:
        answer = TestClient(app).post(
            "/imports/analyze", data={"account_id": "999"}, files={"file": ("a.qif", _qif(_COFFEE))}
        )
    finally:
        app.dependency_overrides.clear()

    assert answer.status_code == 404


def test_probable_duplicates_of_a_long_history_are_found_quickly(session):
    """A full history read again: the comparison must not be every line against every operation."""
    start = date(2015, 1, 1)
    for i in range(10000):
        session.add(Transaction(account_id=1, date=start + timedelta(days=i // 3), amount=-(i % 500) - 0.5,
                                raw_payee="CARTE BOULANGERIE", payee="p", dedup_hash=str(i)))
    session.commit()
    lines = [
        {"date": (start + timedelta(days=i // 3)).isoformat(), "amount": -(i % 500) - 0.5, "payee": "BOULANGERIE",
         "is_duplicate": False, "dedup_hash": None, "external_id": None}
        for i in range(3000)
    ]
    began = time.perf_counter()
    dedup.find_probable_duplicates(session, 1, lines)
    elapsed = time.perf_counter() - began

    assert sum(line["is_probable_duplicate"] for line in lines) == 3000
    # Around 0.3 s; comparing every pair takes more than 5 s.
    assert elapsed < 3


def test_two_commits_of_the_same_analysis_write_it_once(engine, session, monkeypatch, tmp_path):
    """A retried or doubled request (MCP retry, two tabs) must not import the file twice."""
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "absent.db")
    token = import_dispatch.analyze_import(session, 1, "releve.qif", _qif(_COFFEE))["token"]
    both_built = threading.Barrier(2)
    build = bank_import._build_qif_bank_lines

    def build_then_wait(*args):
        lines = build(*args)
        try:
            both_built.wait(2)
        except threading.BrokenBarrierError:
            pass
        return lines

    monkeypatch.setattr(bank_import, "_build_qif_bank_lines", build_then_wait)
    refused = []

    def commit():
        with Session(engine) as own:
            try:
                import_dispatch.commit_import(own, token)
            except FileNotFoundError:
                refused.append(True)

    threads = [threading.Thread(target=commit) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(session.exec(select(Transaction)).all()) == 1
    assert refused == [True]


@pytest.mark.parametrize("raw", ["inf", "-Infinity", "nan", "1e400", "99999999999999999"])
def test_an_amount_no_account_can_hold_is_refused_by_both_readers(raw):
    """One infinite amount makes every balance infinite, which no screen can encode (HTTP 500)."""
    with pytest.raises(ValueError, match="Montant illisible"):
        qif_parser.parse_qif_amount(raw)
    with pytest.raises(ValueError, match="Montant illisible"):
        ofx_parser._parse_amount(raw)
