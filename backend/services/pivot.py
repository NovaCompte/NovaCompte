"""Pivot report: parameters are validated by PivotParams, lines are filtered here."""

import csv
import io
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from sqlmodel import Session, func, select

from backend.models import Account, Category, Instrument, Person, Transaction
from backend.schemas import PivotParams, ReportParams
from backend.services.account_types import ACCOUNT_TYPE_LABELS
from backend.services.currencies import MAIN_CURRENCY, CurrencyScope, currencies_left_out, currency_scope
from backend.services.net_worth import AVAILABILITY_LABELS, NO_AVAILABILITY_LABEL
from backend.services.periods import (
    column_key,
    column_label,
    column_range,
    months_spanned,
    resolve_period,
    shift_range,
    time_column_keys,
)
from backend.services.loan_capital import capital_parent_category_id, load_loan_flows
from backend.services.portfolio_gains import GainData, first_operation_date, load_gain_data, load_gain_events
from backend.services.report_lines import ReportLine, line_direction, load_lines
from backend.services.reporting import _category_label
from backend.services.search import fold_text
from backend.services.suggestions_service import category_path

UNCATEGORIZED_ID = 0
PAYEE_ROW_LIMIT = 200
TIME_COLUMNS = ("month", "quarter", "year")
SIMPLE_ROW_GROUPINGS = ("category", "subcategory", "report_group", "account", "person")
# Rows sorted after the regular ones, in this order: the small sums row, then fallbacks.
TAIL_RANK = {"small": 0, "uncat": 1, "unknown": 2, "other": 3}
# Fallback rows flag data to fix, so they are never folded into the small sums row.
FALLBACK_KEYS = ("uncat", "unknown", "other")
SMALL_KEY = "small"
SMALL_LABEL = "Petite somme"
# Section order, label and display sign: expenses are shown as positive amounts.
SECTIONS = (("income", "Revenus", 1), ("expense", "Dépenses", -1))
# Computed rows of include_securities_gains, by sign of the effect. They are the reason for the
# box, so they are never folded into the small sums row.
GAIN_PLUS_KEY = "gains:plus"
GAIN_MINUS_KEY = "gains:minus"
GAIN_LABELS = {GAIN_PLUS_KEY: "Plus-values des titres", GAIN_MINUS_KEY: "Moins-values des titres"}
# Computed row of include_loan_principal (I-252): a child of the root of the loans' interest
# category, or this root row when that category has no parent.
CAPITAL_KEY = "loan:capital"
CAPITAL_LABEL = "Capital remboursé"
NEVER_SMALL_KEYS = (*FALLBACK_KEYS, GAIN_PLUS_KEY, GAIN_MINUS_KEY, CAPITAL_KEY)
# Labels of the account types (backend/services/account_types.py, same list as the Comptes
# form). accounts.type is free text: any other value is shown as typed.
NO_ACCOUNT_TYPE_LABEL = "(sans type)"
# Value of the availabilities filter, and key suffix, of an account without availability.
NO_AVAILABILITY = "none"
# Availability columns follow the order of the Comptes form, from the most to the least liquid.
AVAILABILITY_ORDER = (*AVAILABILITY_LABELS, NO_AVAILABILITY)


def _account_type_key(account: Account) -> str:
    """Type of an account as compared by the reports: trimmed, without case."""
    return (account.type or "").strip().lower()


def _availability_key(account: Account) -> str:
    """Availability of an account, NO_AVAILABILITY when it is not filled in."""
    return account.availability or NO_AVAILABILITY


def _resolve_account_ids(session: Session, params: PivotParams) -> Optional[list[int]]:
    """Account ids to load, or None for all accounts.

    account_ids, person_ids, account_types and availabilities intersect (a person, a type or
    an availability stands for its accounts); closed accounts are dropped when
    include_closed_accounts is False.
    """
    if (
        params.account_ids is None
        and params.person_ids is None
        and params.account_types is None
        and params.availabilities is None
        and params.include_closed_accounts
    ):
        return None
    statement = select(Account)
    if params.person_ids is not None:
        statement = statement.where(Account.person_id.in_(params.person_ids))
    if params.account_ids is not None:
        statement = statement.where(Account.id.in_(params.account_ids))
    if not params.include_closed_accounts:
        statement = statement.where(Account.is_closed.is_(False))
    accounts = session.exec(statement).all()
    # Compared in Python: SQLite lower() only folds ASCII, and there are few accounts.
    if params.account_types is not None:
        wanted_types = {value.strip().lower() for value in params.account_types}
        accounts = [account for account in accounts if _account_type_key(account) in wanted_types]
    if params.availabilities is not None:
        wanted = set(params.availabilities)
        accounts = [account for account in accounts if _availability_key(account) in wanted]
    return [account.id for account in accounts]


def report_scope(session: Session, params: PivotParams) -> CurrencyScope:
    """The accounts of the report, narrowed to a single currency (see currencies.currency_scope)."""
    return currency_scope(session, _resolve_account_ids(session, params))


def _expand_categories(
    category_ids: list[int], children_by_parent: dict[int, list[int]]
) -> set[int]:
    """The given ids plus all their descendants; 0 (uncategorized) is kept as is."""
    expanded: set[int] = set()
    pending = list(category_ids)
    while pending:
        current = pending.pop()
        if current in expanded:
            continue
        expanded.add(current)
        pending.extend(children_by_parent.get(current, []))
    return expanded


