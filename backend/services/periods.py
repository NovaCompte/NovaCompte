"""Report period resolution, comparison ranges and time column keys.

Pure functions: no database access, no dependency on schemas.
"""

import calendar
from datetime import date, timedelta
from typing import Literal, Optional

from backend.services.errors import ValidationError

Period = Literal[
    "current_month",
    "previous_month",
    "current_quarter",
    "previous_quarter",
    "year",
    "previous_year",
    "last_12_months",
    "all",
    "custom",
]


# Years accepted for a date typed or sent by Claude. Outside them it is a typing mistake, and
# the date arithmetic (previous month, previous period, monthly installments) would overflow.
MIN_YEAR = 1900
MAX_YEAR = 2200


def check_year(year: int) -> None:
    """Raise ValidationError (in French) when the year is outside MIN_YEAR..MAX_YEAR."""
    if not MIN_YEAR <= year <= MAX_YEAR:
        message = f"Date invalide : l'année {year} n'est pas comprise entre {MIN_YEAR} et {MAX_YEAR}."
        raise ValidationError(message, message)


def _last_day(year: int, month: int) -> int:
    """Number of days in the given month."""
    return calendar.monthrange(year, month)[1]


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    """Shift (year, month) by delta months, either direction."""
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _month_end(year: int, month: int) -> date:
    """Last day of the given month as a date."""
    return date(year, month, _last_day(year, month))


def _quarter_start_month(month: int) -> int:
    """First month (1, 4, 7 or 10) of the quarter containing month."""
    return (month - 1) // 3 * 3 + 1


def resolve_period(
    period: Period,
    date_from: Optional[date],
    date_to: Optional[date],
    today: date,
    earliest: Optional[date],
) -> tuple[date, date]:
    """Turn a named period into an inclusive (start, end) date range.

    "current_*" and "year" periods end today; "previous_*" periods are complete;
    "last_12_months" covers the 12 complete months before the current one; "all" starts at
    the earliest transaction date (or today when there is none); "custom" requires
    date_from <= date_to and raises ValidationError otherwise.
    """
    if period == "current_month":
        return today.replace(day=1), today
    if period == "previous_month":
        year, month = _add_months(today.year, today.month, -1)
        return date(year, month, 1), _month_end(year, month)
    if period == "current_quarter":
        return date(today.year, _quarter_start_month(today.month), 1), today
    if period == "previous_quarter":
        year, month = _add_months(today.year, _quarter_start_month(today.month), -3)
        end_year, end_month = _add_months(year, month, 2)
        return date(year, month, 1), _month_end(end_year, end_month)
    if period == "year":
        return date(today.year, 1, 1), today
    if period == "previous_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if period == "last_12_months":
        start_year, start_month = _add_months(today.year, today.month, -12)
        end_year, end_month = _add_months(today.year, today.month, -1)
        return date(start_year, start_month, 1), _month_end(end_year, end_month)
    if period == "all":
        # A stored date older than MIN_YEAR (a typing mistake of an earlier version) is left
        # outside rather than making every comparison overflow.
        return max(min(earliest or today, today), date(MIN_YEAR, 1, 1)), today
    if period == "custom":
        if date_from is None or date_to is None:
            raise ValidationError(
                "date_from and date_to are required for a custom period",
                "date_from et date_to sont obligatoires pour une période personnalisée.",
            )
        check_year(date_from.year)
        check_year(date_to.year)
        if date_from > date_to:
            raise ValidationError(
                "date_from must be before date_to",
                "date_from doit preceder date_to.",
            )
        return date_from, date_to
    raise ValueError(f"Unknown period: {period}")


def months_spanned(start: date, end: date) -> int:
    """Number of calendar months touched by the range (a partial month counts 1)."""
    return (end.year - start.year) * 12 + (end.month - start.month) + 1


def _shift_year(d: date, years: int) -> date:
    """Same day one or more years away, clamped to the month end (29 Feb becomes 28 Feb)."""
    year = d.year + years
    return date(year, d.month, min(d.day, _last_day(year, d.month)))


def _shift_end_of_range(d: date) -> date:
    """End of the range a year earlier: a month end stays a month end, so that February 2025
    compares with February 2024 up to the 29th."""
    shifted = _shift_year(d, -1)
    if d.day == _last_day(d.year, d.month):
        return _month_end(shifted.year, shifted.month)
    return shifted


def shift_range(
    start: date, end: date, mode: Literal["previous_period", "previous_year"]
) -> tuple[date, date]:
    """Return the range to compare against: same length just before, or the same dates a year earlier.

    A "previous_period" range that starts on the 1st is shifted by whole months, so a month
    compares with the previous month whatever their lengths; otherwise it is shifted by its
    number of days.
    """
    if mode == "previous_year":
        return _shift_year(start, -1), _shift_end_of_range(end)
    if mode == "previous_period":
        if start.day == 1:
            span = months_spanned(start, end)
            new_start_year, new_start_month = _add_months(start.year, start.month, -span)
            new_end_year, new_end_month = _add_months(end.year, end.month, -span)
            last = _last_day(new_end_year, new_end_month)
            # A range ending on a month end keeps ending on the target month end.
            end_is_month_end = end.day == _last_day(end.year, end.month)
            day = last if end_is_month_end else min(end.day, last)
            return date(new_start_year, new_start_month, 1), date(new_end_year, new_end_month, day)
        days = (end - start).days + 1
        return start - timedelta(days=days), end - timedelta(days=days)
    raise ValueError(f"Unknown comparison mode: {mode}")


def column_key(d: date, columns: str) -> str:
    """Column key of a date: YYYY-MM (month), YYYY-T<n> (quarter) or YYYY (year)."""
    if columns == "month":
        return f"{d.year}-{d.month:02d}"
    if columns == "quarter":
        return f"{d.year}-T{(d.month - 1) // 3 + 1}"
    if columns == "year":
        return str(d.year)
    raise ValueError(f"Unknown columns: {columns}")


def column_label(key: str, columns: str) -> str:
    """Display label of a column key: MM/YYYY, T<n> YYYY or YYYY."""
    if columns == "month":
        year, month = key.split("-")
        return f"{month}/{year}"
    if columns == "quarter":
        year, quarter = key.split("-")
        return f"{quarter} {year}"
    if columns == "year":
        return key
    raise ValueError(f"Unknown columns: {columns}")


def column_range(key: str, columns: str) -> tuple[date, date]:
    """First and last day of a time column key (the inverse of column_key)."""
    if columns == "month":
        year, month = (int(part) for part in key.split("-"))
        return date(year, month, 1), _month_end(year, month)
    if columns == "quarter":
        year, quarter = key.split("-T")
        first = (int(quarter) - 1) * 3 + 1
        return date(int(year), first, 1), _month_end(int(year), first + 2)
    if columns == "year":
        return date(int(key), 1, 1), date(int(key), 12, 31)
    raise ValueError(f"Unknown columns: {columns}")


def time_column_keys(start: date, end: date, columns: str) -> list[str]:
    """Every column key covering the range, in chronological order."""
    keys: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        key = column_key(date(year, month, 1), columns)
        if not keys or keys[-1] != key:
            keys.append(key)
        year, month = _add_months(year, month, 1)
    return keys
