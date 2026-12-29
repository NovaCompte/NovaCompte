"""Reads the CSV statement of any bank: finds the table, guesses what each column holds, proves it with the balance.

No two banks write the same CSV, and the names of the columns cannot be trusted: one real export
calls "Solde" both the amount of the operation and the balance of the account. So a column is
recognized by what it holds first and by its name second, and when the file carries a balance the
choice is checked: each balance must be the previous one plus the operation (check_balance). The
user can correct the columns on the Import page; the choice is remembered per file layout.

Nothing is dropped in silence: a row that looks like an operation but cannot be read is returned
in CsvReading.unread, and shown above the preview.
"""

import csv
import hashlib
import io
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Iterable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError, model_validator
from sqlmodel import Session

from backend.models import Setting
from backend.schemas import MAX_MONEY
from backend.services.locale_detect import BankFileError, detect_encoding, detect_qif_date_order, parse_qif_date

DELIMITERS = ";\t,|"
FORMATS_KEY = "import.csv_formats"
"""Setting that remembers the columns chosen for each file layout: JSON {signature: mapping}."""
MAX_FORMATS = 50
SAMPLE_VALUES = 3
UNREAD_SHOWN = 20
MAX_ACCOUNT_VALUES = 20
GUESS_ROWS = 500
"""Rows used to guess the columns: every pair of columns is tried, too slow on years of operations."""
MIN_BALANCE_STEPS = 2
"""Balance steps below which a match may be chance, and proves nothing."""

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "janvier janv jan january", "fevrier fevr fev february feb", "mars march mar", "avril avr april apr",
            "mai may", "juin june jun", "juillet juil july jul", "aout august aug", "septembre sept sep september",
            "octobre oct october", "novembre nov november", "decembre dec december",
        ),
        start=1,
    )
    for name in names.split()
}
_YEAR_FIRST = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ]+\d.*)?$")
_COMPACT = re.compile(r"^((?:19|20)\d{2})(\d{2})(\d{2})$")
_YEAR_LAST = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?:[T ]+\d.*)?$")
_MONTH_NAME = re.compile(r"^(\d{1,2})[ -]([^\W\d_]+)\.?[ -](\d{4})$")
_NUMBER = re.compile(r"^[+-]?(?:\d[\d.,]*|[.,]\d+)$")
_CURRENCY = re.compile(r"(?i)^(?:[€$£]|EUR|USD|GBP|CHF)|(?:[€$£]|EUR|USD|GBP|CHF)$")


class CsvMapping(BaseModel):
    """Which column (0 = first) holds what. The amount is one signed column, or a debit and/or a credit column."""

    model_config = ConfigDict(extra="forbid")

    date: int = Field(ge=0)
    label: int = Field(ge=0)
    amount: int | None = Field(default=None, ge=0)
    debit: int | None = Field(default=None, ge=0)
    credit: int | None = Field(default=None, ge=0)
    # Column that says D or C (debit, credit) beside an amount without a sign.
    direction: int | None = Field(default=None, ge=0)
    balance: int | None = Field(default=None, ge=0)
    memo: int | None = Field(default=None, ge=0)
    # Column naming the account, when the file mixes several, and the one to read.
    account: int | None = Field(default=None, ge=0)
    account_value: str | None = None
    # None: decided on the whole file, as for a QIF.
    date_order: Literal["dmy", "mdy"] | None = None
    # A card statement may list its purchases without a sign.
    invert: bool = False

    @model_validator(mode="after")
    def _check_amount(self) -> "CsvMapping":
        if (self.amount is None) == (self.debit is None and self.credit is None):
            raise ValueError("Choisir une colonne Montant, ou des colonnes Débit et Crédit.")
        if self.direction is not None and self.amount is None:
            raise ValueError("La colonne du sens va avec une seule colonne Montant.")
        used = [self.date, self.label, self.amount, self.debit, self.credit, self.direction, self.balance]
        chosen = [index for index in used if index is not None]
        if len(set(chosen)) != len(chosen):
            raise ValueError("La même colonne est choisie deux fois.")
        return self

    def columns(self) -> list[int]:
        """Every column the mapping reads."""
        values = (
            self.date, self.label, self.amount, self.debit, self.credit, self.direction, self.balance, self.memo, self.account,
        )
        return [index for index in values if index is not None]


