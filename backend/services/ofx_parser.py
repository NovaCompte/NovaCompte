"""Minimal OFX (SGML) reader: account ids, ledger balance and statement transactions.

Tags are read with regular expressions rather than a full SGML parser, because bank
OFX files often omit closing tags.
"""

import html
import re
from datetime import date
from typing import Optional

from backend.services.locale_detect import BankFileError
from backend.services.qif_parser import parse_qif_amount

_TRANSACTION_PATTERN = re.compile(r"<STMTTRN>(.*?)</STMTTRN>", re.DOTALL)
_LEDGERBAL_PATTERN = re.compile(r"<LEDGERBAL>(.*?)</LEDGERBAL>", re.DOTALL)
_ACCOUNT_PATTERN = re.compile(r"<(BANKACCTFROM|CCACCTFROM)>(.*?)</\1>", re.DOTALL)
# Only the entities an OFX writer produces, always closed by ";": html.unescape on the whole value
# would also rewrite a label such as "M&COPY" (it reads "&copy" without its semicolon).
_ENTITY_PATTERN = re.compile(r"&(?:amp|lt|gt|quot|apos|nbsp|#\d{1,6}|#x[0-9a-fA-F]{1,5});")
_UTF8_BOM = b"\xef\xbb\xbf"


def is_ofx(raw_bytes: bytes) -> bool:
    """Tell whether the bytes are an OFX file, SGML (OFX 1) or XML (OFX 2), with or without a BOM.

    OFX 1 starts with OFXHEADER; OFX 2 is an XML document holding an <?OFX ...?> instruction
    or an <OFX> root near its start.
    """
    head = raw_bytes[:2048].removeprefix(_UTF8_BOM).lstrip()
    if head.startswith((b"OFXHEADER", b"<OFX>", b"<?OFX")):
        return True
    return head.startswith(b"<?xml") and (b"<?OFX" in head or b"<OFX>" in head)


def decode_ofx(raw_bytes: bytes) -> tuple[str, str]:
    """Text of an OFX file and the encoding used: UTF-8 when the bytes are valid UTF-8, else cp1252.

    The declared CHARSET is not trusted: banks announce 1252 over UTF-8 content. A pure ASCII
    file is reported as cp1252, the usual OFX charset. A byte cp1252 does not define becomes
    a replacement character rather than refusing the whole statement.
    """
    if not raw_bytes.isascii():
        try:
            return raw_bytes.decode("utf-8-sig"), "utf-8"
        except UnicodeDecodeError:
            pass
    return raw_bytes.decode("cp1252", errors="replace"), "cp1252"


def parse_ofx_date(raw: str) -> date:
    """Parse the YYYYMMDD prefix of an OFX date; time and timezone suffixes are ignored."""
    digits = raw[:8]
    return date(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))


def _extract_tag(text: str, tag: str) -> Optional[str]:
    """Return the stripped value of the first <tag> in text, or None when the tag is absent."""
    match = re.search(rf"<{tag}>([^\r\n<]*)", text)
    return match.group(1).strip() if match else None


def _extract_text(body: str, tag: str) -> Optional[str]:
    """Value of a free-text <tag> with its entities decoded, or None when absent or empty."""
    value = _extract_tag(body, tag)
    if not value:
        return None
    return _ENTITY_PATTERN.sub(lambda match: html.unescape(match.group(0)), value).strip() or None


def _parse_amount(raw: str) -> float:
    """Read an OFX amount: the specification allows a decimal comma, French banks use it.

    A lone comma is always the decimal separator here (OFX has no thousands separator); a value
    that does carry grouping is read with the rules of parse_qif_amount.
    """
    compact = re.sub(r"\s", "", raw)
    if compact.count(",") == 1 and "." not in compact:
        compact = compact.replace(",", ".")
    return parse_qif_amount(compact)


def parse_ofx(text: str) -> dict:
    """Parse OFX text into a dict.

    Keys: bank_id, account_id, ledger_balance, ledger_balance_date, and transactions
    (a list of dicts with trntype, date, amount, fitid, name, memo). memo is None when the
    line has no MEMO or an empty one, fitid is None when absent or empty (an empty one would
    make every other line without id look like the same operation). A line without NAME is
    labelled by its memo. An unreadable ledger balance is left out, not fatal.

    Raises BankFileError for a file holding several accounts (their operations would all go
    into the one account chosen) or an operation without date or amount.
    """
    accounts = {
        (_extract_tag(block, "BANKID"), _extract_tag(block, "ACCTID"))
        for _tag, block in _ACCOUNT_PATTERN.findall(text)
    }
    if len(accounts) > 1:
        raise BankFileError(
            "ce fichier contient plusieurs comptes : téléchargez un fichier par compte."
        )
    bank_id = _extract_tag(text, "BANKID")
    account_id = _extract_tag(text, "ACCTID")

    ledger_balance: Optional[float] = None
    ledger_balance_date: Optional[date] = None
    ledger_match = _LEDGERBAL_PATTERN.search(text)
    if ledger_match:
        balamt = _extract_tag(ledger_match.group(1), "BALAMT")
        dtasof = _extract_tag(ledger_match.group(1), "DTASOF")
        try:
            if balamt:
                ledger_balance = _parse_amount(balamt)
            if dtasof:
                ledger_balance_date = parse_ofx_date(dtasof)
        except ValueError:
            ledger_balance = ledger_balance_date = None

    transactions = []
    for match in _TRANSACTION_PATTERN.finditer(text):
        body = match.group(1)
        dtposted = _extract_tag(body, "DTPOSTED")
        trnamt = _extract_tag(body, "TRNAMT")
        if not dtposted or not trnamt:
            raise BankFileError("une opération du fichier est sans date ou sans montant.")
        name = _extract_text(body, "NAME")
        memo = _extract_text(body, "MEMO")
        if name is None:
            name, memo = memo or "", None
        transactions.append(
            {
                "trntype": _extract_tag(body, "TRNTYPE"),
                "date": parse_ofx_date(dtposted),
                "amount": _parse_amount(trnamt),
                "fitid": _extract_tag(body, "FITID") or None,
                "name": name,
                "memo": memo,
            }
        )

    return {
        "bank_id": bank_id,
        "account_id": account_id,
        "ledger_balance": ledger_balance,
        "ledger_balance_date": ledger_balance_date,
        "transactions": transactions,
    }
