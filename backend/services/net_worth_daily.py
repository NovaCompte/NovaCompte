"""Net worth day by day (Etats, Patrimoine, step "Jour"): the curve, the operations that explain it, the CSV.

The three are read from one ledger, a list of dated lines with an amount: the curve is the
running sum of the lines, the list shows them with that sum. So the balance after the last line
of a day is always the value of the curve that day.
"""

import csv
import io
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, Optional

from sqlmodel import Session, func, select

from backend.models import Account, InstrumentPrice, Person, PortfolioOperation, Transaction
from backend.services.balances import portfolio_values
from backend.services.csv_format import CSV_BOM, CSV_DELIMITER, CSV_NEWLINE, csv_number, csv_text
from backend.services.currencies import MAIN_CURRENCY
from backend.services.loans_service import share_by_account, sync_once_a_day
from backend.services.net_worth import (
    OWN_ACCOUNTS,
    AccountChoice,
    GroupBy,
    check_range,
    group_of,
    named_accounts,
    net_worth_series,
    networth_accounts,
    ordered_series,
)

Step = Literal["month", "day"]

ONE_DAY = timedelta(days=1)
ZERO = Decimal(0)
LABELS = {
    "opening": "Ouverture du compte",
    "securities": "Titres : variation de valeur",
    "closing": "Compte clôturé",
}
"""Lines that are not operations. Within a day: opening, operations, securities, closing."""
KIND_ORDER = {"opening": 0, "transaction": 1, "securities": 2, "closing": 3}


@dataclass(frozen=True)
class Line:
    """One change of the balance of an account. amount is what it weighs: half for a loan at 50 %."""

    day: date
    kind: str
    account_id: int
    amount: Decimal
    label: str
    transaction_id: Optional[int] = None


@dataclass(frozen=True)
class Ledger:
    """What happened to some accounts between two days.

    initial is the balance of each account at the end of the day before the period, for those
    that counted then. active gives, for each account that counts at some time, its first day
    and the day it stops counting (None: it still does).
    """

    accounts: dict[int, Account]
    shares: dict[int, float]
    initial: dict[int, Decimal]
    lines: list[Line]
    active: dict[int, tuple[date, Optional[date]]]
    currency: str
    other_currencies: list[str]


def _decimal(value: Optional[float]) -> Decimal:
    """An amount read from the base, without the noise a float sum leaves past the cents."""
    return Decimal(str(round(value or 0.0, 4)))


def _cents(value: Decimal) -> float:
    """Amount to show, in cents, never "-0"."""
    return round(float(value), 2) + 0.0


def _last_days(session: Session) -> dict[int, date]:
    """Day of the last operation of each account, securities included."""
    last: dict[int, date] = {}
    for model in (Transaction, PortfolioOperation):
        for account_id, day in session.exec(
            select(model.account_id, func.max(model.date)).group_by(model.account_id)
        ).all():
            last[account_id] = max(day, last.get(account_id, day))
    return last


def _active_periods(session: Session, accounts: list[Account]) -> dict[int, tuple[date, Optional[date]]]:
    """First day of each account, and the day it stops counting when it is closed.

    A closed account counts up to the day of its last operation and never today, so that today's
    total is the one of the Summary (open accounts only). Never used, it does not count at all.
    """
    last_days = _last_days(session)
    today = date.today()
    active: dict[int, tuple[date, Optional[date]]] = {}
    for account in accounts:
        end = None
        if account.is_closed:
            if account.id not in last_days:
                continue
            end = min(last_days[account.id] + ONE_DAY, today)
            if end <= account.opening_date:
                continue
        active[account.id] = (account.opening_date, end)
    return active


def _securities_days(session: Session, date_from: date, date_to: date) -> set[date]:
    """Days of the period on which the value of some securities may change: a price or an operation."""
    days: set[date] = set()
    for model in (InstrumentPrice, PortfolioOperation):
        days.update(
            session.exec(select(model.date).where(model.date >= date_from, model.date <= date_to).distinct()).all()
        )
    return days