def _gain_lines(
    session: Session, start: date, end: date, account_ids: Optional[list[int]],
    gain_data: Optional[GainData] = None,
) -> list[ReportLine]:
    """One report line per securities gain event of the range (see portfolio_gains).

    gain_data: the journal and prices already read by the caller, shared between the two
    ranges of a comparison.
    """
    names = dict(session.exec(select(Instrument.id, Instrument.name)).all())
    return [
        ReportLine(
            transaction_id=0,
            split_id=None,
            date=event.date,
            account_id=event.account_id,
            category_id=None,
            amount=float(event.effect),
            payee=names.get(event.instrument_id, "(titre inconnu)"),
            memo=None,
            is_transfer=False,
            gain=event,
        )
        for event in load_gain_events(session, start, end, account_ids, gain_data)
    ]


def filtered_lines(
    session: Session, params: PivotParams, start: date, end: date,
    gain_data: Optional[GainData] = None,
) -> list[ReportLine]:
    """Report lines over [start, end] (already resolved) matching the pivot filters.

    Only the accounts in the currency of the report are read (report_scope).
    Category filters apply line by line, so a split part outside the filter is
    dropped while its sibling parts stay. Category id 0 stands for uncategorized.
    With include_securities_gains, the gain lines are added: account, direction, text
    (name of the security) and amount filters apply to them, category filters do not (they
    have no category, and the box alone decides whether they show).
    With include_loan_principal (and transfers excluded), the generated interest and insurance
    operations of the loans are replaced by the lines of loan_capital: capital, interest and
    insurance of each payment made from the report's accounts. A capital line answers the
    category filters as the parent of the interest category ("Crédits").
    """
    account_ids = report_scope(session, params).account_ids
    lines = load_lines(
        session,
        start,
        end,
        account_ids=account_ids,
        exclude_transfers=params.exclude_transfers,
    )
    if params.include_securities_gains:
        lines += _gain_lines(session, start, end, account_ids, gain_data)
    capital_category: Optional[int] = None
    if params.include_loan_principal and params.exclude_transfers:
        flows = load_loan_flows(session, start, end, account_ids)
        lines = [line for line in lines if line.transaction_id not in flows.generated_ids] + flows.lines
        capital_category = flows.parent_category_id

    categories = session.exec(select(Category)).all()
    children_by_parent: dict[int, list[int]] = {}
    for category in categories:
        if category.parent_id is not None:
            children_by_parent.setdefault(category.parent_id, []).append(category.id)
    kinds_by_category_id = {category.id: category.kind for category in categories}

    included = (
        _expand_categories(params.category_ids, children_by_parent)
        if params.category_ids
        else None
    )
    excluded = (
        _expand_categories(params.exclude_category_ids, children_by_parent)
        if params.exclude_category_ids
        else None
    )
    needle = fold_text(params.text) if params.text else ""

    def keep(line: ReportLine) -> bool:
        category_key = UNCATEGORIZED_ID if line.category_id is None else line.category_id
        if line.loan_capital is not None:
            category_key = capital_category
        if line.gain is None and included is not None and category_key not in included:
            return False
        if line.gain is None and excluded is not None and category_key in excluded:
            return False
        if params.direction != "all" and (
            line_direction(line, kinds_by_category_id) != params.direction
        ):
            return False
        if needle and needle not in fold_text(line.payee) and needle not in fold_text(line.memo):
            return False
        magnitude = round(abs(line.amount), 2)
        if params.amount_min is not None and magnitude < params.amount_min:
            return False
        if params.amount_max is not None and magnitude > params.amount_max:
            return False
        return True

    return [line for line in lines if keep(line)]


@dataclass(frozen=True)
class PivotContext:
    """Lookups built once per run and shared by _row_keys / _column_key."""

    rows: str
    columns: str
    categories_by_id: dict[int, Category]
    accounts_by_id: dict[int, Account]
    persons_by_id: dict[int, Person]
    parents_with_children: set[int]
    kinds_by_category_id: dict[int, str]
    # Parent of the loans' interest category, read only for include_loan_principal.
    capital_parent_id: Optional[int] = None


@dataclass(frozen=True)
class RowSpec:
    """Identity of a pivot row or column: stable key, label, tree level and parent key."""
    key: str
    label: str
    level: int = 0
    parent_key: Optional[str] = None


def build_context(session: Session, params: PivotParams) -> PivotContext:
    """Load once the categories, accounts and persons a pivot run needs."""
    categories = session.exec(select(Category)).all()
    return PivotContext(
        rows=params.rows,
        columns=params.columns,
        categories_by_id={c.id: c for c in categories},
        accounts_by_id={a.id: a for a in session.exec(select(Account)).all()},
        persons_by_id={p.id: p for p in session.exec(select(Person)).all()},
        parents_with_children={c.parent_id for c in categories if c.parent_id is not None},
        kinds_by_category_id={c.id: c.kind for c in categories},
        capital_parent_id=capital_parent_category_id(session) if params.include_loan_principal else None,
    )


def _chain(context: PivotContext, category_id: int) -> list[Category]:
    """The category then its ancestors up to the root (cycle safe, may be empty)."""
    chain: list[Category] = []
    seen: set[int] = set()
    current = context.categories_by_id.get(category_id)
    while current is not None and current.id not in seen:
        chain.append(current)
        seen.add(current.id)
        current = (
            context.categories_by_id.get(current.parent_id)
            if current.parent_id is not None
            else None
        )
    return chain


