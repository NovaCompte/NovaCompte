"""Sankey diagram of money flows, computed from the same lines as the pivot report.

Three shapes, four columns at most:
    expense : Depenses -> category -> sub-category
    income  : sub-category -> category -> Revenus
    flow    : income category -> Total -> expense category, savings, remainder -> sub-category

A Sankey cannot draw a zero or negative amount, so every amount is in display sign
(expenses positive) and what cannot be drawn is listed in "omitted" instead of being
hidden. Amounts are summed in integer cents so that what enters a node is exactly what
leaves it.
"""

from datetime import date
from typing import Optional

from sqlmodel import Session, select

from backend.models import Account, Transaction
from backend.schemas import PivotParams
from backend.services.currencies import CurrencyScope, account_currency, currencies_left_out
from backend.services.dashboard import sankey_directions
from backend.services.errors import ValidationError
from backend.services.pivot import (
    SECTIONS,
    SMALL_KEY,
    _accumulate,
    _fold_small,
    _resolve_range,
    _small_keys,
    _split_sections,
    build_context,
    filtered_lines,
    report_scope,
)

# Sub-categories drawn per category; the smaller ones are folded into one "Autres" node.
MAX_CHILDREN = 6
SAVINGS_AVAILABILITIES = ("immediate", "locked", "invested")
HUB_KEY = "total"
HUB_LABELS = {"expense": "Dépenses", "income": "Revenus", "flow": "Total"}
UNCATEGORIZED_LABEL = "Non catégorisé"
SECTION_SIGNS = {key: sign for key, _, sign in SECTIONS}


def _cents(amount: float) -> int:
    return round(amount * 100)


def _section_tree(context, lines: list, sign: int, threshold_pct: float, depth: int) -> tuple[list[dict], list[dict]]:
    """Categories of one section as drawable nodes, largest first, plus what is left out.

    Each node is {key, label, cents, children}. With depth 2 a category that has several
    sub-category rows is worth the sum of the ones drawn; a sub-category whose net has
    the wrong sign is left out and reported. A category whose lines all sit directly on
    it gets no artificial child.
    """
    accumulators = _accumulate(context, lines)
    accumulators = _fold_small(accumulators, _small_keys(accumulators, threshold_pct))
    children_by_parent: dict[str, list] = {}
    for acc in accumulators.values():
        if acc.spec.level > 0:
            children_by_parent.setdefault(acc.spec.parent_key, []).append(acc)

    nodes: list[dict] = []
    omitted: list[dict] = []
    for root in (acc for acc in accumulators.values() if acc.spec.level == 0):
        label = UNCATEGORIZED_LABEL if root.spec.key == "uncat" else root.spec.label
        kids = children_by_parent.get(root.spec.key, []) if depth == 2 else []
        if root.spec.key == SMALL_KEY or (len(kids) == 1 and kids[0].spec.key.endswith(":direct")):
            kids = []
        if not kids:
            cents = _cents(sign * root.total)
            if cents > 0:
                nodes.append({"key": root.spec.key, "label": label, "cents": cents, "children": []})
            elif cents < 0:
                omitted.append({"label": label, "amount": cents / 100})
            continue
        drawn = []
        for kid in kids:
            cents = _cents(sign * kid.total)
            if cents > 0:
                drawn.append({"key": f"{root.spec.key}/{kid.spec.key}", "label": kid.spec.label, "cents": cents})
            elif cents < 0:
                omitted.append({"label": f"{label} : {kid.spec.label}", "amount": cents / 100})
        drawn.sort(key=lambda child: (-child["cents"], child["label"]))
        if len(drawn) > MAX_CHILDREN:
            rest = drawn[MAX_CHILDREN - 1:]
            drawn = drawn[: MAX_CHILDREN - 1] + [
                {
                    "key": f"{root.spec.key}/others",
                    "label": "Autres",
                    "cents": sum(child["cents"] for child in rest),
                }
            ]
        if drawn:
            nodes.append(
                {
                    "key": root.spec.key,
                    "label": label,
                    "cents": sum(child["cents"] for child in drawn),
                    "children": drawn,
                }
            )
    nodes.sort(key=lambda node: (node["key"] == SMALL_KEY, -node["cents"], node["label"]))
    return nodes, omitted


