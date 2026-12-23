"""Encoding and date-format detection for QIF files exported by French tools."""

import re
from datetime import date

# Day and month take one or two digits, spaces are tolerated around the numbers (Quicken
# pads with spaces: " 1/15'26"). Which number is the day is decided per file, see
# detect_qif_date_order.
DATE_PATTERN = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*['/]\s*(\d{2,4})\s*$")

DAY_FIRST = "dmy"
MONTH_FIRST = "mdy"


class BankFileError(ValueError):
    """A bank file refused for a reason other than its dates; the message is French and shown to the user."""


def detect_encoding(raw_bytes: bytes) -> str:
    """Return 'utf-8' when the bytes decode as UTF-8, otherwise 'cp1252' (Windows Western Europe)."""
    try:
        raw_bytes.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"


TWO_DIGIT_YEAR_AHEAD = 10
"""How many years after the current one a two-digit year may still mean (scheduled operations)."""


def _date_numbers(raw: str, today: date | None = None) -> tuple[int, int, int]:
    """First number, second number and full year of a QIF date; ValueError on any other shape.

    A two-digit year is 20YY, unless that is more than TWO_DIGIT_YEAR_AHEAD years after today:
    then 19YY, so "99" is 1999 and not 2099 (sliding window). After an apostrophe it is always
    20YY: Quicken writes it for the years from 2000 on. today is for the tests.
    """
    match = DATE_PATTERN.match(raw)
    if not match:
        raise ValueError(f"date non reconnue : {raw.strip()!r}")
    first, second, year = match.groups()
    year_int = int(year)
    if len(year) == 2:
        year_int += 2000
        apostrophe = "'" in raw[: match.start(3)]
        if not apostrophe and year_int > (today or date.today()).year + TWO_DIGIT_YEAR_AHEAD:
            year_int -= 100
    return int(first), int(second), year_int


def detect_qif_date_order(raw_dates: list[str]) -> tuple[str, bool]:
    """Decide, for a whole file, whether its dates are written day first or month first.

    Reading each date on its own cannot tell 03/04/2026 (3 April or 4 March) apart, and a file
    of American dates whose days are all 12 or less would be imported with day and month
    swapped, silently. So the file is read as one: a first number above 12 proves day first, a
    second number above 12 proves month first.

    Returns (order, ambiguous): order is DAY_FIRST or MONTH_FIRST; ambiguous is True when no
    date proves the order and at least one date reads differently both ways (03/04, not
    05/05), in which case the order is DAY_FIRST, the convention of French banks and Money.
    Raises ValueError when the file holds proof of both orders (two formats mixed: no reading
    is safe) or a date of unknown shape.
    """
    day_first_proof = month_first_proof = None
    swappable = False
    for raw in raw_dates:
        first, second, _year = _date_numbers(raw)
        if first > 12 and day_first_proof is None:
            day_first_proof = raw.strip()
        if second > 12 and month_first_proof is None:
            month_first_proof = raw.strip()
        if first != second and first <= 12 and second <= 12:
            swappable = True
    if day_first_proof and month_first_proof:
        raise ValueError(
            f"dates de deux formats melanges ({day_first_proof} se lit jour en premier, "
            f"{month_first_proof} mois en premier)"
        )
    if month_first_proof:
        return MONTH_FIRST, False
    if day_first_proof:
        return DAY_FIRST, False
    return DAY_FIRST, swappable


def parse_qif_date(raw: str, order: str = DAY_FIRST, today: date | None = None) -> date:
    """Parse a QIF date: DD/MM/YYYY, DD/MM/YY or DD/MM'YY, or month first when order is MONTH_FIRST.

    order comes from detect_qif_date_order (the whole file decides). The century of a two-digit
    year follows _date_numbers. Raises ValueError on any other shape or an impossible date
    (month 13, 31/02).
    """
    first, second, year = _date_numbers(raw, today)
    day, month = (second, first) if order == MONTH_FIRST else (first, second)
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise ValueError(f"date impossible : {raw.strip()!r}") from exc