@dataclass(frozen=True)
class CsvTable:
    """The table of a CSV file, without what the bank writes above it."""

    encoding: str
    delimiter: str
    header: list[str] | None
    rows: list[tuple[int, list[str]]]
    """(line of the file, cells) of every row under the header, blank rows left out."""
    width: int

    def column(self, index: int) -> list[str]:
        """Cells of a column on the rows that hold an operation, "" where a row is too short.

        The total and the notices under the table, or a row shifted by a delimiter inside a label,
        say nothing about what the column holds.
        """
        return [
            cells[index] if index < len(cells) else ""
            for _, cells in self.rows
            if self.width - 1 <= len(cells) and not any(cells[self.width:]) and _is_operation(cells)
        ]

    def names(self) -> list[str]:
        """Name of each column, "Colonne 3" when the file gives none."""
        header = self.header or []
        return [(header[i] if i < len(header) else "") or f"Colonne {i + 1}" for i in range(self.width)]


@dataclass
class CsvReading:
    """Operations read from a table with a mapping, and what could not be read."""

    records: list[dict] = field(default_factory=list)
    unread: list[dict] = field(default_factory=list)
    balance_check: dict | None = None
    closing_balance: float | None = None
    closing_date: date | None = None
    date_order: str = "dmy"
    dates_ambiguous: bool = False


# ---- Cells ----


