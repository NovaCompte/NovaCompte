"""Line-by-line reader for the QIF format, in the dialect written by Microsoft Money."""

import re

from backend.schemas import MAX_MONEY
from backend.services.locale_detect import BankFileError, detect_qif_date_order, parse_qif_date

# Spaces used as thousand separators: plain, no-break and narrow no-break, plus the apostrophe.
_GROUPING = re.compile(r"[\s\u00a0\u202f']")
# "!Type:" sections that are lists (categories, classes...), not operations: their D line is a
# description and their T line a flag.
_LIST_TYPES = ("cat", "class", "memorized", "security", "prices", "budget", "tag")


def _operation_records(text: str) -> list[list[str]]:
    """Lines of each operation record of a QIF text, the "^" line excluded.

    Skips headers, list sections and "!Account" blocks. A last record without its "^" counts:
    a file cut there would otherwise lose an operation without a word. Records holding neither
    date nor amount (stray marks) are ignored.

    Raises BankFileError for a securities file, operations of several accounts (they would all
    go into the one account chosen), or a text that has neither operation nor QIF header (a
    CSV or a web page would otherwise show as an empty preview).
    """
    text = text.lstrip("\ufeff")
    records: list[list[str]] = []
    current: list[str] = []
    section = "operations"
    account_name: str | None = None
    accounts: set[str | None] = set()

    def close() -> None:
        """End the record being read, according to the section it sits in."""
        nonlocal account_name
        if section == "account":
            account_name = next((line[1:] for line in current if line.startswith("N")), account_name)
        elif section == "operations" and any(line.startswith(("D", "T")) for line in current):
            records.append(list(current))
            accounts.add(account_name)
        current.clear()

    for raw_line in text.split("\n"):
        line = raw_line.rstrip("\r")
        if not line.strip():
            continue
        if line.startswith("!"):
            close()
            header = line.strip().lower()
            if header.startswith("!type:"):
                kind = header[len("!type:"):].strip()
                if kind.startswith("invst"):
                    raise BankFileError(
                        "ce fichier QIF décrit des titres, que l'import de relevés ne sait pas lire."
                    )
                section = "list" if kind in _LIST_TYPES else "operations"
            elif header == "!account":
                section = "account"
        elif line.startswith("^"):
            close()
        else:
            current.append(line)
    close()

    if len(accounts) > 1:
        raise BankFileError("ce fichier contient plusieurs comptes : exportez un fichier par compte.")
    if not records and not text.lstrip().startswith("!"):
        raise BankFileError("aucune opération reconnue : choisissez un fichier OFX, QIF ou CSV.")
    return records


def qif_date_order(text: str) -> tuple[str, bool]:
    """Date order (day or month first) of a QIF text and whether it is ambiguous.

    Reads the D line of every operation, see locale_detect.detect_qif_date_order.
    """
    raw_dates = [line[1:] for record in _operation_records(text) for line in record if line.startswith("D")]
    return detect_qif_date_order(raw_dates)


def parse_qif_amount(value: str) -> float:
    """Read a QIF amount written with either decimal separator.

    Money writes "-1,234.56" (comma thousands, dot decimal) while French banks write
    "-139,20" (decimal comma), sometimes "1.234,56" or "1 234,56". Rules:
    - spaces and apostrophes are thousand separators;
    - with both "," and ".", the last one is the decimal separator;
    - a lone comma followed by one or two digits is a decimal comma, otherwise commas are
      thousand separators ("1,234" stays 1234, as Money writes it);
    - several dots are thousand separators, a single dot is the decimal point.
    Raises ValueError when what remains is not a number, or is beyond MAX_MONEY (infinity included).
    """
    raw = _GROUPING.sub("", value.strip())
    if "," in raw and "." in raw:
        decimal = "," if raw.rfind(",") > raw.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        raw = raw.replace(thousands, "").replace(decimal, ".")
    elif "," in raw:
        if raw.count(",") == 1 and re.search(r",\d{1,2}$", raw):
            raw = raw.replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif raw.count(".") > 1:
        raw = raw.replace(".", "")
    try:
        amount = float(raw)
    except ValueError:
        raise ValueError(f"Montant illisible : {value!r}") from None
    # float() also reads "inf", "nan" and "1e400"; written this way NaN fails the test too.
    if not abs(amount) <= MAX_MONEY:
        raise ValueError(f"Montant illisible : {value!r}")
    return amount


def parse_qif_money(text: str) -> list[dict]:
    """Parse QIF text into one dict per record (records end with a "^" line).

    The date order (day or month first) is decided once for the whole file before reading,
    so that 03/04 is read the same way as the other dates of the file (qif_date_order).

    Fields read: D date, T amount (parse_qif_amount: decimal comma or point), P payee, M memo,
    C cleared status, L category or [account] for a transfer, S/$ split category and amount.
    Which lines are operations is decided by _operation_records, which raises BankFileError for
    a file that cannot go into one account; so does an operation without date or amount.
    """
    order, _ambiguous = qif_date_order(text)
    records = []

    for lines in _operation_records(text):
        current: dict = {}
        for line in lines:
            marker, value = line[0], line[1:]
            if marker == "D":
                current["date"] = parse_qif_date(value, order)
            elif marker == "T":
                current["amount"] = parse_qif_amount(value)
            elif marker == "P":
                current["raw_payee"] = value
            elif marker == "M":
                current["memo"] = value
            elif marker == "C":
                current["cleared_status"] = value
            elif marker == "L":
                if value.startswith("[") and value.endswith("]"):
                    current["transfer_target"] = value[1:-1]
                else:
                    current["category_path"] = value
            elif marker == "S":
                current.setdefault("splits", []).append({"category_path": value, "amount": 0.0})
            elif marker == "$":
                if current.get("splits"):
                    current["splits"][-1]["amount"] = parse_qif_amount(value)
        if "date" not in current or "amount" not in current:
            raise BankFileError("une opération du fichier est sans date ou sans montant.")
        records.append(_finalize_record(current))

    return records


def _finalize_record(current: dict) -> dict:
    """Turn the fields collected for one record into the normalized record dict.

    is_opening_balance is True when the payee is "Solde initial" (case and spaces ignored).
    """
    raw_payee = current.get("raw_payee", "")
    return {
        "date": current["date"],
        "amount": current["amount"],
        "raw_payee": raw_payee,
        "memo": current.get("memo"),
        "cleared_status": current.get("cleared_status"),
        "category_path": current.get("category_path"),
        "transfer_target": current.get("transfer_target"),
        "splits": current.get("splits", []),
        "is_opening_balance": raw_payee.strip().lower() == "solde initial",
    }