def _has_line_filters(params: PivotParams) -> bool:
    """True when the report keeps only some lines (category, text or amount filters)."""
    return bool(
        params.category_ids
        or params.exclude_category_ids
        or params.text
        or params.amount_min is not None
        or params.amount_max is not None
    )


def _net_savings_cents(session: Session, scope: CurrencyScope, start: date, end: date, savings_ids: set[int]) -> int:
    """Net amount moved to savings accounts over the period, in cents (negative: taken back).

    Counts the transfers between a savings account and a non-savings account of the
    report scope: linked pairs (read on the savings side), and pending transfers whose
    target account is known. A transfer with no known other side is ignored. A pair in two
    currencies is read on the everyday side, in the currency of the report.
    """
    in_scope = (lambda account_id: True) if scope.account_ids is None else set(scope.account_ids).__contains__
    transfers = session.exec(
        select(Transaction).where(
            Transaction.is_transfer.is_(True), Transaction.date >= start, Transaction.date <= end
        )
    ).all()
    partner_ids = {t.linked_transaction_id for t in transfers if t.linked_transaction_id is not None}
    partner_accounts = {
        t.id: t.account_id
        for t in session.exec(select(Transaction).where(Transaction.id.in_(partner_ids))).all()
    } if partner_ids else {}

    foreign_ids = {
        account.id
        for account in session.exec(select(Account).where(Account.id.in_(savings_ids))).all()
        if account_currency(account) != scope.currency
    }
    total = 0
    for transfer in transfers:
        if transfer.linked_transaction_id is not None:
            other = partner_accounts.get(transfer.linked_transaction_id)
        else:
            other = transfer.transfer_target_account_id
        if other is None:
            continue
        if transfer.account_id in savings_ids:
            if other not in savings_ids and in_scope(other) and transfer.account_id not in foreign_ids:
                total += _cents(transfer.amount)
        elif (
            (transfer.linked_transaction_id is None or other in foreign_ids)
            and other in savings_ids
            and in_scope(transfer.account_id)
        ):
            # Pending transfer, or savings in another currency, seen from the everyday
            # account: money leaving it is saved.
            total -= _cents(transfer.amount)
    return total