def _plain(text: str) -> str:
    """Lowercase, without accents nor punctuation, one space between words: to compare column names."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _tidy(text: str) -> str:
    """One space for each run of white space: some banks break a label over several lines."""
    return " ".join(text.split())


def canonical_date(text: str) -> str | None:
    """A date cell as "AAAA-MM-JJ" when the year or the month name settles it, else "a/b/year"; None when it is no date.

    A time after the date is ignored. "a/b/year" still has to be read day or month first, which only
    the whole column can tell (detect_qif_date_order).
    """
    text = text.strip()
    match = _YEAR_FIRST.match(text) or _COMPACT.match(text)
    if match:
        year, month, day = map(int, match.groups()[:3])
        return _iso(year, month, day)
    match = _MONTH_NAME.match(text)
    if match:
        month = _MONTHS.get(_plain(match.group(2)))
        return _iso(int(match.group(3)), month, int(match.group(1))) if month else None
    match = _YEAR_LAST.match(text)
    if match and 1 <= int(match.group(1)) <= 31 and 1 <= int(match.group(2)) <= 31:
        return "/".join(match.groups()[:3])
    return None


def _iso(year: int, month: int, day: int) -> str | None:
    """The ISO date, None when it does not exist."""
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _bare_number(text: str) -> str | None:
    """A number cell without currency, spaces nor accounting signs ("(12,50)", "12,50-"); None when it is no number."""
    raw = re.sub(r"[\s\u00a0\u202f']", "", text).replace("\u2212", "-")
    raw = _CURRENCY.sub("", raw)
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1]
    elif raw.endswith("-"):
        raw = "-" + raw[:-1]
    return raw if _NUMBER.match(raw) else None


def decimal_mark(values: Iterable[str]) -> str | None:
    """Decimal mark ("," or ".") of a column of numbers; None when its cells contradict each other.

    One cell cannot always tell ("1,234" is a thousand in English), the column can: a mark followed
    by one or two digits at the end is the decimal one. When nothing tells, the only mark present
    separates thousands, since no statement writes three decimals.
    """
    proofs: set[str] = set()
    thousands: set[str] = set()
    unsure: set[str] = set()
    for text in values:
        raw = _bare_number(text)
        if raw is None:
            continue
        marks = [char for char in raw if char in ",."]
        if not marks:
            continue
        last = marks[-1]
        after = len(raw) - raw.rfind(last) - 1
        if len(set(marks)) == 2:
            proofs.add(last)
        elif len(marks) > 1:
            thousands.add(last)
        elif after == 3:
            unsure.add(last)
        else:
            proofs.add(last)
    if len(proofs) > 1 or proofs & thousands:
        return None
    if proofs:
        return proofs.pop()
    return "." if "," in (thousands or unsure) else ","


def parse_number(text: str, mark: str) -> float | None:
    """A number cell read with the decimal mark of its column; None when it is not one, or beyond MAX_MONEY."""
    raw = _bare_number(text)
    if raw is None:
        return None
    other = "." if mark == "," else ","
    try:
        value = float(raw.replace(other, "").replace(mark, "."))
    except ValueError:
        return None
    return value if abs(value) <= MAX_MONEY else None


# ---- Table ----


def _is_operation(cells: list[str]) -> bool:
    """A row that holds a date and, elsewhere, a number."""
    dates = [index for index, cell in enumerate(cells) if canonical_date(cell)]
    return bool(dates) and any(
        index not in dates and _bare_number(cell) is not None for index, cell in enumerate(cells)
    )


def _decode(raw_bytes: bytes) -> tuple[str, str]:
    """Text and encoding of the file: UTF-16 when it says so, UTF-8, else Windows Western Europe."""
    if raw_bytes[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw_bytes.decode("utf-16", errors="replace"), "utf-16"
    encoding = detect_encoding(raw_bytes)
    return raw_bytes.decode(encoding, errors="replace").lstrip("\ufeff"), encoding


def _split(text: str, delimiter: str) -> list[tuple[int, list[str]]]:
    """(line, cells) of every row that is not blank. csv.Error (a field too long) reads as no table."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows = []
    previous = 0
    try:
        for cells in reader:
            line, previous = previous + 1, reader.line_num
            if any(cell.strip() for cell in cells):
                rows.append((line, [_tidy(cell) for cell in cells]))
    except csv.Error:
        return []
    return rows


def read_table(raw_bytes: bytes) -> CsvTable | None:
    """The table of a CSV statement, None when the file has no row with a date and a number.

    The delimiter is the one that shows the most operations. The header is the last row above the
    operations with as many cells and neither date nor number; what the bank writes above it
    (account number, period) is left out. Some banks give no header at all.

    The first operations may have another width than the rest: a delimiter inside a label, or an
    empty last cell left out. They stay in the table, to be read or reported by read_operations.
    """
    text, encoding = _decode(raw_bytes)
    if "\x00" in text:
        return None
    best: tuple[int, int, str, list] | None = None
    for delimiter in DELIMITERS:
        rows = _split(text, delimiter)
        widths = Counter(len(cells) for _, cells in rows if len(cells) >= 3 and _is_operation(cells))
        if widths:
            width, count = max(widths.items(), key=lambda item: (item[1], item[0]))
            if best is None or (count, width) > (best[0], best[1]):
                best = (count, width, delimiter, rows)
    if best is None:
        return None
    count, width, delimiter, rows = best
    first = next(i for i, (_, cells) in enumerate(rows) if len(cells) == width and _is_operation(cells))
    # A row of titles that names a date is the header, even below a line that looks like an operation (a balance).
    above = next(
        (
            i for i, (_, cells) in enumerate(rows[:-1])
            if _is_header(cells, width) and any(re.search(r"\bdate", _plain(cell)) for cell in cells)
        ),
        None,
    )
    if above is None or 2 * sum(_is_operation(cells) for _, cells in rows[above + 1:]) < count:
        above = first - 1
        while above >= 0 and _has_value(rows[above][1]):
            above -= 1
    if above >= 0 and _is_header(rows[above][1], width):
        header = rows[above][1]
        # When the bank leaves out the empty last cells, the header knows the real width.
        return CsvTable(encoding, delimiter, header, rows[above + 1:], max(width, len(header)))
    start = first
    while start > 0 and len(rows[start - 1][1]) >= width - 1 and _is_operation(rows[start - 1][1]):
        start -= 1
    return CsvTable(encoding, delimiter, None, rows[start:], width)


