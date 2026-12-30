"""Printable review (Etats tab, Bilan view): one period of the household on a few pages.

Adds almost no rule of its own. Net worth, income and expenses, securities, loans and followed payments come from the
services behind their own tabs, over the same accounts and the same dates, so a figure of the review is
always the figure of its tab. What is new: the explanation of the change in net worth (_explained), where the
money kept went (_kept), how long the savings would last (_cushion), and the securities compared with a reference
(portfolio_performance).
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import aliased
from sqlmodel import Session, func, or_, select

from backend.models import Account, Category, Instrument, Loan, LoanInstallment, Transaction
from backend.schemas import PivotParams
from backend.services import portfolio_service, subscriptions_service
from backend.services.loans_service import loan_status
from backend.services.net_worth import (
    AVAILABILITY_LABELS,
    OWN_ACCOUNTS,
    AccountChoice,
    check_range,
    net_worth_series,
    networth_accounts,
)
from backend.services.net_worth_daily import daily_series
from backend.services.periods import shift_range
from backend.services.pivot import filtered_lines, run_pivot
from backend.services.portfolio_gains import GainEvent, load_gain_data, load_gain_events
from backend.services.portfolio_performance import performances
from backend.services.recurring import recurring_key
from backend.services.suggestions_service import category_path

SECTIONS = ("net_worth", "cashflow", "largest", "subscriptions", "placements", "loans")
LARGEST = 10
"""Expenses listed one by one: enough for the exceptional ones, still short on paper."""
COMPARE_MARGIN = 45
"""Days: the first operation may come a little after the start of the period to compare with."""
YEARS = 5
"""Calendar years set side by side, the one of the end of the period included."""
MONTH_DAYS = 30.4375
MIN_CUSHION_DAYS = 28
"""A shorter period says nothing of a usual month."""


def build_review(
    session: Session,
    date_from: date,
    date_to: date,
    choice: AccountChoice = OWN_ACCOUNTS,
    today: date | None = None,
    reference_id: int | None = None,
) -> dict:
    """The review of a period; an end in the future is brought back to today.

    Returns {start, end, currency, other_currencies, compare, key, explained, kept, years, cushion, net_worth, cashflow,
    largest, subscriptions, placements, loans}. compare is the same period a year before, None when the accounts
    have no operation from its start. Amounts are in display sign (an expense is positive) and in one currency.
    reference_id: the security the others are compared with, None for their average.
    Raises ValidationError when the period is empty.
    """
    today = today or date.today()
    end = min(date_to, today)
    check_range(date_from, end)
    accounts, currency, other_currencies = networth_accounts(session, choice)
    ids = [account.id for account in accounts]

    worth = _net_worth(session, date_from, end, choice, accounts)
    cashflow = _cashflow(session, date_from, end, ids, today)
    data = load_gain_data(session)
    events = load_gain_events(session, date_from, end, ids, data)
    gains = _gains(events)
    subscriptions = _subscriptions(session, end, set(ids))
    loans = _loans(session, date_from, end, set(ids))
    income, expense = cashflow["income"]["total"], cashflow["expense"]["total"]
    compare = cashflow.pop("compare")
    key = {
        "net_worth_start": worth["start"], "net_worth_end": worth["end"], "change": worth["change"],
        "income": income, "expense": expense, "left": round(income - expense, 2),
        "left_rate": _rate(income - expense, income),
        "before": None if compare is None else {
            "income": cashflow["income"]["compare_total"], "expense": cashflow["expense"]["compare_total"],
            "left": round(cashflow["income"]["compare_total"] - cashflow["expense"]["compare_total"], 2),
        },
    }
    explained = _explained(key, sum(gains.values()))
    placements = _placements(session, date_from, end, accounts, gains, worth)
    placements.update(performances(
        data, events, _security_incomes(session, date_from, end, ids),
        {row.id: row for row in session.exec(select(Instrument)).all()}, set(ids), date_from, end, reference_id))
    held = placements.pop("since")
    for title in placements["titles"]:
        title.update(held.get(title["instrument_id"], {"value": None, "since": None}))
    return {
        "start": date_from.isoformat(),
        "end": end.isoformat(),
        "currency": currency,
        "other_currencies": other_currencies,
        "compare": compare,
        "key": key,
        "explained": explained,
        "kept": _kept(worth, gains, explained["other"]),
        "years": _years(session, end, ids, choice, today, worth["end"]),
        "cushion": _cushion(session, date_from, end, accounts, worth, key, subscriptions, loans, currency),
        "net_worth": worth,
        "cashflow": cashflow,
        "largest": _largest(session, date_from, end, ids),
        "subscriptions": subscriptions,
        "placements": placements,
        "loans": loans,
    }


def _rate(part: float, whole: float) -> float | None:
    """Percentage with one decimal, None when there is nothing to compare with."""
    return round(part / whole * 100, 1) if whole > 0 else None


def _explained(key: dict, gains: float) -> dict:
    """Why the net worth changed: what is left of the income, the securities, and the rest.

    The rest is what is neither income nor expense: a transfer to an account left out (a joint account), the
    capital of a loan taken or repaid by someone else, an account that opened with a balance.
    """
    gains = round(gains, 2)
    return {"left": key["left"], "gains": gains, "other": round(key["change"] - key["left"] - gains, 2)}


def _kept(worth: dict, gains: dict[int, float], other: float) -> list[dict]:
    """Where the money kept (income minus expenses) went, by availability: the change of each group without the gains of its securities.

    {group, amount}, the largest first. The other movements of _explained did not come from the income: they are given back
    under the group "other", so that the lines always add up to the money kept.
    """
    amounts = {row["group"]: row["change"] for row in worth["groups"]}
    for account in worth["accounts"]:
        amounts[account["group"]] -= gains.get(account["account_id"], 0.0)
    amounts["other"] = -other
    rows = [{"group": group, "amount": round(amount, 2)} for group, amount in amounts.items() if abs(amount) >= 0.005]
    return sorted(rows, key=lambda row: -row["amount"])


def _years(session: Session, end: date, ids: list[int], choice: AccountChoice, today: date, worth_end: float) -> list[dict]:
    """Income, expenses, money kept and net worth of the last calendar years, up to the end of the period.

    {year, end, income, expense, left, left_rate, net_worth}, the oldest first. A year the accounts do not cover from its
    start is left out, except the last one.
    """
    first = session.exec(select(func.min(Transaction.date)).where(Transaction.account_id.in_(ids))).one()
    if first is None:
        return []
    years = [year for year in range(end.year - YEARS + 1, end.year + 1)
             if year == end.year or first <= date(year, 1, 1) + timedelta(days=COMPARE_MARGIN)]
    start = date(years[0], 1, 1)
    result = run_pivot(session, _params(start, end, ids, columns="year"), today)
    totals = {section["key"]: section["column_totals"] for section in result["sections"]}
    points = {point["date"]: point["total"] for point in net_worth_series(session, start, end, "total", choice)["points"]}
    rows = []
    for year in years:
        income, expense = (round(totals.get(name, {}).get(str(year), 0.0), 2) for name in ("income", "expense"))
        last = min(date(year, 12, 31), end)
        rows.append({
            "year": year, "end": last.isoformat(), "income": income, "expense": expense, "left": round(income - expense, 2),
            "left_rate": _rate(income - expense, income),
            "net_worth": worth_end if year == end.year else round(float(points.get(last.isoformat(), 0.0)), 2),
        })
    return rows


def _paid_out(session: Session, start: date, end: date, accounts: list[Account]) -> float:
    """Money that left the accounts without being an expense: what paid a loan, and what went to an account not counted here.

    The payment of a loan is one transfer, capital, interest and insurance together, while the interest and the insurance are
    expenses written on the loan account: they are taken off here, or they would count twice. What comes back
    from an account not counted (a joint account) is deducted; a loan received is not, it is no refund.
    """
    ids = {account.id for account in accounts}
    debts = {account.id for account in accounts if account.availability == "debt"}
    mirror = aliased(Transaction)
    rows = session.exec(
        select(Transaction.amount, func.coalesce(mirror.account_id, Transaction.transfer_target_account_id))
        .outerjoin(mirror, mirror.id == Transaction.linked_transaction_id)
        .where(Transaction.is_transfer.is_(True), Transaction.date >= start, Transaction.date <= end,
               Transaction.account_id.in_(ids - debts))
    ).all()
    paid = -sum(amount for amount, target in rows if target is not None and (target not in ids or (target in debts and amount < 0)))
    charged = session.exec(
        select(func.sum(Transaction.amount)).where(
            Transaction.account_id.in_(debts), Transaction.date >= start, Transaction.date <= end,
            or_(Transaction.loan_part == "interest", Transaction.loan_part == "insurance"))
    ).one() or 0.0
    return paid + charged


def _cushion(
    session: Session, start: date, end: date, accounts: list[Account], worth: dict, key: dict, subscriptions: dict, loans: dict, currency: str
) -> dict | None:
    """How long the available savings would last at the pace of the period, and what each month costs whatever happens.

    {available, monthly_out, months, monthly_income, installments, followed, fixed}. monthly_out is all that left the
    accounts: expenses, loans, money sent to an account not counted here. available and months are None when no account
    is marked as available savings. None for a period shorter than a month.
    """
    days = (end - start).days + 1
    if days < MIN_CUSHION_DAYS:
        return None
    months = days / MONTH_DAYS
    out = round((key["expense"] + _paid_out(session, start, end, accounts)) / months, 2)
    available = next((row["end"] for row in worth["groups"] if row["group"] == "immediate"), None)
    installments = round(sum((row["installment"] or 0.0) * row["share"] for row in loans["items"]), 2)
    followed = next((row["monthly"] for row in subscriptions["totals"] if row["currency"] == currency), 0.0)
    return {
        "available": available, "monthly_out": out,
        "months": round(available / out, 1) if available is not None and out > 0 else None,
        "monthly_income": round(key["income"] / months, 2), "installments": installments, "followed": followed,
        "fixed": round(installments + followed, 2),
    }


def _net_worth(session: Session, start: date, end: date, choice: AccountChoice, accounts: list[Account]) -> dict:
    """Net worth from the evening before the period to its last day: curve, accounts, and their total by
    availability (group: its key, "none" when the account has none)."""
    series = daily_series(session, start - timedelta(days=1), end, "account", choice)
    first, last = series["points"][0], series["points"][-1]
    rows, groups = [], {}
    for account in accounts:
        number = f"acct:{account.id}"
        if number not in first["values"] and number not in last["values"]:
            continue
        before, after = float(first["values"].get(number, 0)), float(last["values"].get(number, 0))
        if not before and not after:
            continue
        group = account.availability if account.availability in AVAILABILITY_LABELS else "none"
        rows.append({"account_id": account.id, "name": account.name, "group": group,
                     "start": before, "end": after, "change": round(after - before, 2)})
        total = groups.setdefault(group, {"group": group, "start": 0.0, "end": 0.0})
        total["start"] += before
        total["end"] += after
    order = [*AVAILABILITY_LABELS, "none"]
    for total in groups.values():
        total.update(start=round(total["start"], 2), end=round(total["end"], 2), change=round(total["end"] - total["start"], 2))
    return {
        "start": float(first["total"]), "end": float(last["total"]),
        "change": round(float(last["total"]) - float(first["total"]), 2),
        "points": [{"date": point["date"], "total": float(point["total"])} for point in series["points"]],
        "accounts": sorted(rows, key=lambda row: order.index(row["group"])),
        "groups": sorted(groups.values(), key=lambda row: order.index(row["group"])),
    }


def _params(start: date, end: date, ids: list[int], **options) -> PivotParams:
    """Report on the accounts of the review; transfers are left out, small rows kept."""
    return PivotParams(period="custom", date_from=start, date_to=end, account_ids=ids, small_threshold_pct=0, **options)


def _cashflow(session: Session, start: date, end: date, ids: list[int], today: date) -> dict:
    """Income and expenses by category and by month, with the same period a year before when it is known."""
    result = run_pivot(session, _params(start, end, ids, compare="previous_year"), today)
    before = shift_range(start, end, "previous_year")
    # A year that only holds its last weeks would show huge increases: the accounts must have been used from its start.
    first = session.exec(select(func.min(Transaction.date)).where(Transaction.account_id.in_(ids))).one()
    known = first is not None and first <= before[0] + timedelta(days=COMPARE_MARGIN)
    sections = {section["key"]: section for section in result["sections"]}
    empty = {"total": 0.0, "compare_total": 0.0, "rows": [], "column_totals": {}}
    sides = {}
    for name in ("income", "expense"):
        section = sections.get(name, empty)
        sides[name] = {
            "total": section["total"],
            "compare_total": section["compare_total"] if known else None,
            "rows": [
                {"key": row["key"], "label": row["label"], "level": row["level"], "parent_key": row["parent_key"], "total": row["total"],
                 "compare_total": row["compare_total"] if known else None, "share": _rate(row["total"], section["total"])}
                for row in section["rows"]
            ],
        }
    months = [
        {"key": column["key"], "label": column["label"],
         "income": sections.get("income", empty)["column_totals"].get(column["key"], 0.0),
         "expense": sections.get("expense", empty)["column_totals"].get(column["key"], 0.0)}
        for column in result["columns"]
    ]
    return {**sides, "months": months, "compare": {"start": before[0].isoformat(), "end": before[1].isoformat()} if known else None}


def _payee_name(payee: str) -> str:
    """A label written by the bank, in capitals, made readable ("CB GARAGE MOULIN" gives "Garage Moulin"); any other is left as it is."""
    key = recurring_key(payee) if payee.isupper() else ""
    # Two letters are what is left of a label without a name ("CB 1234").
    return subscriptions_service.display_name(key) if len(key) > 2 else payee


def _largest(session: Session, start: date, end: date, ids: list[int]) -> list[dict]:
    """The largest expenses one by one, the lines of a split operation added up again."""
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    names = dict(session.exec(select(Account.id, Account.name)).all())
    found: dict[int, dict] = {}
    for line in filtered_lines(session, _params(start, end, ids, direction="expense"), start, end):
        row = found.setdefault(line.transaction_id, {
            "date": line.date.isoformat(), "payee": line.payee, "name": _payee_name(line.payee), "account": names.get(line.account_id, ""), "amount": 0.0, "parts": set()})
        row["amount"] -= line.amount
        row["parts"].add(line.category_id)
    result = []
    for row in sorted(found.values(), key=lambda row: (-row["amount"], row["date"]))[:LARGEST]:
        parts = row.pop("parts")
        category = categories.get(next(iter(parts))) if len(parts) == 1 else None
        result.append({**row, "amount": round(row["amount"], 2), "category": category_path(category, categories) if category else None})
    return result


def _subscriptions(session: Session, end: date, ids: set[int]) -> dict:
    """Payments the user follows, taken from the accounts of the review, as they stood at the end of the period.

    One cancelled since was still running then: it is part of a review of that time.
    """
    data = subscriptions_service.overview(session, today=end, account_ids=ids)
    items = [item for item in [*data["items"], *data["ended"]] if item["state"] in ("ok", "late")]
    items.sort(key=lambda item: (-item["yearly"], item["name"]))
    fields = ("name", "kind", "rhythm", "currency", "amount", "yearly", "steady", "evolution", "next_date")
    return {
        "items": [
            {**{field: item[field] for field in fields}, "change": item["changes"][-1] if item["changes"] else None} for item in items
        ],
        "totals": subscriptions_service.totals(items),
    }


def _gains(events: list[GainEvent]) -> dict[int, float]:
    """Gain or loss of the securities over the period, by account."""
    gains: dict[int, Decimal] = {}
    for event in events:
        gains[event.account_id] = gains.get(event.account_id, Decimal(0)) + event.effect
    return {account_id: float(value) for account_id, value in gains.items()}


def _security_incomes(session: Session, start: date, end: date, ids: list[int]) -> list[Transaction]:
    """Dividends and interest of the securities over the period, and the fees paid in cash that name one (negative)."""
    return session.exec(select(Transaction).where(
        Transaction.account_id.in_(ids), Transaction.instrument_id.is_not(None), Transaction.is_transfer.is_(False),
        Transaction.date >= start, Transaction.date <= end)).all()


def _placements(session: Session, start: date, end: date, accounts: list[Account], gains: dict[int, float], worth: dict) -> dict:
    """Accounts that hold securities at the end of the period: where their value comes from, and what they are made of.

    An account goes from start to total by what was paid in (paid, negative when more was taken out), the gain of
    its securities and their dividends (income). paid is the difference: fees that name no security are in it.
    kinds is the value held by kind of security, cash included. since is for build_review: by security, its value at the
    end and its gain since the purchase, dividends included (None when a cost is unknown).
    """
    incomes: dict[int, float] = {}
    for row in _security_incomes(session, start, end, [account.id for account in accounts]):
        incomes[row.account_id] = incomes.get(row.account_id, 0.0) + row.amount
    before = {row["account_id"]: row["start"] for row in worth["accounts"]}
    context = portfolio_service.portfolio_context(session)
    rows, kinds, since = [], {}, {}
    for account in accounts:
        if not account.has_portfolio or account.opening_date > end:
            continue
        held = portfolio_service.account_portfolio(session, account.id, as_of=end, context=context)
        if not held["lines"] and not gains.get(account.id):
            continue
        totals = held["totals"]
        gain, income, opening = gains.get(account.id, 0.0), incomes.get(account.id, 0.0), before.get(account.id, 0.0)
        rows.append({
            "account_id": account.id, "name": account.name, "start": opening, "total": float(held["total"]),
            "paid": round(float(held["total"]) - opening - gain - income, 2), "income": round(income, 2),
            "securities": float(totals["value"]), "cash": float(held["cash"]),
            "plus_value": None if totals["plus_value"] is None else float(totals["plus_value"]),
            "annual_return": None if totals["rt_annual"] is None else round(float(totals["rt_annual"]) * 100, 1),
            "period_gain": round(gain, 2),
        })
        kinds["cash"] = kinds.get("cash", 0.0) + float(held["cash"])
        for line in held["lines"]:
            kind, key = line["instrument"]["kind"], line["instrument"]["id"]
            kinds[kind] = kinds.get(kind, 0.0) + float(line["value"])
            whole = since.setdefault(key, {"value": 0.0, "since": 0.0})
            whole["value"] = round(whole["value"] + float(line["value"]), 2)
            unknown = line["plus_value"] is None or whole["since"] is None
            whole["since"] = None if unknown else round(whole["since"] + float(line["plus_value"]), 2)
    total = {field: round(sum(row[field] for row in rows), 2) for field in ("start", "paid", "income", "total", "period_gain")}
    return {"accounts": rows, **total, "kinds": {kind: round(value, 2) for kind, value in kinds.items() if value}, "since": since}


def _loans(session: Session, start: date, end: date, ids: set[int]) -> dict:
    """Loans still running during the period: capital left, and what was repaid and paid in interest over it.

    Figures are those of the whole loan; share says how much of it is counted in the net worth.
    """
    rows = []
    for loan in session.exec(select(Loan).order_by(Loan.id)).all():
        if loan.account_id not in ids or session.get(Account, loan.account_id).opening_date > end:
            continue
        due = session.exec(
            select(LoanInstallment).where(
                LoanInstallment.loan_id == loan.id, LoanInstallment.due_date >= start, LoanInstallment.due_date <= end)
        ).all()
        due = [row for row in due if loan.start_date is None or row.due_date > loan.start_date]
        status = loan_status(session, loan, end)
        if not due and not status["remaining"]:
            continue
        upcoming = status["next_installment"]
        rows.append({
            "name": status["name"], "share": float(loan.share), "remaining": float(status["remaining"]),
            "repaid": float(sum((row.principal for row in due), Decimal(0))),
            "interest": float(sum((row.interest + row.insurance for row in due), Decimal(0))),
            "installment": float(upcoming["amount"]) if upcoming else None,
            "end_date": status["end_date"].isoformat() if status["end_date"] else None,
            "paid_ratio": round(float(status["paid_ratio"]) * 100, 1),
        })
    return {"items": rows, "remaining": round(sum(row["remaining"] * row["share"] for row in rows), 2)}
