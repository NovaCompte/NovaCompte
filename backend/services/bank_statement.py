"""Turn Enable Banking transactions and balances into an in-memory OFX file.

The file is then previewed and committed by the regular import, exactly like an
uploaded OFX file. This module is pure: no database, no network.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from backend.services.dedup import (
    PROBABLE_DUPLICATE_MIN_SCORE,
    payee_similarity,
)

# When True the bank's entry_reference is used as FITID (when unique in the response).
# Switch to False only if references turn out unstable between two reads: the computed
# id then replaces entry_reference for every line.
USE_BANK_REFERENCE = True

_NO_LABEL = "(sans libellé)"
# Start of the ids NovaCompte makes itself, told apart from the bank's references.
_COMPUTED_PREFIX = "nm-"
# A reference is only trusted as FITID when it is made of plain characters: parse_ofx
# stops a tag value at '<' or a line break, and edge whitespace would be stripped.
_SAFE_REFERENCE = re.compile(r"[A-Za-z0-9\-_./:]+")
# Following remittance lines that start like this are references, not text for a reader.
_TECHNICAL_LINE = re.compile(r"(RUM|ICS|R[EÉ]F)\b", re.IGNORECASE)
# Words ignored when checking whether a following line only repeats the first one.
_FILLER_WORDS = {"vir", "virement", "de", "du", "des", "depuis", "par", "m", "mme", "mle", "mlle"}
# Largest gap in days between a stored operation and a line of same reference, amount and label:
# the user may have moved the date (purchase date, other period); a monthly repeat is 28 days or more.
_SAME_REFERENCE_MAX_DAYS = 15
# OFX caps MEMO at 255 characters.
_MEMO_MAX = 255
# Longest label written: far above what a bank sends, so a runaway text cannot fill the database.
_NAME_MAX = 255


@dataclass
class Statement:
    """Booked lines plus the ledger balance, ready to be written as OFX.

    lines: dicts with keys date (date), amount (Decimal, negative for debits),
    fitid (str), name (str) and memo (str or None). skipped counts the lines left out, by reason
    (keys pending, currency, undated, unreadable).
    """

    lines: list = field(default_factory=list)
    skipped: dict = field(default_factory=lambda: {"pending": 0, "currency": 0, "undated": 0, "unreadable": 0})
    ledger_balance: Optional[Decimal] = None
    ledger_date: Optional[date] = None
    currency: str = "EUR"


def _parse_date(raw) -> Optional[date]:
    """Read the YYYY-MM-DD prefix of an ISO date or datetime string; None when absent or invalid."""
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _parse_amount(money: dict) -> Optional[Decimal]:
    """Read money["amount"] as a finite Decimal; None when missing, empty or not a valid number."""
    if not isinstance(money, dict):
        return None
    raw = money.get("amount")
    if raw is None:
        return None
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _clean_label(text: str) -> str:
    """Remove '<' and '>' (they would break the SGML tags) and collapse whitespace, newlines included."""
    return re.sub(r"\s+", " ", text.replace("<", "").replace(">", "")).strip()


def _remittance_lines(transaction: dict) -> list[str]:
    """The bank's remittance lines, cleaned, empty ones dropped."""
    lines = (_clean_label(str(p)) for p in (transaction.get("remittance_information") or []) if p)
    return [line for line in lines if line]


def _label(transaction: dict) -> str:
    """Build the label: the first remittance line, else the counterparty name, else a placeholder.

    Only the first line: for older operations the bank sends that line alone (Boursorama,
    10/12/2026), so a label made of every line would change from one read to the next and
    defeat the payee memory and the rules. The other lines go to the memo (see _memo).
    """
    lines = _remittance_lines(transaction)
    if lines:
        return lines[0]
    counterparty = transaction.get("creditor") or transaction.get("debtor") or {}
    return _clean_label(str(counterparty.get("name") or "")) or _NO_LABEL