def _is_header(cells: list[str], width: int) -> bool:
    """Whether a row can be the titles of a table of this width."""
    return abs(len(cells) - width) <= 1 and sum(map(bool, cells)) >= 3 and not _has_value(cells)


def _has_value(cells: list[str]) -> bool:
    """Whether a row holds a date or a number, which a header never does."""
    return any(canonical_date(cell) or _bare_number(cell) is not None for cell in cells if cell)


def is_csv(raw_bytes: bytes) -> bool:
    """Whether the file is a CSV statement rather than a QIF (the caller has already ruled OFX out)."""
    text, _ = _decode(raw_bytes)
    if text.lstrip().startswith("!") or re.search(r"(?m)^\^\s*$", text):
        return False
    return read_table(raw_bytes) is not None


def refuse_unreadable(filename: str, raw_bytes: bytes) -> None:
    """Raise BankFileError with a useful sentence for a file meant as a CSV that has no table to read."""
    if raw_bytes[:4] in (b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):
        raise BankFileError(
            "c'est un classeur Excel. Demandez un fichier CSV ou OFX à votre banque, ou enregistrez-le dans "
            "Excel au format « CSV UTF-8 »."
        )
    if filename.lower().endswith((".csv", ".tsv", ".txt")) and not is_csv(raw_bytes):
        text, _ = _decode(raw_bytes)
        if not text.lstrip().startswith("!") and not re.search(r"(?m)^\^\s*$", text):
            raise BankFileError(
                "aucune opération trouvée dans ce fichier CSV. Il faut au moins une ligne avec une date et un montant."
            )


# ---- Columns ----


@dataclass(frozen=True)
class _Column:
    """What a column holds: its kind, its name in plain letters, and its share of filled cells."""

    index: int
    name: str
    kind: str  # date | money | number | text | empty
    filled: float


def _describe(table: CsvTable) -> list[_Column]:
    """Kind of each column, from its cells. A number without any decimal (an account number) is not money."""
    columns = []
    header = table.header or []
    for index in range(table.width):
        cells = table.column(index)
        values = [cell for cell in cells if cell]
        name = _plain(header[index]) if index < len(header) else ""
        kind = "text"
        if not values:
            kind = "empty"
        elif sum(canonical_date(value) is not None for value in values) >= 0.9 * len(values):
            kind = "date"
        elif sum(_bare_number(value) is not None for value in values) >= 0.9 * len(values):
            decimals = any(re.search(r"[.,]\d{1,2}\D*$", value) for value in values)
            kind = "money" if decimals and decimal_mark(values) else "number"
        columns.append(_Column(index, name, kind, len(values) / max(1, len(cells))))
    return columns


def _named(column: _Column, *words: str) -> bool:
    """Whether the name of a column contains one of these words."""
    return any(re.search(rf"\b{word}", column.name) for word in words)


def _best(columns: list[_Column], score) -> _Column | None:
    """The column with the highest score above 0, the first one on a tie."""
    ranked = [(score(column), -column.index, column) for column in columns]
    ranked = [item for item in ranked if item[0] > 0]
    return max(ranked, key=lambda item: item[:2])[2] if ranked else None


def _date_score(column: _Column) -> float:
    """The date of the operation rather than the value date, which banks use for interest."""
    if column.kind != "date" or column.filled < 0.9:
        return 0
    if _named(column, "valeur", "value"):
        return 1
    if _named(column, "operation", "transaction", "booking"):
        return 4
    return 3 if _named(column, "date") else 2