def _account_spec(context: PivotContext, account_id: int) -> RowSpec:
    """Row spec of an account (placeholder label when the account is unknown)."""
    account = context.accounts_by_id.get(account_id)
    return RowSpec(f"acct:{account_id}", account.name if account else "(compte inconnu)")


def _person_spec(context: PivotContext, account_id: int) -> RowSpec:
    """Row spec of the owner of an account, or the 'no person' row."""
    account = context.accounts_by_id.get(account_id)
    if account is None or account.person_id is None:
        return RowSpec("person:none", "(sans personne)")
    person = context.persons_by_id.get(account.person_id)
    return RowSpec(
        f"person:{account.person_id}", person.name if person else "(personne inconnue)"
    )


def _account_type_spec(context: PivotContext, account_id: int) -> RowSpec:
    """Row spec of the type of an account; accounts whose types differ only by case share it."""
    account = context.accounts_by_id.get(account_id)
    if account is None:
        return RowSpec("type:unknown-account", "(compte inconnu)")
    key = _account_type_key(account)
    if not key:
        return RowSpec("type:", NO_ACCOUNT_TYPE_LABEL)
    return RowSpec(f"type:{key}", ACCOUNT_TYPE_LABELS.get(key, account.type.strip()))


def _availability_spec(context: PivotContext, account_id: int) -> RowSpec:
    """Row spec of the availability of an account, or the 'not filled in' row."""
    account = context.accounts_by_id.get(account_id)
    if account is None:
        return RowSpec("avail:unknown-account", "(compte inconnu)")
    key = _availability_key(account)
    if key == NO_AVAILABILITY:
        return RowSpec(f"avail:{NO_AVAILABILITY}", NO_AVAILABILITY_LABEL)
    return RowSpec(f"avail:{key}", AVAILABILITY_LABELS.get(key, key))


# Groupings read on the account of a line, usable as rows and as columns.
ACCOUNT_GROUPINGS = {
    "account": _account_spec,
    "person": _person_spec,
    "account_type": _account_type_spec,
    "availability": _availability_spec,
}


def _tree_specs(context: PivotContext, category_id: int) -> list[RowSpec]:
    """Child spec (or the 'direct' spec) first, then the root spec."""
    chain = _chain(context, category_id)
    root = chain[-1]
    root_spec = RowSpec(f"cat:{root.id}", root.name)
    if len(chain) > 1:
        child = chain[-2]
        return [RowSpec(f"cat:{child.id}", child.name, 1, root_spec.key), root_spec]
    if root.id in context.parents_with_children:
        direct = RowSpec(
            f"cat:{root.id}:direct", f"(directement sur {root.name})", 1, root_spec.key
        )
        return [direct, root_spec]
    return [root_spec]


def _capital_specs(context: PivotContext) -> list[RowSpec]:
    """Row specs of a capital line in a category grouping (include_loan_principal).

    It goes under the root of the loans' "Crédits" category: a "Capital remboursé" child in the
    tree, the root itself in category, "<root> > Capital remboursé" in subcategory, the root's
    group in report_group. Without such a category it is a root row of its own.
    """
    parent = context.categories_by_id.get(context.capital_parent_id) if context.capital_parent_id else None
    if parent is None:
        return [RowSpec(CAPITAL_KEY, CAPITAL_LABEL)]
    root = _chain(context, parent.id)[-1]
    root_spec = RowSpec(f"cat:{root.id}", root.name)
    if context.rows == "category_tree":
        return [RowSpec(f"cat:{root.id}:capital", CAPITAL_LABEL, 1, root_spec.key), root_spec]
    if context.rows == "category":
        return [root_spec]
    if context.rows == "subcategory":
        return [RowSpec(f"cat:{root.id}:capital", f"{root.name} > {CAPITAL_LABEL}")]
    if root.report_group:
        return [RowSpec(f"group:{root.report_group}", root.report_group)]
    return [RowSpec("group:none", "(sans groupe)")]


def _row_specs(context: PivotContext, line: ReportLine) -> list[RowSpec]:
    """Row specs a line contributes to, for the requested row grouping.

    Uncategorized and unknown categories get fixed fallback rows; payees are grouped on the
    upper-cased payee. A securities gain line goes to the fixed gains or losses row in category
    groupings (in the tree, with one child per security).
    """
    rows = context.rows
    if line.gain is not None and rows in ("category_tree", "category", "subcategory", "report_group"):
        root_key = GAIN_PLUS_KEY if line.amount >= 0 else GAIN_MINUS_KEY
        root = RowSpec(root_key, GAIN_LABELS[root_key])
        if rows == "category_tree":
            return [RowSpec(f"{root_key}:{line.gain.instrument_id}", line.payee, 1, root_key), root]
        return [root]
    if line.loan_capital is not None and rows in ("category_tree", "category", "subcategory", "report_group"):
        return _capital_specs(context)
    if rows in ACCOUNT_GROUPINGS:
        return [ACCOUNT_GROUPINGS[rows](context, line.account_id)]
    if rows == "payee":
        payee = line.payee.upper()
        return [RowSpec(f"payee:{payee}", payee or "(sans libellé)")]
    # Category based rows.
    if line.category_id is None:
        return [RowSpec("uncat", "(non catégorisé)")]
    category = context.categories_by_id.get(line.category_id)
    if category is None:
        return [RowSpec("unknown", "(catégorie inconnue)")]
    if rows == "category_tree":
        return _tree_specs(context, line.category_id)
    if rows == "category":
        root = _chain(context, line.category_id)[-1]
        return [RowSpec(f"cat:{root.id}", root.name)]
    if rows == "subcategory":
        label = _category_label(category.id, "subcategory", context.categories_by_id)
        return [RowSpec(f"cat:{category.id}", label)]
    if rows == "report_group":
        if category.report_group:
            return [RowSpec(f"group:{category.report_group}", category.report_group)]
        return [RowSpec("group:none", "(sans groupe)")]
    raise ValueError(f"Unknown rows: {rows}")


