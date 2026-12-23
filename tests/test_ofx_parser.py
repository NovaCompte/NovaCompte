from datetime import date

from backend.services.ofx_parser import is_ofx, parse_ofx, parse_ofx_date

SAMPLE_OFX = (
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
    "<SIGNONMSGSRSV1>\r\n"
    "<SONRS>\r\n"
    "<STATUS>\r\n"
    "<CODE>0\r\n"
    "<SEVERITY>INFO\r\n"
    "</STATUS>\r\n"
    "<DTSERVER>20260711000000\r\n"
    "<LANGUAGE>FRA\r\n"
    "</SONRS>\r\n"
    "</SIGNONMSGSRSV1>\r\n"
    "<BANKMSGSRSV1>\r\n"
    "<STMTTRNRS>\r\n"
    "<TRNUID>20260711000000\r\n"
    "<STATUS>\r\n"
    "<CODE>0\r\n"
    "<SEVERITY>INFO\r\n"
    "</STATUS>\r\n"
    "<STMTRS>\r\n"
    "<CURDEF>EUR\r\n"
    "<BANKACCTFROM>\r\n"
    "<BANKID>00000\r\n"
    "<BRANCHID>00000\r\n"
    "<ACCTID>00000000001\r\n"
    "<ACCTTYPE>CHECKING\r\n"
    "</BANKACCTFROM>\r\n"
    "<BANKTRANLIST>\r\n"
    "<DTSTART>20230711000000\r\n"
    "<DTEND>20260707000000\r\n"
    "<STMTTRN>\r\n"
    "<TRNTYPE>CREDIT\r\n"
    "<DTPOSTED>20230711\r\n"
    "<DTUSER>20230711\r\n"
    "<TRNAMT>10.00\r\n"
    "<FITID>FIT000001\r\n"
    "<NAME>VIR M.OU MME EXEMPLE ABONNEMENT\r\n"
    "</STMTTRN>\r\n"
    "<STMTTRN>\r\n"
    "<TRNTYPE>DEBIT\r\n"
    "<DTPOSTED>20230717\r\n"
    "<DTUSER>20230717\r\n"
    "<TRNAMT>-48.98\r\n"
    "<FITID>FIT000002\r\n"
    "<NAME>CARTE 0000 PAIE BRICOLAGE EXEMPLE\r\n"
    "</STMTTRN>\r\n"
    "</BANKTRANLIST>\r\n"
    "<LEDGERBAL>\r\n"
    "<BALAMT>1250.75\r\n"
    "<DTASOF>20260707000000\r\n"
    "</LEDGERBAL>\r\n"
    "<AVAILBAL>\r\n"
    "<BALAMT>0.00\r\n"
    "<DTASOF>20260707000000\r\n"
    "</AVAILBAL>\r\n"
    "</STMTRS>\r\n"
    "</STMTTRNRS>\r\n"
    "</BANKMSGSRSV1>\r\n"
    "</OFX>\r\n"
)


def test_is_ofx_detects_ofx_header():
    assert is_ofx(SAMPLE_OFX.encode("cp1252")) is True


def test_is_ofx_rejects_qif_content():
    assert is_ofx(b"!Type:Bank\r\nD03/06/26\r\nT-1.00\r\nPTest\r\n^\r\n") is False


def test_parse_ofx_date_handles_date_only():
    assert parse_ofx_date("20230711") == date(2023, 7, 11)


def test_parse_ofx_date_handles_datetime_with_time_suffix():
    assert parse_ofx_date("20260707000000") == date(2026, 7, 7)


def test_parse_ofx_extracts_account_identifiers():
    data = parse_ofx(SAMPLE_OFX)
    assert data["bank_id"] == "00000"
    assert data["account_id"] == "00000000001"


def test_parse_ofx_extracts_ledger_balance():
    data = parse_ofx(SAMPLE_OFX)
    assert data["ledger_balance"] == 1250.75
    assert data["ledger_balance_date"] == date(2026, 7, 7)


def test_parse_ofx_extracts_transactions_in_order():
    data = parse_ofx(SAMPLE_OFX)
    assert len(data["transactions"]) == 2

    first, second = data["transactions"]
    assert first["trntype"] == "CREDIT"
    assert first["date"] == date(2023, 7, 11)
    assert first["amount"] == 10.00
    assert first["fitid"] == "FIT000001"
    assert first["name"] == "VIR M.OU MME EXEMPLE ABONNEMENT"

    assert second["trntype"] == "DEBIT"
    assert second["amount"] == -48.98
    assert second["fitid"] == "FIT000002"


def _one_transaction(body_lines: str) -> dict:
    text = ("OFXHEADER:100\r\n\r\n<OFX><BANKTRANLIST>\r\n<STMTTRN>\r\n<TRNTYPE>DEBIT\r\n<DTPOSTED>20261209\r\n"
            "<TRNAMT>-10.00\r\n<FITID>A1\r\n<NAME>PRLV SEPA X\r\n" + body_lines + "</STMTTRN>\r\n</BANKTRANLIST></OFX>")
    return parse_ofx(text)["transactions"][0]


def test_memo_is_read_when_present():
    assert _one_transaction("<MEMO>Loyer janvier\r\n")["memo"] == "Loyer janvier"


def test_memo_absent_or_empty_is_none():
    assert _one_transaction("")["memo"] is None
    assert _one_transaction("<MEMO>   \r\n")["memo"] is None