def _label_score(column: _Column, table: CsvTable) -> float:
    """The full label of the bank: the rules and the duplicates rely on it, not on a shortened one."""
    if column.kind != "text":
        return 0
    score = 0.0
    if _named(column, "libelle", "description", "intitule", "label", "detail", "motif", "designation"):
        score = 20
    elif _named(column, "operation", "payee", "beneficiaire", "tiers", "name", "nature", "reference"):
        score = 10
    if _named(column, "simplifie", "suggere", "court", "compte", "categorie", "category", "type"):
        score -= 12
    values = [value for value in table.column(column.index) if value]
    # Without a name that tells, the label is the longest and most varied text.
    variety = len(set(values)) / len(values)
    return score + min(sum(map(len, values)) / len(values), 60) / 10 + 2 * variety + 0.01


def _side(cell: str) -> int:
    """-1 for a debit, 1 for a credit ("D", "C", "Débit", "CR", "-"...), 0 when the cell says neither."""
    word = _plain(cell).strip(" .") or cell.strip()
    if word in ("d", "db", "dr", "debit", "-"):
        return -1
    return 1 if word in ("c", "cr", "credit", "+") else 0


def _direction(table: CsvTable, columns: list[_Column]) -> int | None:
    """The column that says debit or credit on every operation, None without one."""
    for column in columns:
        cells = table.column(column.index)
        if column.kind == "text" and cells and all(_side(cell) for cell in cells):
            return column.index
    return None


def _amounts(table: CsvTable, mapping: CsvMapping) -> list[float | None]:
    """Signed amount of each row, None when the row has none or it cannot be read."""
    def numbers(index: int | None) -> list[float | None]:
        if index is None:
            return [None] * len(table.rows)
        cells = [cells[index] if index < len(cells) else "" for _, cells in table.rows]
        mark = decimal_mark(cells)
        return [parse_number(cell, mark) if mark else None for cell in cells]

    sign = -1 if mapping.invert else 1
    if mapping.amount is not None:
        amounts = numbers(mapping.amount)
        if mapping.direction is not None:
            sides = [_side(cells[mapping.direction]) if mapping.direction < len(cells) else 0 for _, cells in table.rows]
            # A row that says neither debit nor credit cannot be signed: it is reported, not guessed.
            amounts = [abs(value) * side if value is not None and side else None for value, side in zip(amounts, sides)]
        return [None if value is None else sign * value for value in amounts]
    debits, credits = numbers(mapping.debit), numbers(mapping.credit)
    # Some banks sign the debits, others not: the column says which.
    spent = [value for value in debits if value]
    factor = 1 if spent and sum(value < 0 for value in spent) > len(spent) / 2 else -1
    result: list[float | None] = []
    for debit, credit in zip(debits, credits):
        if debit is None and credit is None:
            result.append(None)
        else:
            result.append(sign * round(factor * (debit or 0) + (credit or 0), 2))
    return result


