import asyncio
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, select

import backend.database as db_module
from backend.mcp.server import mcp_server
from backend.mcp.tools import TOOL_KINDS
from backend.models import Account, Transaction
from backend.services import bank_import, qif_money_import

BANK_QIF = (
    "!Type:Bank\r\n"
    "D03/06/26\r\n"
    "T-388.43\r\n"
    "PPRLV Axa Banque Financement\r\n"
    "^\r\n"
    "D02/06/26\r\n"
    "T400.00\r\n"
    "PVIR M DUPONT\r\n"
    "^\r\n"
).encode("utf-8")

OFX = (
    "OFXHEADER:100\r\n"
    "DATA:OFXSGML\r\n"
    "VERSION:102\r\n"
    "SECURITY:NONE\r\n"
    "ENCODING:USASCII\r\n"
    "CHARSET:1252\r\n"
    "COMPRESSION:NONE\r\n"
    "OLDFILEUID:NONE\r\n"
    "NEWFILEUID:NONE\r\n"
    "\r\n"
    "<OFX>\r\n"
    "<BANKMSGSRSV1>\r\n"
    "<STMTTRNRS>\r\n"
    "<STMTRS>\r\n"
    "<CURDEF>EUR\r\n"
    "<BANKACCTFROM>\r\n"
    "<BANKID>00000\r\n"
    "<ACCTID>00000000001\r\n"
    "</BANKACCTFROM>\r\n"
    "<BANKTRANLIST>\r\n"
    "<STMTTRN>\r\n"
    "<TRNTYPE>CREDIT\r\n"
    "<DTPOSTED>20230711\r\n"
    "<TRNAMT>10.00\r\n"
    "<FITID>FIT000001\r\n"
    "<NAME>VIR NETFLIX\r\n"
    "</STMTTRN>\r\n"
    "</BANKTRANLIST>\r\n"
    "<LEDGERBAL>\r\n"
    "<BALAMT>1250.75\r\n"
    "<DTASOF>20260707000000\r\n"
    "</LEDGERBAL>\r\n"
    "</STMTRS>\r\n"
    "</STMTTRNRS>\r\n"
    "</BANKMSGSRSV1>\r\n"
    "</OFX>\r\n"
).encode("cp1252")


@pytest.fixture
def cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cache = tmp_path / "import_cache"
    imports = tmp_path / "imports"
    for module in (bank_import, qif_money_import):
        monkeypatch.setattr(module, "cache_dir", lambda: cache)
        monkeypatch.setattr(module, "imports_dir", lambda: imports)
    return cache


@pytest.fixture
def db(cache_dir):
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        yield session


@pytest.fixture
def account(db) -> Account:
    account = Account(name="Courant", type="courant", opening_date=date(2026, 1, 1))
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def call(name: str, arguments: dict | None = None):
    from mcp import Client

    async def run():
        async with Client(mcp_server) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def ok(name: str, arguments: dict | None = None):
    result = call(name, arguments)
    assert not result.is_error, result.content
    return result.structured_content


def fails(name: str, arguments: dict | None = None) -> str:
    result = call(name, arguments)
    assert result.is_error
    return " ".join(getattr(block, "text", "") for block in result.content)


def cache_is_empty(cache_dir: Path) -> bool:
    return not cache_dir.exists() or not any(cache_dir.iterdir())


def write(tmp_path: Path, name: str, content: bytes) -> Path:
    path = tmp_path / "incoming" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_import_tools_kinds():
    assert TOOL_KINDS["import_analyze"] == "lecture"
    assert TOOL_KINDS["import_commit"] == "écriture"
    listed = {tool.name for tool in asyncio.run(mcp_server.list_tools())}
    assert {"import_analyze", "import_commit"} <= listed


def test_import_analyze_description_demands_explicit_consent():
    listed = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}
    assert "accord explicite" in listed["import_analyze"].description
    assert "import_commit" in listed["import_analyze"].description
    assert "accord explicite" in listed["import_commit"].description


def test_import_analyze_then_commit_roundtrip(db, account, tmp_path, cache_dir):
    path = write(tmp_path, "releve.qif", BANK_QIF)

    analysis = ok("import_analyze", {"file_path": str(path), "account_id": account.id})

    assert analysis["format"] == "qif"
    assert analysis["filename"] == "releve.qif"
    assert analysis["summary"]["total"] == 2
    assert analysis["summary"]["new"] == 2
    assert len(analysis["sample"]) == 2
    assert "lines" not in analysis
    assert db.exec(select(Transaction)).all() == []

    committed = ok("import_commit", {"token": analysis["token"]})

    assert committed["summary"]["new"] == 2
    db.expire_all()
    assert len(db.exec(select(Transaction)).all()) == 2
    assert path.exists()  # the user's file is left in place


def test_import_analyze_ofx_reports_ledger_balance(db, account, tmp_path):
    path = write(tmp_path, "comptes.OFX", OFX)

    analysis = ok("import_analyze", {"file_path": str(path), "account_id": account.id})

    assert analysis["format"] == "ofx"
    assert analysis["ledger_balance"] == 1250.75
    assert analysis["ledger_balance_date"] == "2026-07-07"