def _row_keys(context: PivotContext, line: ReportLine) -> list[str]:
    """Row keys a line contributes to: child then root in category_tree, else one key."""
    return [spec.key for spec in _row_specs(context, line)]


def _column_spec(context: PivotContext, line: ReportLine) -> Optional[RowSpec]:
    """Key and label of a column read on the account (account, person, account type,
    availability), None for time columns or no columns."""
    spec_of = ACCOUNT_GROUPINGS.get(context.columns)
    return spec_of(context, line.account_id) if spec_of else None


def _column_key(context: PivotContext, line: ReportLine) -> Optional[str]:
    """Column key of a line, None when there are no columns."""
    if context.columns == "none":
        return None
    if context.columns in TIME_COLUMNS:
        return column_key(line.date, context.columns)
    spec = _column_spec(context, line)
    if spec is None:
        raise ValueError(f"Unknown columns: {context.columns}")
    return spec.key


@dataclass
class _Accumulator:
    """Running sums of one row: per column, total, line count and compared total."""
    spec: RowSpec
    values: dict[str, float] = field(default_factory=dict)
    total: float = 0.0
    count: int = 0
    compare_total: float = 0.0

    def add(self, column: Optional[str], amount: float) -> None:
        """Add one line amount to the total and, when there are columns, to its column."""
        self.total += amount
        self.count += 1
        if column is not None:
            self.values[column] = self.values.get(column, 0.0) + amount


def _rank_payees(accumulators: dict[str, _Accumulator]) -> list[_Accumulator]:
    """Payee rows by abs(total) desc then label: the first PAYEE_ROW_LIMIT are kept."""
    return sorted(accumulators.values(), key=lambda a: (-abs(a.total), a.spec.label))


def _fold_payee_overflow(accumulators: dict[str, _Accumulator]) -> dict[str, _Accumulator]:
    """Keep the PAYEE_ROW_LIMIT largest payees by abs(total), merge the rest in 'other'."""
    if len(accumulators) <= PAYEE_ROW_LIMIT:
        return accumulators
    ranked = _rank_payees(accumulators)
    kept = {acc.spec.key: acc for acc in ranked[:PAYEE_ROW_LIMIT]}
    other = _Accumulator(RowSpec("other", "(autres)"))
    for acc in ranked[PAYEE_ROW_LIMIT:]:
        other.total += acc.total
        other.count += acc.count
        for column, value in acc.values.items():
            other.values[column] = other.values.get(column, 0.0) + value
    kept["other"] = other
    return kept


def _sort_key(acc: _Accumulator) -> tuple:
    """Sort rows by absolute total, largest first; small sums and fallback rows go last."""
    rank = TAIL_RANK.get(acc.spec.key) if acc.spec.level == 0 else None
    return (rank is not None, rank or 0, -abs(acc.total), acc.spec.label)


def _ordered(accumulators: dict[str, _Accumulator]) -> list[_Accumulator]:
    """Rows by abs(total) desc, tail rows last; each root is followed by its children.

    Flat groupings have no children except the rows folded under the small sums row.
    """
    everything = sorted(accumulators.values(), key=_sort_key)
    children: dict[str, list[_Accumulator]] = {}
    for acc in everything:
        if acc.spec.parent_key is not None:
            children.setdefault(acc.spec.parent_key, []).append(acc)
    ordered: list[_Accumulator] = []
    for acc in everything:
        if acc.spec.parent_key is None:
            ordered.append(acc)
            ordered.extend(children.get(acc.spec.key, []))
    return ordered


def _section_of(context: PivotContext, line: ReportLine) -> str:
    """Section of a line ("income" or "expense"): category kind first, else the sign."""
    return line_direction(line, context.kinds_by_category_id)


def _split_sections(
    context: PivotContext, lines: list[ReportLine]
) -> dict[str, list[ReportLine]]:
    """Lines grouped by section key, every section key present (possibly empty)."""
    grouped: dict[str, list[ReportLine]] = {key: [] for key, _, _ in SECTIONS}
    for line in lines:
        grouped[_section_of(context, line)].append(line)
    return grouped


def _accumulate(context: PivotContext, lines: list[ReportLine]) -> dict[str, _Accumulator]:
    """Per row key accumulators (per column too) of the lines, payee overflow folded."""
    accumulators: dict[str, _Accumulator] = {}
    for line in lines:
        column = _column_key(context, line)
        for spec in _row_specs(context, line):
            accumulator = accumulators.get(spec.key)
            if accumulator is None:
                accumulator = accumulators[spec.key] = _Accumulator(spec)
            accumulator.add(column, line.amount)
    if context.rows == "payee":
        accumulators = _fold_payee_overflow(accumulators)
    return accumulators