def check_balance(days: list[date], amounts: list[float], balances: list[float | None]) -> dict | None:
    """Compare a column of balances with the operations; None when it cannot tell anything.

    Two habits exist: a balance after each operation, or the balance at the end of the day, repeated
    on each operation of that day. The rows may go forward or backward in time. Returns
    {"steps", "matched", "gaps": dates where the balance does not follow, "closing_balance",
    "closing_date"} for the habit and the direction that match best.
    """
    if len(amounts) < 2 or any(balance is None for balance in balances):
        return None
    cents = [round(amount * 100) for amount in amounts]
    totals = [round(balance * 100) for balance in balances]
    forward = days[0] <= days[-1] if days[0] != days[-1] else None
    candidates = []
    for ascending in ((True, False) if forward is None else (forward,)):
        steps = range(1, len(cents)) if ascending else range(len(cents) - 1)
        before = -1 if ascending else 1
        gaps = [days[i] for i in steps if totals[i] - totals[i + before] != cents[i]]
        last = len(cents) - 1 if ascending else 0
        candidates.append((len(cents) - 1, gaps, totals[last], days[last]))

    ends: dict[date, Counter] = {}
    moves: Counter = Counter()
    for day, total, amount in zip(days, totals, cents):
        ends.setdefault(day, Counter())[total] += 1
        moves[day] += amount
    # An operation booked late carries the balance of its value date (seen in a real export): a few
    # days then show two balances, and the end of the day is the one that follows the day before.
    single = sum(len(values) == 1 for values in ends.values())
    if len(ends) > 1 and single >= 0.8 * len(ends):
        order = sorted(ends)
        gaps = []
        closing = None
        for previous, day in zip(order, order[1:]):
            followed = [total for total in ends[day] if total - moves[day] in ends[previous]]
            closing = followed[0] if followed else ends[day].most_common(1)[0][0]
            if not followed:
                gaps.append(day)
        candidates.append((len(order) - 1, gaps, closing, order[-1]))

    steps, gaps, closing, closing_day = max(candidates, key=lambda item: ((item[0] - len(item[1])) / item[0], item[0]))
    return {
        "steps": steps,
        "matched": steps - len(gaps),
        "gaps": sorted(set(gaps)),
        "closing_balance": closing / 100,
        "closing_date": closing_day,
    }


def _proven(check: dict | None) -> bool:
    """Whether the balances prove the amounts: nearly every step follows, on enough steps."""
    return check is not None and check["steps"] >= MIN_BALANCE_STEPS and check["matched"] >= 0.9 * check["steps"]


def guess_mapping(table: CsvTable) -> tuple[CsvMapping | None, bool]:
    """(mapping, sure) for a layout never seen; (None, False) when a needed column is missing.

    Every way to read an amount is tried against every column that could be the balance: the pair
    that proves itself wins over the names. Without a proof the names decide, and sure is False when
    they leave a doubt: the page then opens the choice of the columns.
    """
    table = replace(table, rows=table.rows[:GUESS_ROWS])
    columns = _describe(table)
    when = _best(columns, _date_score)
    label = _best(columns, lambda column: _label_score(column, table))
    money = [column for column in columns if column.kind == "money"]
    if when is None or label is None or not money:
        return None, False
    memo = _best(
        [column for column in columns if column.kind in ("text", "empty") and column.index != label.index],
        lambda column: 1 if _named(column, "commentaire", "memo", "note", "information", "communication", "remarque") else 0,
    )
    account = _best(columns, lambda column: 1 if _is_account(column, table) else 0)
    base = {
        "date": when.index,
        "label": label.index,
        "memo": memo.index if memo else None,
        "account": account.index if account else None,
    }

    direction = _direction(table, columns)
    ways: list[tuple[int, dict]] = []  # (trust given by the names, how to read the amount)
    debit = next((column for column in columns if _named(column, "debit") and column.kind in ("money", "number", "empty")), None)
    credit = next((column for column in columns if _named(column, "credit") and column.kind in ("money", "number", "empty")), None)
    if debit and credit and debit.index != credit.index and "money" in (debit.kind, credit.kind):
        ways.append((3, {"debit": debit.index, "credit": credit.index}))
    else:
        for left, right in zip(money, money[1:]):
            if _exclusive(table, left.index, right.index):
                ways.append((1, {"debit": left.index, "credit": right.index}))
    for column in money:
        trust = 3 if _named(column, "montant", "amount", "somme") else 0 if _named(column, "solde", "balance") else 1
        if column.filled >= 0.9:
            signed = any((value or 0) < 0 for value in _amounts(table, CsvMapping(**base, amount=column.index)))
            ways.append((trust, {"amount": column.index, "direction": None if signed else direction}))

    best: tuple[tuple, CsvMapping, bool] | None = None
    for trust, way in ways:
        for balance in [None, *(column for column in money if column.index not in way.values() and column.filled >= 0.9)]:
            mapping = CsvMapping(**base, **way, balance=balance.index if balance else None)
            proven = balance is not None and _proven(read_operations(table, mapping).balance_check)
            named_balance = balance is not None and _named(balance, "solde", "balance")
            if balance is not None and not proven and not named_balance:
                continue
            rank = (proven, trust, named_balance)
            if best is None or rank > best[0]:
                best = (rank, mapping, proven)
    if best is None or (not best[2] and best[0][1] == 0):
        return None, False
    rank, mapping, proven = best
    if not proven and mapping.amount is not None and all((value or 0) >= 0 for value in _amounts(table, mapping)):
        # Only income: possible, but it is also what a statement without signs looks like.
        return mapping, False
    rivals = sum(trust == rank[1] for trust, _ in ways)
    return mapping, proven or (rank[1] == 3 and rivals == 1) or len(ways) == 1


