"""Pure loan amortization helpers: compute a schedule, parse and validate a bank table.

No database access here. Amounts, rates and payments are ``Decimal``; every
interest amount is rounded to the cent with ROUND_HALF_UP, like the bank does.
"""
import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
TOLERANCE = Decimal("0.01")


class ScheduleError(ValueError):
    """Invalid or inconsistent schedule.

    ``line`` is the 1-based index among data lines (header excluded), or None
    when the error does not concern a specific line.
    """

    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.line = line


@dataclass(frozen=True)
class Installment:
    """One schedule line. ``payment`` excludes insurance."""

    number: int
    due_date: date
    payment: Decimal
    principal: Decimal
    interest: Decimal
    insurance: Decimal
    remaining: Decimal


def _round(amount: Decimal) -> Decimal:
    """Round an amount to the cent, half up."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _monthly_rate(annual_rate: Decimal) -> Decimal:
    """Monthly rate from a nominal annual rate given in percent."""
    return annual_rate / 12 / 100


def add_months(day: date, months: int, anchor_day: int) -> date:
    """Return the date ``months`` months after ``day``, on ``anchor_day``.

    The anchor day is clamped to the last day of the target month. Working from
    the anchor rather than from the previous result avoids drift (31/01, 28/02,
    31/03 and not 28/03).
    """
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(anchor_day, last))


def monthly_payment(principal: Decimal, annual_rate: Decimal, term: int) -> Decimal:
    """Constant monthly payment (insurance excluded), rounded to the cent."""
    if term <= 0:
        raise ScheduleError("La durée doit être positive.")
    i = _monthly_rate(annual_rate)
    if i == 0:
        return _round(principal / term)
    return _round(principal * i / (1 - (1 + i) ** -term))


def present_value(payment: Decimal, annual_rate: Decimal, term: int) -> Decimal:
    """Outstanding capital for ``term`` remaining payments, to the cent.

    Closed formula on Decimal, quantized once at the end.
    """
    i = _monthly_rate(annual_rate)
    if i == 0:
        return _round(payment * term)
    return _round(payment * (1 - (1 + i) ** -term) / i)


def compute_schedule(principal: Decimal, annual_rate: Decimal, first_due: date, term: int,
                     payment: Decimal, insurance: Decimal, first_number: int = 1,
                     anchor_day: int | None = None) -> list[Installment]:
    """Build the amortization schedule for a given payment.

    The last line (or the first one that would drive the balance negative)
    repays exactly what remains, so its payment is remaining + interest.
    Raises ScheduleError when the payment cannot cover the first interest.

    ``anchor_day`` is the due day of the month (that of ``first_due`` by default). A schedule
    resumed midway passes the loan's: a first date clamped to the 28th of February would
    otherwise move every later installment to the 28th.
    """
    i = _monthly_rate(annual_rate)
    if term <= 0:
        raise ScheduleError("La durée doit être positive.")
    if payment <= _round(principal * i):
        raise ScheduleError("La mensualité est insuffisante pour rembourser le capital.")
    rows: list[Installment] = []
    remaining = principal
    for k in range(term):
        interest = _round(remaining * i)
        part = payment - interest
        pay = payment
        if k == term - 1 or part >= remaining:
            part = remaining
            pay = remaining + interest
        remaining = remaining - part
        rows.append(Installment(first_number + k, add_months(first_due, k, anchor_day or first_due.day),
                                pay, part, interest, insurance, remaining))
        if remaining == 0:
            break
    return rows


def _parse_number(cell: str, line: int) -> Decimal:
    """Parse a French-formatted amount (spaces, nbsp, euro sign, decimal comma)."""
    cleaned = re.sub(r"[\s  €]", "", cell).replace(",", ".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        value = None
    # "nan", "inf" and "Infinity" parse as Decimals but are never amounts.
    if value is None or not value.is_finite():
        raise ScheduleError(f"ligne {line} : nombre illisible « {cell.strip()} »", line)
    return value


def _is_number(cell: str) -> bool:
    """True when the cell holds a finite amount (used to tell a header from data)."""
    try:
        _parse_number(cell, 0)
    except ScheduleError:
        return False
    return True


def _parse_date(cell: str) -> date | None:
    """Parse DD/MM/YYYY or YYYY-MM-DD; None when the cell is not a date."""
    text = cell.strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _split_cells(row: str) -> list[str]:
    """Split a line on tabs, else semicolons, else runs of two or more spaces."""
    if "\t" in row:
        cells = row.split("\t")
    elif ";" in row:
        cells = row.split(";")
    else:
        cells = re.split(r"\s{2,}", row.strip())
    # A trailing tab or semicolon (Excel) leaves empty cells at the end: they are not columns.
    while len(cells) > 1 and not cells[-1].strip():
        cells.pop()
    return cells


def parse_schedule_text(text: str) -> list[Installment]:
    """Parse a pasted bank table into installments.

    Columns: date, payment, principal, interest, [insurance], remaining
    (5 columns means no insurance). A first line whose first cell is not a
    date is treated as a header and skipped only when none of its other cells
    is a number, so a data line with a typo in its date is reported, not lost.
    """
    lines = [raw for raw in text.splitlines() if raw.strip()]
    rows: list[Installment] = []
    for position, raw in enumerate(lines):
        cells = _split_cells(raw)
        due = _parse_date(cells[0])
        if due is None:
            if position == 0 and not any(_is_number(c) for c in cells[1:]):
                continue
            raise ScheduleError(f"ligne {len(rows) + 1} : date illisible « {cells[0].strip()} »",
                                len(rows) + 1)
        number = len(rows) + 1
        if len(cells) not in (5, 6):
            raise ScheduleError(f"ligne {number} : 5 ou 6 colonnes attendues, {len(cells)} trouvées", number)
        values = [_parse_number(c, number) for c in cells[1:]]
        if len(values) == 4:
            payment, part, interest, remaining = values
            insurance = Decimal("0")
        else:
            payment, part, interest, insurance, remaining = values
        rows.append(Installment(number, due, payment, part, interest, insurance, remaining))
    if not rows:
        raise ScheduleError("Aucune ligne de tableau trouvée.")
    return rows


def validate_schedule(rows: list[Installment]) -> None:
    """Check schedule coherence, raising ScheduleError with the faulty line.

    Checks per line: no negative amount, principal + interest equals the
    payment, dates strictly increase, and the remaining capital follows the
    previous line (tolerance 0.01 each). The first line's principal plus its
    remaining capital is the amount borrowed: it must be positive, or the loan
    would get a zero principal (and its repaid share a division by zero).
    """
    if not rows:
        raise ScheduleError("Le tableau est vide.")
    if rows[0].principal + rows[0].remaining <= 0:
        raise ScheduleError("ligne 1 : le capital emprunté (capital plus capital restant dû) doit être positif", 1)
    for index, row in enumerate(rows, start=1):
        if min(row.payment, row.principal, row.interest, row.insurance, row.remaining) < 0:
            raise ScheduleError(f"ligne {index} : montant négatif", index)
        if abs(row.principal + row.interest - row.payment) > TOLERANCE:
            raise ScheduleError(
                f"ligne {index} : capital et intérêts ne font pas la mensualité", index)
        if index > 1:
            previous = rows[index - 2]
            if row.due_date <= previous.due_date:
                raise ScheduleError(f"ligne {index} : les dates ne sont pas croissantes", index)
            if abs(previous.remaining - row.principal - row.remaining) > TOLERANCE:
                raise ScheduleError(
                    f"ligne {index} : le capital restant ne suit pas la ligne précédente", index)