def _small_keys(accumulators: dict[str, _Accumulator], threshold_pct: float) -> set[str]:
    """Level 0 row keys to fold into the small sums row, judged on the main period.

    A row is small when abs(total) < threshold_pct % of abs(section total); the section
    total is the sum of level 0 totals since each line feeds exactly one level 0 row.
    The group itself stays under that same limit: candidates fold smallest first and the
    first one that would bring the group to the limit stops the folding. Without this cap
    a section with many rows each just under the limit gave a "Petite somme" weighing
    several times the threshold and hiding meaningful categories.
    Fallback rows and gains rows are never folded, and a lone candidate is left alone (a one-row
    "Petite somme" would only hide its label).
    """
    roots = [acc for acc in accumulators.values() if acc.spec.level == 0]
    limit = abs(sum(acc.total for acc in roots)) * threshold_pct / 100
    candidates = sorted(
        (
            acc
            for acc in roots
            if acc.spec.key not in NEVER_SMALL_KEYS and abs(acc.total) < limit
        ),
        key=lambda acc: (abs(acc.total), acc.spec.key),
    )
    small: set[str] = set()
    group = 0.0
    for acc in candidates:
        if group + abs(acc.total) >= limit:
            break
        group += abs(acc.total)
        small.add(acc.spec.key)
    return small if len(small) >= 2 else set()


def _fold_small(
    accumulators: dict[str, _Accumulator], small_keys: set[str]
) -> dict[str, _Accumulator]:
    """Merge the small level 0 rows into one "Petite somme" row.

    Each folded row reappears as a level 1 child of the small row (its own children are
    dropped). Rows that exist only in the compared range (count 0) fold too once a small
    row exists, so a comparison never re-creates a tiny line next to it.
    """
    if not small_keys:
        return accumulators
    folded = {
        key
        for key, acc in accumulators.items()
        if acc.spec.level == 0
        and key not in NEVER_SMALL_KEYS
        and (key in small_keys or acc.count == 0)
    }
    small = _Accumulator(RowSpec(SMALL_KEY, SMALL_LABEL))
    result: dict[str, _Accumulator] = {}
    for key, acc in accumulators.items():
        if acc.spec.parent_key in folded:
            continue
        if key not in folded:
            result[key] = acc
            continue
        small.total += acc.total
        small.count += acc.count
        small.compare_total += acc.compare_total
        for column, value in acc.values.items():
            small.values[column] = small.values.get(column, 0.0) + value
        result[key] = _Accumulator(
            RowSpec(acc.spec.key, acc.spec.label, 1, SMALL_KEY),
            dict(acc.values),
            acc.total,
            acc.count,
            acc.compare_total,
        )
    result[SMALL_KEY] = small
    return result


def _compare_totals(
    context: PivotContext, lines: list[ReportLine]
) -> tuple[dict[str, RowSpec], dict[str, float]]:
    """Specs and totals by row key over the compared range (row keys only, no columns)."""
    specs: dict[str, RowSpec] = {}
    totals: dict[str, float] = {}
    for line in lines:
        for spec in _row_specs(context, line):
            specs.setdefault(spec.key, spec)
            totals[spec.key] = totals.get(spec.key, 0.0) + line.amount
    return specs, totals


def _merge_compare(
    accumulators: dict[str, _Accumulator],
    specs: dict[str, RowSpec],
    totals: dict[str, float],
    payee_rows: bool,
) -> None:
    """Attach compared totals to the main rows; add rows that only exist in the compared range.

    For payee rows the main period decided the row limit: a compared-only payee
    takes a free slot (largest first), otherwise it folds into "other".
    """
    new_keys = [key for key in totals if key not in accumulators]
    for key in set(totals) - set(new_keys):
        accumulators[key].compare_total = totals[key]
    if payee_rows:
        free = PAYEE_ROW_LIMIT - sum(1 for key in accumulators if key != "other")
        new_keys.sort(key=lambda key: (-abs(totals[key]), specs[key].label))
        for key in new_keys[max(free, 0) :]:
            other = accumulators.setdefault("other", _Accumulator(RowSpec("other", "(autres)")))
            other.compare_total += totals[key]
        new_keys = new_keys[: max(free, 0)]
    for key in new_keys:
        accumulators[key] = _Accumulator(specs[key], compare_total=totals[key])


def _money(value: float, digits: int = 2) -> float:
    """Rounded amount without negative zero: an empty or cancelling sum shown with the display
    sign of the expenses would otherwise read "-0,00" on screen and in the CSV."""
    return round(value, digits) + 0.0


def _compare_fields(total: float, compare_total: float, comparing: bool) -> dict:
    """Compared total, delta and delta percentage (all None when not comparing).

    Both totals are already in display sign, so a rising expense gives a positive delta.
    """
    if not comparing:
        return {"compare_total": None, "delta": None, "delta_pct": None}
    total = _money(total)
    compare_total = _money(compare_total)
    delta = _money(total - compare_total)
    delta_pct = None if compare_total == 0 else _money(delta / abs(compare_total) * 100, 1)
    return {"compare_total": compare_total, "delta": delta, "delta_pct": delta_pct}


