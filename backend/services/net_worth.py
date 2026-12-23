"""Net worth over time, for the Etats tab net worth view and the Summary balance history."""

import calendar
from collections import defaultdict
from datetime import date
from typing import Literal

from sqlmodel import Session, func, select

from backend.models import Account, Person, PortfolioOperation, Transaction
from backend.services.balances import portfolio_values
from backend.services.currencies import account_currency, user_currency
from backend.services.errors import ValidationError
from backend.services.loans_service import share_by_account, sync_once_a_day

GroupBy = Literal["total", "account", "person", "availability"]

AVAILABILITY_LABELS = {
    "daily": "Compte courant",
    "immediate": "Épargne disponible",
    "locked": "Épargne bloquée",
    "invested": "Investissements",
    "debt": "Dettes",
}
NO_AVAILABILITY_LABEL = "Non renseigné"
NO_PERSON_LABEL = "(sans personne)"


def _month_end(year: int, month: int) -> date:
    """Last day of the given month as a date."""
    return date(year, month, calendar.monthrange(year, month)[1])


def _point_dates(date_from: date, date_to: date) -> list[date]:
    """Every month end inside [date_from, date_to], plus date_to itself when it is not a month end."""
    points: list[date] = []
    year, month = date_from.year, date_from.month
    while (year, month) <= (date_to.year, date_to.month):
        month_end = _month_end(year, month)
        if date_from <= month_end <= date_to:
            points.append(month_end)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if not points or points[-1] != date_to:
        points.append(date_to)
    return points


def _group_of(
    account: Account, group_by: GroupBy, person_names: dict[int, str]
) -> tuple[str, str]:
    """Series key and label of an account for the account, person or availability grouping."""
    if group_by == "account":
        return f"acct:{account.id}", account.name
    if group_by == "person":
        if account.person_id is None:
            return "person:none", NO_PERSON_LABEL
        return f"person:{account.person_id}", person_names.get(account.person_id, NO_PERSON_LABEL)
    if account.availability is None:
        return "avail:none", NO_AVAILABILITY_LABEL
    return (
        f"avail:{account.availability}",
        AVAILABILITY_LABELS.get(account.availability, account.availability),
    )


def net_worth_series(
    session: Session, date_from: date, date_to: date, group_by: GroupBy, include_tracked: bool = False
) -> dict:
    """Balance at each point date, in total or split by account, person or availability.

    A point counts the balance at the end of its month (monthly sums are compared on YYYY-MM),
    and skips accounts opened after the point. A closed account counts only up to the month
    of its last transaction or securities operation: its past balance is part of the history, but it no longer
    weighs on later points (a closed account may keep a leftover balance in Money), nor on
    the current month, so the last point equals the Summary total (open accounts only).
    Accounts flagged tracked_separately (joint account, a child's account) are not the user's
    money: they are left out, as in the Summary, unless include_tracked is true.
    The point of the current month is the net worth of today: an operation dated later does
    not weigh in it (later months, when asked for, do include it).
    Only accounts in one currency are added (euros, see currencies.user_currency), named in
    "currency"; the currencies left out are listed in other_currencies.
    Raises ValidationError when date_from > date_to. The loans' generated operations are
    brought up to date first (once a day), like the Summary.
    """
    if date_from > date_to:
        raise ValidationError(
            "date_from must not be after date_to",
            "date_from ne doit pas être postérieure à date_to",
        )
    sync_once_a_day(session)

    query = select(Account).order_by(Account.sort_order, Account.id)
    if not include_tracked:
        query = query.where(Account.tracked_separately.is_(False))
    every_account = session.exec(query).all()
    main_currency = user_currency(session)
    accounts = [account for account in every_account if account_currency(account) == main_currency]
    other_currencies = sorted(
        {account_currency(account) for account in every_account if not account.is_closed} - {main_currency}
    )
    today = date.today()
    current_month = today.strftime("%Y-%m")
    person_names = {person.id: person.name for person in session.exec(select(Person)).all()}

    month_column = func.strftime("%Y-%m", Transaction.date)
    rows = session.exec(
        select(Transaction.account_id, month_column, func.sum(Transaction.amount))
        .where(Transaction.date <= date_to)
        .group_by(Transaction.account_id, month_column)
    ).all()
    monthly_sums: dict[int, dict[str, float]] = defaultdict(dict)
    for account_id, month, amount_sum in rows:
        monthly_sums[account_id][month] = amount_sum or 0.0

    # Operations of the current month dated after today, taken back from that month's point.
    upcoming: dict[int, float] = dict(
        session.exec(
            select(Transaction.account_id, func.sum(Transaction.amount))
            .where(
                Transaction.date > today,
                Transaction.date <= min(date_to, _month_end(today.year, today.month)),
            )
            .group_by(Transaction.account_id)
        ).all()
    )

    last_month: dict[int, str] = {
        account_id: month
        for account_id, month in session.exec(
            select(Transaction.account_id, func.max(month_column)).group_by(Transaction.account_id)
        ).all()
    }

    for account_id, last in session.exec(
        select(PortfolioOperation.account_id, func.max(PortfolioOperation.date)).group_by(
            PortfolioOperation.account_id
        )
    ).all():
        last_month[account_id] = max(last_month.get(account_id, ""), last.strftime("%Y-%m"))

    # A loan taken for a share only weighs that share here (its own account keeps the full capital).
    shares = share_by_account(session)
    labels: dict[str, str] = {}
    points: list[dict] = []
    point_dates = _point_dates(date_from, date_to)
    securities = portfolio_values(
        session,
        [min(day, today) if day.strftime("%Y-%m") == current_month else day for day in point_dates],
    )
    for index, point_date in enumerate(point_dates):
        point_month = point_date.strftime("%Y-%m")
        raw_values: dict[str, float] = defaultdict(float)
        raw_total = 0.0
        for account in accounts:
            if account.opening_date > point_date:
                continue
            if account.is_closed and (
                point_month >= current_month or point_month > last_month.get(account.id, "")
            ):
                continue
            account_sums = monthly_sums.get(account.id, {})
            balance = account.opening_balance + sum(
                amount for month, amount in account_sums.items() if month <= point_month
            )
            if point_month == current_month:
                balance -= upcoming.get(account.id) or 0.0
            if account.id in securities:
                balance += securities[account.id][index]
            balance *= shares.get(account.id, 1.0)
            raw_total += balance
            if group_by != "total":
                key, label = _group_of(account, group_by, person_names)
                labels[key] = label
                raw_values[key] += balance
        values = {key: round(value, 2) for key, value in raw_values.items()}
        if group_by == "total":
            values = {"total": round(raw_total, 2)}
        points.append(
            {"date": point_date.isoformat(), "values": values, "total": round(raw_total, 2)}
        )

    if group_by == "total":
        series = [{"key": "total", "label": "Total"}]
    else:
        series = [
            {"key": key, "label": label}
            for key, label in sorted(labels.items(), key=lambda item: (item[1], item[0]))
        ]
    return {
        "series": series,
        "points": points,
        "currency": main_currency,
        "other_currencies": other_currencies,
    }