def test_import_analyze_sample_is_capped_at_20_lines(db, account, tmp_path):
    records = "".join(
        f"D{day:02d}/06/26\r\nT-{day}.00\r\nPMAGASIN {day}\r\n^\r\n" for day in range(1, 26)
    )
    path = write(tmp_path, "long.qif", ("!Type:Bank\r\n" + records).encode("utf-8"))

    analysis = ok("import_analyze", {"file_path": str(path), "account_id": account.id})

    assert analysis["summary"]["total"] == 25
    assert len(analysis["sample"]) == 20


def test_import_analyze_rejects_missing_file(db, account, tmp_path, cache_dir):
    message = fails(
        "import_analyze",
        {"file_path": str(tmp_path / "absent.qif"), "account_id": account.id},
    )
    assert "introuvable" in message
    assert cache_is_empty(cache_dir)


def test_import_analyze_rejects_directory(db, account, tmp_path, cache_dir):
    folder = tmp_path / "dossier.qif"
    folder.mkdir()
    message = fails("import_analyze", {"file_path": str(folder), "account_id": account.id})
    assert "dossier" in message.lower() or "fichier" in message.lower()
    assert cache_is_empty(cache_dir)


def test_import_analyze_rejects_wrong_extension(db, account, tmp_path, cache_dir):
    path = write(tmp_path, "export.pdf", BANK_QIF)
    message = fails("import_analyze", {"file_path": str(path), "account_id": account.id})
    assert ".qif" in message and ".ofx" in message and ".csv" in message
    assert cache_is_empty(cache_dir)


CSV = "Date;Libelle;Detail;Montant\n14/06/2026;CB;CAFE DES ARTS;3,00\n15/06/2026;CB;LIBRAIRIE;4,00\n".encode()


def test_import_analyze_reads_a_csv_and_takes_corrected_columns(db, account, tmp_path):
    path = write(tmp_path, "carte.csv", CSV)
    first = ok("import_analyze", {"file_path": str(path), "account_id": account.id})
    assert first["format"] == "csv" and first["csv"]["mapping"]["amount"] == 3
    assert [column["name"] for column in first["csv"]["columns"]] == ["Date", "Libelle", "Detail", "Montant"]

    mapping = {"date": 0, "label": 2, "amount": 3, "invert": True}
    second = ok("import_analyze", {"file_path": str(path), "account_id": account.id, "csv_mapping": mapping})
    assert second["csv"]["origin"] == "chosen" and second["sample"][0]["amount"] == -3
    ok("import_commit", {"token": second["token"]})
    assert [t.payee for t in db.exec(select(Transaction)).all()] == ["CAFE DES ARTS", "LIBRAIRIE"]


def test_import_analyze_refuses_columns_that_make_no_sense(db, account, tmp_path):
    path = write(tmp_path, "carte.csv", CSV)
    fails("import_analyze", {"file_path": str(path), "account_id": account.id, "csv_mapping": {"date": 0, "label": 1}})


def test_import_analyze_rejects_over_10mb(db, account, tmp_path, cache_dir):
    path = write(tmp_path, "gros.qif", b"x" * (10 * 1024 * 1024 + 1))
    message = fails("import_analyze", {"file_path": str(path), "account_id": account.id})
    assert "10 Mo" in message
    assert cache_is_empty(cache_dir)


def test_import_analyze_accepts_exactly_10mb_limit_boundary(db, account, tmp_path, cache_dir):
    padding = b"\r\n" * ((10 * 1024 * 1024 - len(BANK_QIF)) // 2)
    path = write(tmp_path, "limite.qif", BANK_QIF + padding)
    assert path.stat().st_size <= 10 * 1024 * 1024
    ok("import_analyze", {"file_path": str(path), "account_id": account.id})


def test_import_analyze_rejects_unknown_account(db, tmp_path, cache_dir):
    path = write(tmp_path, "releve.qif", BANK_QIF)
    message = fails("import_analyze", {"file_path": str(path), "account_id": 9999})
    assert "Compte introuvable" in message
    assert cache_is_empty(cache_dir)


def test_import_commit_unknown_token(db):
    message = fails("import_commit", {"token": "0" * 32})
    assert "Jeton d'import inconnu" in message
    assert "Jeton d'import inconnu" in fails("import_commit", {"token": "../../etc"})


def test_import_commit_twice_fails_the_second_time(db, account, tmp_path):
    path = write(tmp_path, "releve.qif", BANK_QIF)
    token = ok("import_analyze", {"file_path": str(path), "account_id": account.id})["token"]

    ok("import_commit", {"token": token})

    assert "Jeton d'import inconnu" in fails("import_commit", {"token": token})


def test_import_commit_creates_backup(db, account, tmp_path):
    db_module.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not db_module.DB_PATH.exists():
        db_module.DB_PATH.write_bytes(b"")
    path = write(tmp_path, "releve.qif", BANK_QIF)
    token = ok("import_analyze", {"file_path": str(path), "account_id": account.id})["token"]

    ok("import_commit", {"token": token})

    assert list(db_module.BACKUPS_DIR.glob("newmoney_*.db"))


def test_import_commit_applies_edits(db, account, tmp_path):
    path = write(tmp_path, "releve.qif", BANK_QIF)
    analysis = ok("import_analyze", {"file_path": str(path), "account_id": account.id})

    ok("import_commit", {"token": analysis["token"], "edits": [{"position": 0, "memo": "note de Claude"}]})

    db.expire_all()
    memos = [t.memo for t in db.exec(select(Transaction)).all()]
    assert memos.count("note de Claude") == 1