def run_sankey(
    session: Session,
    params: PivotParams,
    direction: str = "expense",
    depth: int = 2,
    today: Optional[date] = None,
) -> dict:
    """Nodes and links of a Sankey for these report filters.

    The report's rows, columns and comparison are ignored, and transfers are always left
    out of the category flows (in the "flow" shape they feed the savings branch).
    Returns start, end, direction, depth, nodes [{key, label, column, total}], links
    [{source, target, value}], omitted [{label, amount}], savings_mode ("transfers",
    "remainder", or None outside the flow shape), unspecified_accounts, and the currency of the
    amounts with the other_currencies left out, as in run_pivot.
    """
    if direction not in sankey_directions(params):
        raise ValidationError(
            f"Sankey direction {direction} is not possible with direction={params.direction}",
            f"Sens {direction} impossible : l'état est limité à « {params.direction} » "
            f"(possible : {', '.join(sankey_directions(params))}).",
        )
    if depth not in (1, 2):
        raise ValidationError("Sankey depth must be 1 or 2", "La profondeur du Sankey vaut 1 ou 2.")

    params = params.model_copy(
        update={"rows": "category_tree", "columns": "none", "compare": "none", "exclude_transfers": True}
    )
    start, end = _resolve_range(session, params, today)
    scope = report_scope(session, params)
    context = build_context(session, params)
    by_section = _split_sections(context, filtered_lines(session, params, start, end))

    nodes: list[dict] = []
    links: list[dict] = []
    omitted: list[dict] = []

    def add_node(key: str, label: str, column: int, cents: int) -> None:
        nodes.append({"key": key, "label": label, "column": column, "total": cents / 100})

    def add_link(source: str, target: str, cents: int) -> None:
        links.append({"source": source, "target": target, "value": cents / 100})

    def tree(section: str, tree_depth: int) -> list[dict]:
        section_nodes, section_omitted = _section_tree(
            context, by_section[section], SECTION_SIGNS[section], params.small_threshold_pct, tree_depth
        )
        omitted.extend(section_omitted)
        return section_nodes

    def draw_outflow(categories: list[dict], hub_column: int) -> int:
        """Hub -> category -> sub-category, to the right of the hub. Returns the total."""
        for category in categories:
            key = f"out:{category['key']}"
            add_node(key, category["label"], hub_column + 1, category["cents"])
            add_link(HUB_KEY, key, category["cents"])
            for child in category["children"]:
                child_key = f"out:{child['key']}"
                add_node(child_key, child["label"], hub_column + 2, child["cents"])
                add_link(key, child_key, child["cents"])
        return sum(category["cents"] for category in categories)

    savings_mode = None
    unspecified: list[dict] = []

    if direction == "expense":
        total = draw_outflow(tree("expense", depth), 0)
        hub_column = 0
    elif direction == "income":
        categories = tree("income", depth)
        category_column = 1 if depth == 2 else 0
        hub_column = category_column + 1
        for category in categories:
            key = f"in:{category['key']}"
            add_node(key, category["label"], category_column, category["cents"])
            add_link(key, HUB_KEY, category["cents"])
            for child in category["children"]:
                child_key = f"in:{child['key']}"
                add_node(child_key, child["label"], 0, child["cents"])
                add_link(child_key, key, child["cents"])
        total = sum(category["cents"] for category in categories)
    else:
        hub_column = 1
        # Income stops at the category so the whole flow fits in four columns.
        incomes = tree("income", 1)
        for category in incomes:
            key = f"in:{category['key']}"
            add_node(key, category["label"], 0, category["cents"])
            add_link(key, HUB_KEY, category["cents"])
        income_total = sum(category["cents"] for category in incomes)
        expense_total = draw_outflow(tree("expense", depth), hub_column)

        accounts = session.exec(select(Account)).all()
        # An account tracked separately (a child's savings) is not the user's savings,
        # as in month_status.
        savings_ids = {
            a.id for a in accounts if a.availability in SAVINGS_AVAILABILITIES and not a.tracked_separately
        }
        unspecified = [
            {"id": a.id, "name": a.name} for a in accounts if not a.is_closed and a.availability is None
        ]
        if savings_ids and not _has_line_filters(params):
            savings_mode = "transfers"
            saved = _net_savings_cents(session, scope, start, end, savings_ids)
            rest_labels = ("Reste sur les comptes", "Puisé sur les comptes")
        else:
            savings_mode = "remainder"
            saved = 0
            rest_labels = ("Solde", "Puisé dans les réserves")
        rest = income_total - expense_total - saved

        inflow = income_total
        if saved > 0:
            add_node("savings", "Épargne", 2, saved)
            add_link(HUB_KEY, "savings", saved)
        elif saved < 0:
            add_node("from_savings", "Repris sur l'épargne", 0, -saved)
            add_link("from_savings", HUB_KEY, -saved)
            inflow += -saved
        if rest > 0:
            add_node("rest", rest_labels[0], 2, rest)
            add_link(HUB_KEY, "rest", rest)
        elif rest < 0:
            add_node("from_accounts", rest_labels[1], 0, -rest)
            add_link("from_accounts", HUB_KEY, -rest)
            inflow += -rest
        total = inflow

    if links:
        nodes.append({"key": HUB_KEY, "label": HUB_LABELS[direction], "column": hub_column, "total": total / 100})
    nodes.sort(key=lambda node: node["column"])

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "currency": scope.currency,
        "other_currencies": currencies_left_out(session, scope, start, end),
        "direction": direction,
        "depth": depth,
        "nodes": nodes,
        "links": links,
        "omitted": omitted,
        "savings_mode": savings_mode,
        "unspecified_accounts": unspecified,
    }
