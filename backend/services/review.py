"""Printable review (Etats tab, Bilan view): one period of the household on a few pages.

Adds no rule of its own. Net worth, income and expenses, securities, loans and followed payments come from the
services behind their own tabs, over the same accounts and the same dates, so a figure of the review is
always the figure of its tab. What is new is the explanation of the change in net worth (_explained).
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session, func, select

from backend.models import Account, Category, Loan, LoanInstallment, Transaction
from backend.schemas import PivotParams
from backend.services import portfolio_service, subscriptions_service
from backend.services.loans_service import loan_status
from backend.services.net_worth import (
    AVAILABILITY_LABELS,
    OWN_ACCOUNTS,
    AccountChoice,
    check_range,
    networth_accounts,
)
from backend.services.net_worth_daily import daily_series
from backend.services.periods import shift_range
from backend.services.pivot import filtered_lines, run_pivot
from backend.services.portfolio_gains import load_gain_events
from backend.services.suggestions_service import category_path

SECTIONS = ("net_worth", "cashflow", "largest", "subscriptions", "placements", "loans")
LARGEST = 10
"""Expenses listed one by one: enough for the exceptional ones, still short on paper."""
COMPARE_MARGIN = 45
"""Days: the first operation may come a little after the start of the period to compare with."""


def build_review(
    session: Session,
    date_from: date,
    date_to: date,
    choice: AccountChoice = OWN_ACCOUNTS,
    today: date | None = None,
) -> dict:
    """The review of a period; an end in the future is brought back to today.

    Returns {start, end, currency, other_currencies, compare, key, explained, net_worth, cashflow, largest,
    subscriptions, placements, loans}. compare is the same period a year before, None when the accounts
    have no operation from its start. Amounts are in display sign (an expense is positive) and in one currency.
    Raises ValidationError when the period is empty.
    """
    today = today or date.today()
    end = min(date_to, today)
    check_range(date_from, end)
    accounts, currency, other_currencies = networth_accounts(session, choice)
    ids = [account.id for account in accounts]

    worth = _net_worth(session, date_from, end, choice, accounts)
    cashflow = _cashflow(session, date_from, end, ids, today)
    gains = _gains(session, date_from, end, ids)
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
    return {
        "start": date_from.isoformat(),
        "end": end.isoformat(),
        "currency": currency,
        "other_currencies": other_currencies,
        "compare": compare,
        "key": key,
        "explained": _explained(key, sum(gains.values())),
        "net_worth": worth,
        "cashflow": cashflow,
        "largest": _largest(session, date_from, end, ids),
        "subscriptions": _subscriptions(session, end, set(ids)),
        "placements": _placements(session, end, accounts, gains),
        "loans": _loans(session, date_from, end, set(ids)),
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


def _largest(session: Session, start: date, end: date, ids: list[int]) -> list[dict]:
    """The largest expenses one by one, the lines of a split operation added up again."""
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    names = dict(session.exec(select(Account.id, Account.name)).all())
    found: dict[int, dict] = {}
    for line in filtered_lines(session, _params(start, end, ids, direction="expense"), start, end):
        row = found.setdefault(line.transaction_id, {
            "date": line.date.isoformat(), "payee": line.payee, "account": names.get(line.account_id, ""), "amount": 0.0, "parts": set()})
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


def _gains(session: Session, start: date, end: date, ids: list[int]) -> dict[int, float]:
    """Gain or loss of the securities over the period, by account."""
    gains: dict[int, Decimal] = {}
    for event in load_gain_events(session, start, end, ids):
        gains[event.account_id] = gains.get(event.account_id, Decimal(0)) + event.effect
    return {account_id: float(value) for account_id, value in gains.items()}


def _placements(session: Session, end: date, accounts: list[Account], gains: dict[int, float]) -> dict:
    """Accounts that hold securities at the end of the period: value, gain since the purchase, gain of the period."""
    rows = []
    for account in accounts:
        if not account.has_portfolio or account.opening_date > end:
            continue
        held = portfolio_service.account_portfolio(session, account.id, as_of=end)
        if not held["lines"] and not gains.get(account.id):
            continue
        totals = held["totals"]
        rows.append({
            "account_id": account.id, "name": account.name, "total": float(held["total"]), "securities": float(totals["value"]),
            "cash": float(held["cash"]), "plus_value": None if totals["plus_value"] is None else float(totals["plus_value"]),
            "annual_return": None if totals["rt_annual"] is None else round(float(totals["rt_annual"]) * 100, 1),
            "period_gain": round(gains.get(account.id, 0.0), 2),
        })
    return {"accounts": rows, "total": round(sum(row["total"] for row in rows), 2),
            "period_gain": round(sum(row["period_gain"] for row in rows), 2)}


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