def _resolve_range(
    session: Session, params: PivotParams, today: Optional[date]
) -> tuple[date, date]:
    """Resolve the pivot period, using the earliest transaction date for the 'all' period.

    With the securities gains, 'all' starts at the first securities operation when it is
    older, as the Variations view of the Placements tab does: otherwise the gains before the
    first bank transaction would be missing from the total (I-169).
    """
    earliest = session.exec(select(func.min(Transaction.date))).one()
    if params.include_securities_gains:
        first_trade = first_operation_date(session)
        if first_trade is not None and (earliest is None or first_trade < earliest):
            earliest = first_trade
    return resolve_period(
        params.period, params.date_from, params.date_to, today or date.today(), earliest
    )


def _row_dict(
    acc: _Accumulator, column_keys: list[str], months: int, comparing: bool, sign: int
) -> dict:
    """Serialize one accumulator in display sign (sign -1 shows expenses as positive)."""
    total = sign * acc.total
    return {
        "key": acc.spec.key,
        "label": acc.spec.label,
        "level": acc.spec.level,
        "parent_key": acc.spec.parent_key,
        "values": {key: _money(sign * acc.values.get(key, 0.0)) for key in column_keys},
        "total": _money(total),
        "count": acc.count,
        "monthly_average": _money(total / months),
        **_compare_fields(total, sign * acc.compare_total, comparing),
    }


def _section_rows(
    context: PivotContext,
    lines: list[ReportLine],
    compare_lines: Optional[list[ReportLine]],
    threshold_pct: float,
) -> list[_Accumulator]:
    """Ordered accumulators of one section: payee overflow, comparison, then small sums.

    The small rows are chosen on the main period before the comparison is merged, so
    pivot_cell can find them again from the main period lines alone.
    """
    accumulators = _accumulate(context, lines)
    small_keys = _small_keys(accumulators, threshold_pct)
    if compare_lines is not None:
        _merge_compare(
            accumulators, *_compare_totals(context, compare_lines), context.rows == "payee"
        )
    return _ordered(_fold_small(accumulators, small_keys))


SECTION_SUMMARY_FIELDS = ("total", "count", "monthly_average", "compare_total", "delta", "delta_pct")


def run_pivot(session: Session, params: PivotParams, today: Optional[date] = None) -> dict:
    """Run a pivot report: an income section, an expense section and the overall balance.

    Steps: resolve the range, filter lines, split them by section (category kind, else
    sign), then per section accumulate rows and columns, fold payees beyond
    PAYEE_ROW_LIMIT (200) into 'other', merge the compared range when compare is set and
    fold the level 0 rows under small_threshold_pct into "Petite somme". Section amounts
    are in display sign (expenses positive); the root column_totals / grand_total keep
    the data sign and form the balance row. A section with no line in either range is
    left out. The amounts are in one currency, named in "currency"; other_currencies names
    the ones left out that have operations in the range. Time columns cover the whole range, even empty months; monthly_average
    divides by the number of months touched.
    """
    start, end = _resolve_range(session, params, today)
    gain_data = load_gain_data(session) if params.include_securities_gains else None
    lines = filtered_lines(session, params, start, end, gain_data)
    context = build_context(session, params)

    column_specs: dict[str, RowSpec] = {}
    column_sums: dict[str, float] = {}
    if params.columns in TIME_COLUMNS:
        column_sums = {key: 0.0 for key in time_column_keys(start, end, params.columns)}
    for line in lines:
        column = _column_key(context, line)
        if column is not None:
            column_sums[column] = column_sums.get(column, 0.0) + line.amount
            column_spec = _column_spec(context, line)
            if column_spec is not None:
                column_specs[column] = column_spec
    grand_total = sum(line.amount for line in lines)

    compare_range: Optional[tuple[date, date]] = None
    compare_by_section: dict[str, list[ReportLine]] = {}
    compare_grand_total = 0.0
    if params.compare != "none":
        compare_range = shift_range(start, end, params.compare)
        compare_lines = filtered_lines(session, params, *compare_range, gain_data)
        compare_grand_total = sum(line.amount for line in compare_lines)
        compare_by_section = _split_sections(context, compare_lines)
    comparing = compare_range is not None

    if params.columns in TIME_COLUMNS:
        columns = [
            {"key": key, "label": column_label(key, params.columns)} for key in column_sums
        ]
    elif params.columns == "availability":
        rank = {f"avail:{value}": index for index, value in enumerate(AVAILABILITY_ORDER)}
        ordered_keys = sorted(column_specs, key=lambda k: (rank.get(k, len(rank)), k))
        columns = [{"key": key, "label": column_specs[key].label} for key in ordered_keys]
    else:
        ordered_keys = sorted(column_specs, key=lambda k: (column_specs[k].label, k))
        columns = [{"key": key, "label": column_specs[key].label} for key in ordered_keys]
    column_keys = [column["key"] for column in columns]
    months = months_spanned(start, end)

    sections = []
    by_section = _split_sections(context, lines)
    for key, label, sign in SECTIONS:
        section_lines = by_section[key]
        section_compare = compare_by_section.get(key, []) if comparing else None
        if not section_lines and not section_compare:
            continue
        accumulators = _section_rows(
            context, section_lines, section_compare, params.small_threshold_pct
        )
        totals = _Accumulator(RowSpec(key, label))
        for line in section_lines:
            totals.add(_column_key(context, line), line.amount)
        totals.compare_total = sum(line.amount for line in section_compare or [])
        summary = _row_dict(totals, column_keys, months, comparing, sign)
        sections.append(
            {
                "key": key,
                "label": label,
                "sign": sign,
                "rows": [
                    _row_dict(acc, column_keys, months, comparing, sign) for acc in accumulators
                ],
                "column_totals": summary["values"],
                **{name: summary[name] for name in SECTION_SUMMARY_FIELDS},
            }
        )

    scope = report_scope(session, params)
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "currency": scope.currency,
        "other_currencies": currencies_left_out(session, scope, start, end),
        "columns": columns,
        "sections": sections,
        "column_totals": {key: _money(column_sums.get(key, 0.0)) for key in column_keys},
        "grand_total": _money(grand_total),
        "grand_count": len(lines),
        "compare": (
            {
                "start": compare_range[0].isoformat(),
                "end": compare_range[1].isoformat(),
                "grand_total": _money(compare_grand_total),
            }
            if compare_range is not None
            else None
        ),
    }