def build_ledger(
    session: Session,
    date_from: date,
    date_to: date,
    choice: AccountChoice = OWN_ACCOUNTS,
) -> Ledger:
    """Ledger of the period, for the chosen accounts.

    The balance of an account starts on its opening date, with its opening balance and whatever
    was dated before: a single "opening" line. The value of the securities is not read on each
    day but on those where it may change, and gives one line per account when it did.
    Raises ValidationError when date_from > date_to.
    """
    check_range(date_from, date_to)
    sync_once_a_day(session)
    accounts, currency, other_currencies = networth_accounts(session, choice)
    active = _active_periods(session, accounts)
    active = {key: (start, end) for key, (start, end) in active.items() if start <= date_to}
    shares = share_by_account(session)
    weight = {account_id: Decimal(str(shares.get(account_id, 1))) for account_id in active}

    # The balance an account starts with is read the day before it enters the period.
    base_day = {account_id: max(start, date_from) - ONE_DAY for account_id, (start, _) in active.items()}
    days = sorted(_securities_days(session, date_from, date_to) | set(base_day.values()))
    values = portfolio_values(session, days)

    base: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for account_id, amount in session.exec(
        select(Transaction.account_id, func.sum(Transaction.amount))
        .where(Transaction.date < date_from)
        .group_by(Transaction.account_id)
    ).all():
        base[account_id] += _decimal(amount)

    lines: list[Line] = []
    for row in session.exec(
        select(Transaction.id, Transaction.account_id, Transaction.date, Transaction.amount, Transaction.payee)
        .where(Transaction.date >= date_from, Transaction.date <= date_to)
    ).all():
        if row.account_id not in active:
            continue
        start, end = active[row.account_id]
        if row.date < start:
            base[row.account_id] += _decimal(row.amount)
        elif end is None or row.date <= end:
            # On the day it leaves: only the operations of an account closed today.
            amount = _decimal(row.amount) * weight[row.account_id]
            lines.append(Line(row.date, "transaction", row.account_id, amount, row.payee or "", row.id))

    initial: dict[int, Decimal] = {}
    by_id = {account.id: account for account in accounts if account.id in active}
    for account_id, account in by_id.items():
        start, end = active[account_id]
        worth = values.get(account_id)
        opening = _decimal(account.opening_balance) + base[account_id]
        if worth:
            opening += _decimal(worth[bisect_left(days, base_day[account_id])])
        opening *= weight[account_id]
        if start >= date_from:
            if opening:
                lines.append(Line(start, "opening", account_id, opening, LABELS["opening"]))
        elif end is None or end >= date_from:
            initial[account_id] = opening
        else:
            continue  # closed before the period
        if not worth:
            continue
        for index in range(bisect_left(days, base_day[account_id]) + 1, len(days)):
            change = (_decimal(worth[index]) - _decimal(worth[index - 1])) * weight[account_id]
            if change and (end is None or days[index] < end or days[index] == end == date.today()):
                lines.append(Line(days[index], "securities", account_id, change, LABELS["securities"]))

    leftover: dict[int, Decimal] = defaultdict(lambda: ZERO, initial)
    for line in lines:
        leftover[line.account_id] += line.amount
    for account_id, (_, end) in active.items():
        if end is not None and date_from <= end <= date_to and leftover[account_id]:
            lines.append(Line(end, "closing", account_id, -leftover[account_id], LABELS["closing"]))

    rank = {account_id: index for index, account_id in enumerate(by_id)}
    lines.sort(key=lambda line: (line.day, KIND_ORDER[line.kind], line.transaction_id or 0, rank[line.account_id]))
    return Ledger(by_id, shares, initial, lines, active, currency, other_currencies)


def daily_series(
    session: Session,
    date_from: date,
    date_to: date,
    group_by: GroupBy,
    choice: AccountChoice = OWN_ACCOUNTS,
) -> dict:
    """The net worth at the end of each day where it changes, in the shape of net_worth_series.

    Both ends of the period always have a point. A day without a point has the values of the
    point before it: they are not sent, a long period of many accounts would be heavy.
    """
    ledger = build_ledger(session, date_from, date_to, choice)
    names = {person.id: person.name for person in session.exec(select(Person)).all()}
    groups = {account_id: group_of(account, group_by, names) for account_id, account in ledger.accounts.items()}

    by_day: dict[date, list[Line]] = defaultdict(list)
    for line in ledger.lines:
        by_day[line.day].append(line)
    days = {date_from, date_to, *by_day}
    for bounds in ledger.active.values():
        days.update(day for day in bounds if day is not None and date_from <= day <= date_to)

    balances: dict[int, Decimal] = defaultdict(lambda: ZERO, ledger.initial)
    labels: dict[str, str] = {}
    counted: set[int] = set()
    points = []
    for day in sorted(days):
        for line in by_day.get(day, ()):
            balances[line.account_id] += line.amount
        values: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for account_id, (start, end) in ledger.active.items():
            if start <= day and (end is None or day < end):
                counted.add(account_id)
                key, labels[key] = groups[account_id]
                values[key] += balances[account_id]
        total = _cents(sum(values.values(), ZERO))
        shown = {"total": total} if group_by == "total" else {key: _cents(value) for key, value in values.items()}
        points.append({"date": day.isoformat(), "values": shown, "total": total})
    return {
        "series": ordered_series(group_by, labels),
        "points": points,
        "accounts": named_accounts(list(ledger.accounts.values()), counted),
        "currency": ledger.currency,
        "other_currencies": ledger.other_currencies,
    }