def _words(text: str) -> set:
    """Lower-case words of text, punctuation dropped."""
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _is_noise(line: str, first_words: set) -> bool:
    """Tell whether a following remittance line says nothing a reader needs.

    Noise: a mandate, creditor or payment reference (RUM, ICS, Réf), a code (one token with a
    digit, 8 characters or more), or a line that only repeats the names of the first line
    ("VIR. DE MME DUPONT" under "VIR SEPA MME DUPONT").
    """
    if _TECHNICAL_LINE.match(line):
        return True
    if " " not in line and len(line) >= 8 and any(c.isdigit() for c in line):
        return True
    return _words(line) - _FILLER_WORDS <= first_words


def _memo(transaction: dict) -> Optional[str]:
    """The remittance lines after the first that carry meaning, joined; None when there are none.

    They hold what a transfer is for or what a direct debit pays ("Loyer janvier",
    "ASSURANCE HABITATION"), which the first line lacks. Capped at _MEMO_MAX characters.
    """
    lines = _remittance_lines(transaction)
    if len(lines) < 2:
        return None
    first_words = _words(lines[0])
    kept: list[str] = []
    for line in lines[1:]:
        if line not in kept and not _is_noise(line, first_words):
            kept.append(line)
    memo = " ".join(kept)[:_MEMO_MAX].rstrip()
    return memo or None


def _computed_id(day: date, amount: Decimal, label: str, rank: int) -> str:
    """Stable id for lines without a usable reference.

    rank counts the identical lines (same date, amount, label) already seen, so that
    genuine twins get distinct ids while the same response always yields the same ids.
    """
    digest = hashlib.sha256(f"{day}|{amount:.2f}|{label}|{rank}".encode("utf-8")).hexdigest()
    return _COMPUTED_PREFIX + digest[:24]


def _same_operation(stored: tuple[date, float, str], line: dict) -> bool:
    """Tell whether a stored operation (date, amount, bank label) is the one of this statement line.

    Same amount and similar label: up to _SAME_REFERENCE_MAX_DAYS apart, so that an operation
    whose date the user moved is not imported again. On the very same day, one of the two is
    enough (a label the bank rewrote, or an amount the user corrected: the stored one is the
    only trace of the bank's). Anything else is another operation, the monthly repeat included.
    """
    day, amount, label = stored
    gap = abs((day - line["date"]).days)
    if gap > _SAME_REFERENCE_MAX_DAYS:
        return False
    same_amount = round(amount * 100) == round(line["amount"] * 100)
    # As it came back from the OFX file: cut, and written in cp1252.
    name = line["name"][:_NAME_MAX].encode("cp1252", errors="replace").decode("cp1252")
    similar = label.casefold() == name.casefold() or payee_similarity(label, name) >= PROBABLE_DUPLICATE_MIN_SCORE
    return (same_amount and similar) or (gap == 0 and (same_amount or similar))


def replace_reused_references(lines: list[dict], stored: dict[str, list[tuple[date, float, str]]]) -> None:
    """Give another id to a line whose bank reference already names a different operation (C-271).

    Banks may reuse an entry_reference from one reading to the next: taken as FITID, it would
    make the new operation a duplicate of the old one and drop it. stored maps the external ids
    of the account to their operations. The substitute id depends on the line alone, so the
    next reading gives the same one, and it is kept once it is stored, even if the operation
    that held the reference has been deleted since. Modifies lines in place.
    """
    for line in lines:
        reference = line["fitid"]
        if reference.startswith(_COMPUTED_PREFIX):
            continue
        key = f"{line['date']}|{line['amount']:.2f}|{line['name']}|ref|{reference}"
        substitute = _COMPUTED_PREFIX + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        known = stored.get(reference)
        if substitute in stored or (known and not any(_same_operation(item, line) for item in known)):
            line["fitid"] = substitute