def _overflow_payee_keys(context: PivotContext, lines: list[ReportLine]) -> set[str]:
    """Payee row keys that run_pivot folds into 'other' for these (main period) lines."""
    totals: dict[str, _Accumulator] = {}
    for line in lines:
        for spec in _row_specs(context, line):
            totals.setdefault(spec.key, _Accumulator(spec)).add(None, line.amount)
    if len(totals) <= PAYEE_ROW_LIMIT:
        return set()
    return {acc.spec.key for acc in _rank_payees(totals)[PAYEE_ROW_LIMIT:]}


def _decimal_text(value) -> Optional[str]:
    """A Decimal as JSON text in plain notation (never a float), None kept."""
    return None if value is None else format(value, "f")


def _gain_item(line: ReportLine) -> dict:
    """What a securities gain line tells of its event, for the drill-down."""
    event = line.gain
    return {
        "instrument_id": event.instrument_id,
        "instrument_name": line.payee,
        "cause": event.cause,
        "previous_price": _decimal_text(event.previous_price),
        "previous_price_date": event.previous_price_date.isoformat() if event.previous_price_date else None,
        "price": _decimal_text(event.price),
        "price_date": event.price_date.isoformat() if event.price_date else None,
        # "trade": the price of a buy or a sale, corrected on that operation, not in the sheet.
        "price_source": event.price_source,
        # A buy or a sale valued by a price entered the same day: shown "Achat + cours" (I-191).
        "entered_price": event.entered_price,
    }


def _gains_journal_scope(
    params: PivotParams, start: date, end: date, column_key: Optional[str], gain_lines: list[ReportLine]
) -> dict:
    """Accounts and dates of a cell, for opening the journal of value changes on the same scope.

    The accounts are those of the gain lines of the cell, so that an account or person row
    narrows the journal as well as an account or person column (I-169); the range is the
    report's, narrowed by a time column.
    """
    date_from, date_to = start, end
    if column_key is not None and params.columns in TIME_COLUMNS:
        column_start, column_end = column_range(column_key, params.columns)
        date_from, date_to = max(start, column_start), min(end, column_end)
    account_ids = sorted({line.account_id for line in gain_lines})
    return {"account_ids": account_ids, "date_from": date_from.isoformat(), "date_to": date_to.isoformat()}


def pivot_cell(
    session: Session,
    params: PivotParams,
    row_key: Optional[str],
    column_key: Optional[str],
    today: Optional[date] = None,
    section: Optional[str] = None,
) -> dict:
    """Report lines behind a pivot cell; None for row_key / column_key means all of them.

    section ("income" / "expense") restricts the lines to one section, None keeps both.
    Row keys are resolved per section as run_pivot does: payee overflow into 'other'
    first, then the folded level 0 rows answer to 'small' (and still to their own key,
    for the child rows shown under it). Amounts stay in the data sign; the total equals
    the matching cell up to the section display sign. A securities gain line has no
    transaction (transaction_id None) and carries its event in "gain"; when the cell holds
    such lines the answer also gives "gains_journal", the scope of the cell (a cell of
    ordinary categories has none, so the screen shows no "Voir le journal" there).
    """
    start, end = _resolve_range(session, params, today)
    lines = filtered_lines(session, params, start, end)
    context = build_context(session, params)
    by_section = _split_sections(context, lines)
    if section is not None:
        by_section = {section: by_section.get(section, [])}

    matching: list[ReportLine] = []
    for section_lines in by_section.values():
        overflow: set[str] = set()
        small: set[str] = set()
        if row_key is not None:
            if params.rows == "payee":
                overflow = _overflow_payee_keys(context, section_lines)
            if row_key == SMALL_KEY:
                small = _small_keys(
                    _accumulate(context, section_lines), params.small_threshold_pct
                )
        for line in section_lines:
            if row_key is not None:
                keys = _row_keys(context, line)
                if overflow:
                    keys = ["other" if key in overflow else key for key in keys]
                if keys[-1] in small:
                    keys.append(SMALL_KEY)
                if row_key not in keys:
                    continue
            if column_key is not None and _column_key(context, line) != column_key:
                continue
            matching.append(line)

    total = _money(sum(line.amount for line in matching))
    # Date desc, then transaction desc, then split asc (stable sorts, least significant first).
    matching.sort(key=lambda line: line.split_id or 0)
    matching.sort(key=lambda line: (line.date, line.transaction_id), reverse=True)
    items = []
    for line in matching:
        account = context.accounts_by_id.get(line.account_id)
        if line.gain is not None:
            items.append(
                {
                    "transaction_id": None,
                    "split_id": None,
                    "date": line.date.isoformat(),
                    "account_id": line.account_id,
                    "account_name": account.name if account else "(compte inconnu)",
                    "payee": line.payee,
                    "memo": None,
                    "category_path": GAIN_LABELS[GAIN_PLUS_KEY if line.amount >= 0 else GAIN_MINUS_KEY],
                    "amount": round(line.amount, 2),
                    "gain": _gain_item(line),
                }
            )
            continue
        category = (
            context.categories_by_id.get(line.category_id)
            if line.category_id is not None
            else None
        )
        if line.loan_capital is not None:
            parent = context.categories_by_id.get(context.capital_parent_id) if context.capital_parent_id else None
            prefix = category_path(parent, context.categories_by_id) + " > " if parent else ""
            capital = line.loan_capital
            items.append(
                {
                    "transaction_id": line.transaction_id,
                    "split_id": None,
                    "date": line.date.isoformat(),
                    "account_name": account.name if account else "(compte inconnu)",
                    "payee": line.payee,
                    "memo": line.memo,
                    "category_path": prefix + CAPITAL_LABEL,
                    "amount": round(line.amount, 2),
                    "loan_capital": {
                        "loan_id": capital.loan_id,
                        "installment_number": capital.installment_number,
                        "unmatched": capital.unmatched,
                    },
                }
            )
            continue
        items.append(
            {
                "transaction_id": line.transaction_id,
                "split_id": line.split_id,
                "date": line.date.isoformat(),
                "account_name": account.name if account else "(compte inconnu)",
                "payee": line.payee,
                "memo": line.memo,
                "category_path": (
                    category_path(category, context.categories_by_id) if category else None
                ),
                "amount": round(line.amount, 2),
            }
        )
    result = {"items": items, "total": total}
    gain_lines = [line for line in matching if line.gain is not None]
    if gain_lines:
        result["gains_journal"] = _gains_journal_scope(params, start, end, column_key, gain_lines)
    return result