def period_series(
    session: Session,
    date_from: date,
    date_to: date,
    step: Step,
    group_by: GroupBy,
    choice: AccountChoice = OWN_ACCOUNTS,
) -> dict:
    """The net worth view of a period: its points, the balance it starts from and the change.

    start is the balance of the evening before date_from. It is not a point: the first one is
    already the end of a month (or of the first day), and a change counted from it would leave
    out what happened before (C-332). Both steps read it from the ledger, like the review, so
    the change is the same everywhere.
    """
    series = daily_series if step == "day" else net_worth_series
    result = series(session, date_from, date_to, group_by, choice)
    start = _cents(sum(build_ledger(session, date_from, date_from, choice).initial.values(), ZERO))
    return {
        **result,
        "start": {"date": (date_from - ONE_DAY).isoformat(), "total": start},
        "change": round(result["points"][-1]["total"] - start, 2),
    }


def _rows(ledger: Ledger) -> tuple[Decimal, list[dict]]:
    """Balance before the first line, then every line with the balance after it."""
    balance = initial = sum(ledger.initial.values(), ZERO)
    rows = []
    for line in ledger.lines:
        balance += line.amount
        rows.append({
            "date": line.day.isoformat(),
            "kind": line.kind,
            "label": line.label,
            "account_id": line.account_id,
            "account_name": ledger.accounts[line.account_id].name,
            "share": ledger.shares.get(line.account_id),
            "amount": _cents(line.amount),
            "balance": _cents(balance),
            "transaction_id": line.transaction_id,
        })
    return initial, rows


def operations_page(
    session: Session,
    date_from: date,
    date_to: date,
    choice: AccountChoice = OWN_ACCOUNTS,
    offset: int = 0,
    limit: int = 100,
    day: Optional[date] = None,
) -> dict:
    """One page of the operations of the period, oldest first, each with the balance after it.

    initial_balance, final_balance and change are those of the whole period, whatever the page. day
    asks for the page that holds the first line on or after that day (the last page when there
    is none) instead of offset. share is only given for a loan not counted in full.
    """
    ledger = build_ledger(session, date_from, date_to, choice)
    initial, rows = _rows(ledger)
    if day is not None and rows:
        index = min(bisect_left(rows, day.isoformat(), key=lambda row: row["date"]), len(rows) - 1)
        offset = index // limit * limit
    elif offset >= len(rows):
        # Operations deleted since the page was opened: the last page, not an empty one.
        offset = max(len(rows) - 1, 0) // limit * limit
    start = _cents(initial)
    end = rows[-1]["balance"] if rows else start
    return {
        "rows": rows[offset:offset + limit],
        "total": len(rows),
        "offset": offset,
        "initial_balance": start,
        "final_balance": end,
        "change": round(end - start, 2),
        "currency": ledger.currency,
        "other_currencies": ledger.other_currencies,
    }


def _french_day(iso: str) -> str:
    """2026-12-05 as 05/12/2026, which Excel reads as a date."""
    return f"{date.fromisoformat(iso):%d/%m/%Y}"


def _with_currency(title: str, currency: str) -> str:
    """Column title, with the currency when it is not the euro."""
    return title if currency == MAIN_CURRENCY else f"{title} ({csv_text(currency)})"


def share_label(row: dict) -> str:
    """Account of a row, with the share of a loan that is not counted in full."""
    if row["share"] is None:
        return row["account_name"]
    percent = f"{row['share'] * 100:g}".replace(".", ",")
    return f"{row['account_name']} ({percent} %)"


def export_csv(
    session: Session,
    date_from: date,
    date_to: date,
    step: str,
    group_by: GroupBy,
    choice: AccountChoice = OWN_ACCOUNTS,
) -> str:
    """What the page shows under the curve, in full: the operations (step "day") or the month ends."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=CSV_DELIMITER, lineterminator=CSV_NEWLINE)
    if step == "day":
        ledger = build_ledger(session, date_from, date_to, choice)
        initial, rows = _rows(ledger)
        final = rows[-1]["balance"] if rows else _cents(initial)
        writer.writerow(["Date", "Libellé", "Compte", _with_currency("Montant", ledger.currency),
                         _with_currency("Solde", ledger.currency)])
        writer.writerow([_french_day(date_from.isoformat()), "Solde initial", "", "", csv_number(_cents(initial))])
        for row in rows:
            writer.writerow([_french_day(row["date"]), csv_text(row["label"]), csv_text(share_label(row)),
                             csv_number(row["amount"]), csv_number(row["balance"])])
        writer.writerow([_french_day(date_to.isoformat()), "Solde de fin", "", "", csv_number(final)])
        return CSV_BOM + buffer.getvalue()

    result = net_worth_series(session, date_from, date_to, group_by, choice)
    series = [] if group_by == "total" else result["series"]
    writer.writerow(["Date", *(csv_text(serie["label"]) for serie in series),
                     _with_currency("Total", result["currency"])])
    for point in result["points"]:
        writer.writerow([_french_day(point["date"]),
                         *(csv_number(point["values"].get(serie["key"])) for serie in series),
                         csv_number(point["total"])])
    return CSV_BOM + buffer.getvalue()