def _exclusive(table: CsvTable, left: int, right: int) -> bool:
    """Whether each row fills one of the two columns, never both: a debit and a credit without a name."""
    pairs = list(zip(table.column(left), table.column(right)))
    return all(bool(a) != bool(b) for a, b in pairs) and any(a for a, _ in pairs) and any(b for _, b in pairs)


def _is_account(column: _Column, table: CsvTable) -> bool:
    """A column that names the account of the user, with few enough values to be one."""
    if not re.match(r"^(numero |n |no |iban |identifiant )?(de |du )?(compte|account)( number| numero)?$|^iban$", column.name):
        return False
    return 1 <= len({value for value in table.column(column.index) if value}) <= MAX_ACCOUNT_VALUES


# ---- Reading ----


def account_values(table: CsvTable, mapping: CsvMapping | None) -> list[str]:
    """Accounts found in the file, in the order of the file; empty without an account column."""
    if mapping is None or mapping.account is None:
        return []
    return list(dict.fromkeys(value for value in table.column(mapping.account) if value))


def read_operations(table: CsvTable, mapping: CsvMapping) -> CsvReading:
    """Read the operations of the table. Raises ValueError when the dates mix two formats.

    A row without a date and without an amount (a total, a legal notice) is not an operation. A row
    with only one of them, or with more cells than the others (a delimiter inside a label), is
    returned in unread rather than guessed.
    """
    reading = CsvReading()
    amounts = _amounts(table, mapping)
    dates = [canonical_date(cells[mapping.date]) if mapping.date < len(cells) else None for _, cells in table.rows]
    open_dates = [value for value in dates if value and "/" in value]
    if open_dates:
        order, ambiguous = detect_qif_date_order(open_dates)
        reading.date_order = mapping.date_order or order
        reading.dates_ambiguous = ambiguous and mapping.date_order is None
    balance_cells = table_cells(table, mapping.balance)
    mark = decimal_mark(balance_cells) if balance_cells else None

    balances: list[float | None] = []
    for position, (line, cells) in enumerate(table.rows):
        if mapping.account is not None and mapping.account_value is not None:
            if mapping.account < len(cells) and cells[mapping.account] != mapping.account_value:
                continue
        when, amount = dates[position], amounts[position]
        if when is None and amount is None:
            continue
        if when is None or amount is None or len(cells) > table.width + 1 or (len(cells) > table.width and any(cells[table.width:])):
            reading.unread.append({"line": line, "text": table.delimiter.join(cells)})
            continue
        memo = cells[mapping.memo] if mapping.memo is not None and mapping.memo < len(cells) else ""
        reading.records.append(
            {
                "date": parse_qif_date(when, reading.date_order) if "/" in when else date.fromisoformat(when),
                "amount": amount,
                "raw_payee": cells[mapping.label] if mapping.label < len(cells) else "",
                "memo": memo or None,
                "cleared_status": None,
                "category_path": None,
                "transfer_target": None,
                "splits": [],
                "is_opening_balance": False,
            }
        )
        balances.append(parse_number(balance_cells[position], mark) if mark and balance_cells else None)

    if mapping.balance is not None and reading.records:
        check = check_balance(
            [record["date"] for record in reading.records], [record["amount"] for record in reading.records], balances
        )
        reading.balance_check = check
        if _proven(check):
            reading.closing_balance = check["closing_balance"]
            reading.closing_date = check["closing_date"]
    return reading