def pivot_params_from_simple(params: ReportParams) -> PivotParams:
    """The pivot equivalent of a simple report configuration (used for old favorites)."""
    converted = {
        "period": params.period,
        "date_from": params.date_from,
        "date_to": params.date_to,
        "exclude_transfers": params.exclude_transfers,
    }
    # A scope without scope_id matches nothing in run_report, hence the empty list.
    if params.scope == "account":
        converted["account_ids"] = [] if params.scope_id is None else [params.scope_id]
    elif params.scope == "person":
        converted["person_ids"] = [] if params.scope_id is None else [params.scope_id]
    if params.group_by == "month":
        converted.update(rows="category_tree", columns="month")
    else:
        # run_report treats any unknown grouping as report_group.
        rows = params.group_by if params.group_by in SIMPLE_ROW_GROUPINGS else "report_group"
        converted.update(rows=rows, columns="none")
    return PivotParams(**converted)


CSV_BOM = chr(0xFEFF)  # UTF-8 BOM so Excel detects the encoding
CSV_NEWLINE = "\r\n"


def _csv_number(value: Optional[float]) -> str:
    """Format a number for French Excel: 2 decimals, comma separator, empty for None."""
    return "" if value is None else f"{_money(value):.2f}".replace(".", ",")


CSV_FORMULA_PREFIXES = "=+-@\t\r"


def _csv_text(value: str) -> str:
    """Neutralize spreadsheet formula injection: a leading quote makes Excel read text."""
    return "'" + value if value[:1] and value[:1] in CSV_FORMULA_PREFIXES else value


def pivot_to_csv(result: dict) -> str:
    """Excel-friendly CSV of a run_pivot result: ';' separator, ',' decimal, BOM, CRLF.

    Same layout as the screen: per section a title line, its rows and its total line,
    then the balance line ("Solde"). The Total heading names the currency when it is not the
    euro.
    """
    compare = result["compare"]
    column_keys = [column["key"] for column in result["columns"]]
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator=CSV_NEWLINE)

    header = ["Libellé", *(_csv_text(column["label"]) for column in result["columns"])]
    header.append("Total" if result["currency"] == MAIN_CURRENCY else f"Total ({_csv_text(result['currency'])})")
    header.append("Moyenne mensuelle")
    if compare:
        header += ["Période comparée", "Écart", "Écart %"]
    writer.writerow(header)

    def write_row(label: str, row: dict, values: dict) -> None:
        cells = [
            label,
            *(_csv_number(values.get(key, 0.0)) for key in column_keys),
            _csv_number(row["total"]),
            _csv_number(row["monthly_average"]),
        ]
        if compare:
            cells += [_csv_number(row[name]) for name in ("compare_total", "delta", "delta_pct")]
        writer.writerow(cells)

    for section in result["sections"]:
        writer.writerow([section["label"]])
        for row in section["rows"]:
            write_row("  " * row["level"] + _csv_text(row["label"]), row, row["values"])
        write_row(f"Total {section['label']}", section, section["column_totals"])

    total_cells = [
        "Solde",
        *(_csv_number(result["column_totals"].get(key, 0.0)) for key in column_keys),
        _csv_number(result["grand_total"]),
        "",
    ]
    if compare:
        compare_total = compare["grand_total"]
        delta = _money(result["grand_total"] - compare_total)
        delta_pct = None if compare_total == 0 else round(delta / abs(compare_total) * 100, 1)
        total_cells += [_csv_number(compare_total), _csv_number(delta), _csv_number(delta_pct)]
    writer.writerow(total_cells)

    return CSV_BOM + buffer.getvalue()
