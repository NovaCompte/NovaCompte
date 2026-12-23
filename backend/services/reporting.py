"""Simple report (one grouping, a few fixed periods), used by the Summary tab and the MCP.

The Etats tab uses the pivot engine (pivot.py), which supersedes this one; saved favorites
in this format are converted with pivot.pivot_params_from_simple.
"""

from datetime import date as date_type, timedelta
from typing import Optional

from sqlmodel import Session, select

from backend.models import Account, Category, Person
from backend.schemas import ReportParams
from backend.services.currencies import currencies_left_out, currency_scope
from backend.services.report_lines import ReportLine, line_direction, load_lines

CATEGORY_GROUPINGS = ("category", "subcategory", "report_group")


def _resolve_date_range(params: ReportParams, today: Optional[date_type] = None) -> tuple[date_type, date_type]:
    """Inclusive date range of a simple report period (current_month, previous_month, year, custom)."""
    today = today or date_type.today()
    if params.period == "current_month":
        return today.replace(day=1), today
    if params.period == "previous_month":
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    if params.period == "year":
        return today.replace(month=1, day=1), today
    if params.period == "custom":
        return params.date_from, params.date_to
    raise ValueError(f"Unknown period: {params.period}")


def _category_label(category_id: Optional[int], group_by: str, categories_by_id: dict) -> str:
    """Row label of a category for the category, subcategory or report_group grouping.

    Placeholders are used for no category, an unknown category and a category without group.
    """
    if category_id is None:
        return "(non catégorisé)"
    category = categories_by_id.get(category_id)
    if category is None:
        return "(catégorie inconnue)"
    if group_by == "category":
        if category.parent_id is not None:
            parent = categories_by_id.get(category.parent_id)
            return parent.name if parent else category.name
        return category.name
    if group_by == "subcategory":
        if category.parent_id is not None:
            parent = categories_by_id.get(category.parent_id)
            parent_name = parent.name if parent else "?"
            return f"{parent_name} > {category.name}"
        return category.name
    return category.report_group or "(sans groupe)"


def _group_label(
    line: ReportLine,
    group_by: str,
    accounts_by_id: dict,
    categories_by_id: dict,
    persons_by_id: dict,
) -> str:
    """Row label of a line for the requested grouping (month, account, person or a category grouping)."""
    if group_by == "month":
        return line.date.strftime("%Y-%m")
    if group_by == "account":
        account = accounts_by_id.get(line.account_id)
        return account.name if account else "(compte inconnu)"
    if group_by == "person":
        account = accounts_by_id.get(line.account_id)
        if account is None or account.person_id is None:
            return "(sans personne)"
        person = persons_by_id.get(account.person_id)
        return person.name if person else "(personne inconnue)"
    return _category_label(line.category_id, group_by, categories_by_id)


def run_report(session: Session, params: ReportParams) -> dict:
    """Sum report lines by label: {"rows": [{label, total, count}], "total", "currency", "other_currencies"}.

    Only the accounts in one currency are added (see currencies.currency_scope);
    other_currencies names those left out that have operations in the period.

    Splits are exploded only for category groupings. Rows are sorted by month for the month
    grouping, otherwise by absolute total, largest first.

    scope is "all", "account" (scope_id), "person" (scope_id) or "own": every account not
    flagged tracked_separately, closed ones included as with "all". "own" is the user's own
    money, used by the Summary and month_status so a joint account never counts twice.
    """
    start, end = _resolve_date_range(params)

    account_ids: Optional[list[int]] = None
    if params.scope == "account":
        account_ids = [params.scope_id]
    elif params.scope == "own":
        account_ids = list(
            session.exec(select(Account.id).where(Account.tracked_separately.is_(False))).all()
        )
    elif params.scope == "person":
        account_ids = list(
            session.exec(select(Account.id).where(Account.person_id == params.scope_id)).all()
        )

    currencies = currency_scope(session, account_ids)
    lines = load_lines(
        session,
        start,
        end,
        account_ids=currencies.account_ids,
        exclude_transfers=params.exclude_transfers,
        explode_splits=params.group_by in CATEGORY_GROUPINGS,
    )
    accounts_by_id = {a.id: a for a in session.exec(select(Account)).all()}
    categories_by_id = {c.id: c for c in session.exec(select(Category)).all()}
    persons_by_id = {p.id: p for p in session.exec(select(Person)).all()}

    buckets: dict[str, dict] = {}
    for line in lines:
        label = _group_label(line, params.group_by, accounts_by_id, categories_by_id, persons_by_id)
        bucket = buckets.setdefault(label, {"total": 0.0, "count": 0})
        bucket["total"] += line.amount
        bucket["count"] += 1

    rows = [{"label": label, "total": data["total"], "count": data["count"]} for label, data in buckets.items()]
    if params.group_by == "month":
        rows.sort(key=lambda r: r["label"])
    else:
        rows.sort(key=lambda r: abs(r["total"]), reverse=True)

    return {
        "rows": rows,
        "total": sum(r["total"] for r in rows),
        "currency": currencies.currency,
        "other_currencies": currencies_left_out(session, currencies, start, end),
    }


def top_expense_categories(
    session: Session, start: date_type, end: date_type, account_ids: list[int], limit: int = 5
) -> list[dict]:
    """The largest expenses by top-level category, as [{label, total, count}], total negative.

    Only the lines the reports file as expenses count (line_direction: category kind, else
    sign), so the list agrees with the Etats tab and month_status: netting every line of a
    label, as run_report does, let an uncategorized salary hide the uncategorized spending.
    The caller gives accounts held in one currency.
    A refund in an expense category is still deducted from it.
    """
    categories_by_id = {c.id: c for c in session.exec(select(Category)).all()}
    kinds = {category_id: category.kind for category_id, category in categories_by_id.items()}
    buckets: dict[str, dict] = {}
    for line in load_lines(session, start, end, account_ids=account_ids):
        if line_direction(line, kinds) != "expense":
            continue
        label = _category_label(line.category_id, "category", categories_by_id)
        bucket = buckets.setdefault(label, {"label": label, "total": 0.0, "count": 0})
        bucket["total"] += line.amount
        bucket["count"] += 1
    rows = [{**bucket, "total": round(bucket["total"], 2)} for bucket in buckets.values()]
    return sorted((row for row in rows if row["total"] < 0), key=lambda row: row["total"])[:limit]