def build_statement(transactions: list, balances: list, currency: str, today: date) -> Statement:
    """Convert the bank's answer into a Statement.

    Only BOOK lines in the account currency with a date are kept; the others are
    counted in Statement.skipped. today dates a balance that carries no reference_date.
    """
    statement = Statement(currency=currency)
    seen_references: set = set()
    seen_twins: dict = {}
    for tx in transactions:
        if tx.get("status") != "BOOK":
            statement.skipped["pending"] += 1
            continue
        money = tx.get("transaction_amount")
        if not isinstance(money, dict):
            statement.skipped["unreadable"] += 1
            continue
        if money.get("currency") != currency:
            statement.skipped["currency"] += 1
            continue
        day = _parse_date(tx.get("booking_date")) or _parse_date(tx.get("value_date"))
        if day is None:
            statement.skipped["undated"] += 1
            continue
        amount = _parse_amount(money)
        if amount is None:
            statement.skipped["unreadable"] += 1
            continue
        amount = abs(amount)
        if tx.get("credit_debit_indicator") == "DBIT":
            amount = -amount
        label = _label(tx)
        twin_key = (day, amount, label)
        rank = seen_twins.get(twin_key, 0)
        seen_twins[twin_key] = rank + 1
        reference = tx.get("entry_reference")
        if (USE_BANK_REFERENCE and reference and _SAFE_REFERENCE.fullmatch(str(reference))
                and reference not in seen_references):
            seen_references.add(reference)
            fitid = str(reference)
        else:
            fitid = _computed_id(day, amount, label, rank)
        statement.lines.append({"date": day, "amount": amount, "fitid": fitid, "name": label, "memo": _memo(tx)})

    # CLBD first, then the others in order; a balance without a readable amount is ignored
    # rather than invented as zero, which would feed reconciliation wrongly.
    readable = [b for b in balances if isinstance(b, dict)]
    ordered = [b for b in readable if b.get("balance_type") == "CLBD"] + [
        b for b in readable if b.get("balance_type") != "CLBD"
    ]
    for balance in ordered:
        value = _parse_amount(balance.get("balance_amount"))
        if value is not None:
            statement.ledger_balance = value
            statement.ledger_date = _parse_date(balance.get("reference_date")) or today
            break
    return statement


def statement_to_ofx(statement: Statement) -> bytes:
    """Write the statement as an OFX SGML file encoded in cp1252.

    Characters outside cp1252 become '?'. The ledger balance block is omitted when unknown.
    """
    out = [
        "OFXHEADER:100", "DATA:OFXSGML", "VERSION:102", "SECURITY:NONE", "ENCODING:USASCII",
        "CHARSET:1252", "COMPRESSION:NONE", "OLDFILEUID:NONE", "NEWFILEUID:NONE", "",
        "<OFX>", "<BANKMSGSRSV1>", "<STMTTRNRS>", "<STMTRS>", f"<CURDEF>{statement.currency}",
        "<BANKACCTFROM>", "<BANKID>00000", "<ACCTID>00000000001", "</BANKACCTFROM>",
        "<BANKTRANLIST>",
    ]
    for line in statement.lines:
        out += [
            "<STMTTRN>",
            f"<TRNTYPE>{'CREDIT' if line['amount'] >= 0 else 'DEBIT'}",
            f"<DTPOSTED>{line['date']:%Y%m%d}",
            f"<TRNAMT>{line['amount']:.2f}",
            f"<FITID>{line['fitid']}",
            f"<NAME>{line['name'][:_NAME_MAX]}",
        ]
        if line.get("memo"):
            out.append(f"<MEMO>{line['memo']}")
        out += [
            "</STMTTRN>",
        ]
    out.append("</BANKTRANLIST>")
    if statement.ledger_balance is not None and statement.ledger_date is not None:
        out += [
            "<LEDGERBAL>", f"<BALAMT>{statement.ledger_balance:.2f}",
            f"<DTASOF>{statement.ledger_date:%Y%m%d}000000", "</LEDGERBAL>",
        ]
    out += ["</STMTRS>", "</STMTTRNRS>", "</BANKMSGSRSV1>", "</OFX>", ""]
    return "\r\n".join(out).encode("cp1252", errors="replace")


def skipped_notice(skipped: dict) -> Optional[str]:
    """Describe the skipped lines in French, listing only the non-zero parts; None when nothing was skipped."""
    parts = []
    pending = skipped.get("pending", 0)
    if pending:
        parts.append(f"{pending} opération{'s' if pending > 1 else ''} en attente")
    if skipped.get("currency", 0):
        parts.append(f"{skipped['currency']} en devise étrangère")
    if skipped.get("undated", 0):
        parts.append(f"{skipped['undated']} sans date")
    if skipped.get("unreadable", 0):
        parts.append(f"{skipped['unreadable']} au montant illisible")
    if not parts:
        return None
    return "Lignes écartées : " + ", ".join(parts) + "."