def table_cells(table: CsvTable, index: int | None) -> list[str]:
    """Cells of a column for every row, "" where the row is too short; [] without a column."""
    if index is None:
        return []
    return [cells[index] if index < len(cells) else "" for _, cells in table.rows]


def describe(table: CsvTable, mapping: CsvMapping | None, reading: CsvReading | None, origin: str) -> dict:
    """What the page and Claude need to show or correct the columns ("csv" key of an analysis).

    origin says where the mapping comes from: "remembered", "guessed" (sure), "doubtful" (guessed, to be
    checked), "chosen" by the user, or "missing" when no mapping could be made.
    """
    check = reading.balance_check if reading else None
    return {
        "origin": origin,
        "mapping": mapping.model_dump() if mapping else None,
        "columns": [
            {
                "index": index,
                "name": name,
                "samples": list(dict.fromkeys(cell for cell in table.column(index) if cell))[:SAMPLE_VALUES],
            }
            for index, name in enumerate(table.names())
        ],
        "accounts": account_values(table, mapping),
        "balance_check": None if check is None else {
            "steps": check["steps"],
            "matched": check["matched"],
            "proven": _proven(check),
            "gaps": [day.isoformat() for day in check["gaps"][:UNREAD_SHOWN]],
        },
        "only_income": reading is not None and len(reading.records) > 0 and all(row["amount"] >= 0 for row in reading.records),
        "unread_count": len(reading.unread) if reading else 0,
        "unread": reading.unread[:UNREAD_SHOWN] if reading else [],
    }


# ---- Layouts already seen ----


def signature(table: CsvTable) -> str:
    """Fingerprint of a layout: delimiter and column names, or the kinds of the columns without a header."""
    parts = [_plain(name) for name in table.header] if table.header else [column.kind for column in _describe(table)]
    return hashlib.sha256(json.dumps([table.delimiter, table.width, parts]).encode()).hexdigest()[:24]


def _formats(session: Session) -> dict[str, dict]:
    """Remembered layouts; {} when nothing is stored, or something else than what this module writes."""
    setting = session.get(Setting, FORMATS_KEY)
    try:
        stored = json.loads(setting.value) if setting and setting.value else {}
    except ValueError:
        return {}
    return stored if isinstance(stored, dict) else {}


def remembered_mapping(session: Session, table: CsvTable) -> CsvMapping | None:
    """Columns used the last time a file of this layout was imported, None for a new layout."""
    try:
        mapping = CsvMapping.model_validate(_formats(session).get(signature(table)))
    except PydanticValidationError:
        return None
    return mapping if max(mapping.columns()) < table.width else None


def remember_mapping(session: Session, table: CsvTable, mapping: CsvMapping) -> None:
    """Keep the columns of an imported file for the next one; does not commit.

    The account and the date order belong to the file, not to the layout: they are asked again.
    """
    formats = _formats(session)
    key = signature(table)
    formats.pop(key, None)
    formats[key] = mapping.model_copy(update={"account_value": None, "date_order": None}).model_dump(exclude_none=True)
    kept = dict(list(formats.items())[-MAX_FORMATS:])
    setting = session.get(Setting, FORMATS_KEY) or Setting(key=FORMATS_KEY, value="")
    setting.value = json.dumps(kept)
    session.add(setting)
