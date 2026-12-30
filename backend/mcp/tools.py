"""MCP tools exposed to Claude. Each tool is a thin wrapper over a service."""

import math
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator, Literal

from fastapi.encoders import jsonable_encoder
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError
from sqlmodel import Session, select

from backend import database, server_mode
from backend.mcp.loan_tools import register_loan_tools
from backend.mcp.portfolio_tools import register_portfolio_tools
from backend.mcp.subscription_tools import register_subscription_tools
from backend.mcp.session import tool_session
from backend.models import Account, Category
from backend.schemas import (
    AccountCreate,
    CategoryCreate,
    DashboardBlockCreate,
    DashboardBlockUpdate,
    ImportLineEdit,
    PersonCreate,
    PivotParams,
    ReportParams,
    RuleCondition,
    RuleCreate,
    TransactionSplitCreate,
)
from backend.services import (
    accounts_service,
    backup as backup_service,
    categories_service,
    checks,
    dashboard,
    help_docs,
    import_dispatch,
    month_status as month_status_service,
    persons_service,
    pivot,
    reporting,
    rules_service,
    sankey,
    saved_reports_service,
    savings,
    search,
    suggestions_service,
    transactions_service,
    transfer_matcher,
    watchlist_service,
)
from backend.services.csv_statement import CsvMapping
from backend.services.errors import ServiceError
from backend.services.net_worth import AccountChoice, Tracked
from backend.services.review import build_review
from backend.services.suggestions_service import category_path
from backend.services.ofx_parser import is_ofx

READ = "lecture"
WRITE = "écriture"

# Name of every registered tool -> "lecture" | "écriture". The Options tab reads it.
TOOL_KINDS: dict[str, str] = {
    "list_accounts": READ,
    "list_persons": READ,
    "list_categories": READ,
    "search_transactions": READ,
    "month_status": READ,
    "available_savings": READ,
    "run_report": READ,
    "check_data": READ,
    "list_pending_suggestions": READ,
    "create_account": WRITE,
    "update_account": WRITE,
    "create_person": WRITE,
    "update_person": WRITE,
    "create_category": WRITE,
    "update_category": WRITE,
    "archive_category": WRITE,
    "category_usage": READ,
    "merge_category": WRITE,
    "delete_category": WRITE,
    "assign_transfer": WRITE,
    "update_transaction": WRITE,
    "update_transaction_amounts": WRITE,
    "get_transaction_splits": READ,
    "update_transaction_splits": WRITE,
    "flag_transaction": WRITE,
    "delete_transactions": WRITE,
    "create_backup": WRITE,
    "propose_categories": WRITE,
    "list_rules": READ,
    "preview_rule": READ,
    "list_unrecognized_payees": READ,
    "rule_conflicts": READ,
    "propose_rule": WRITE,
    "update_rule": WRITE,
    "disable_rule": WRITE,
    "delete_rule": WRITE,
    "import_analyze": READ,
    "import_commit": WRITE,
    "search_help": READ,
    "read_help": READ,
    "list_saved_reports": READ,
    "run_pivot": READ,
    "run_sankey": READ,
    "get_review": READ,
    "save_report": WRITE,
    "delete_saved_report": WRITE,
    "get_dashboard": READ,
    "add_dashboard_block": WRITE,
    "list_loans": READ,
    "list_subscriptions": READ,
    "track_subscription": WRITE,
    "link_subscription_transactions": WRITE,
    "update_subscription": WRITE,
    "get_loan": READ,
    "propose_loan_payments": READ,
    "search_loan_payment": READ,
    "create_loan": WRITE,
    "update_loan": WRITE,
    "set_loan_schedule": WRITE,
    "link_loan_payments": WRITE,
    "unlink_loan_payment": WRITE,
    "recalibrate_loan": WRITE,
    "update_dashboard_block": WRITE,
    "remove_dashboard_block": WRITE,
    "list_watchlist": READ,
    "list_portfolio_accounts": READ,
    "get_portfolio": READ,
    "list_securities": READ,
    "list_portfolio_operations": READ,
    "list_portfolio_gains": READ,
    "list_security_prices": READ,
    "create_security": WRITE,
    "update_security": WRITE,
    "add_portfolio_operation": WRITE,
    "update_portfolio_operation": WRITE,
    "delete_portfolio_operations": WRITE,
    "set_security_prices": WRITE,
    "save_portfolio_statement": WRITE,
    "create_transaction": WRITE,
}

CategoryKind = Literal["depense", "revenu", "transfert"]
Availability = Literal["daily", "immediate", "locked", "invested", "debt"]
RuleField = Literal["payee", "memo", "raw_payee"]
RuleMatchType = Literal["contient", "exact", "regex", "commence"]
RuleDirection = Literal["any", "expense", "income"]
RuleClearable = Literal["amount_min", "amount_max", "scope_account_id", "name", "extra_conditions"]

BlockDisplay = Literal["table", "bars", "line", "area", "donut", "kpi", "sankey"]
BlockWidth = Literal["third", "half", "full"]
# Superset of what any display accepts: balance is for kpi only and both for bars and line,
# a pairing checked by dashboard.normalize_options, which explains the refusal in French.
BlockSection = Literal["expense", "income", "balance", "both"]
SankeyDirection = Literal["expense", "income", "flow"]
BuiltinBlock = Literal[
    "net_worth", "alerts", "balance_history", "top_categories", "by_account", "by_person"
]

# Shared by the descriptions of the tools that take pivot parameters.
PIVOT_PARAMS_HELP = (
    "params (paramètres d'un état du tableau croisé, tous facultatifs) : period "
    "(current_month, previous_month, current_quarter, previous_quarter, year = année en "
    "cours, previous_year, last_12_months, all, custom avec date_from et date_to au format "
    "AAAA-MM-JJ) ; rows = les lignes (category_tree = catégories et sous-catégories, "
    "category, subcategory, report_group, account, person, account_type = type du compte, "
    "availability = disponibilité du compte, payee) ; columns (none, month, quarter, year, "
    "account, person, account_type, availability) ; compare (none, previous_period, "
    "previous_year) ; direction (all, expense, income) ; filtres account_ids, person_ids, "
    "category_ids, exclude_category_ids (listes d'ids, une catégorie parente couvre ses "
    "sous-catégories), account_types (liste de types de compte tels que list_accounts les "
    "donne : courant, epargne, carte, especes, titres...) et availabilities (liste parmi "
    "daily, immediate, locked, invested, debt, et none pour les comptes sans disponibilité) : "
    "ces filtres de comptes se croisent entre eux ; text (tiers ou mémo), amount_min, "
    "amount_max ; exclude_transfers "
    "(true par défaut : écarte les virements entre comptes et les montants rangés dans une "
    "catégorie de type transfert) ; include_closed_accounts (true par défaut) ; small_threshold_pct "
    "(1 par défaut : les lignes pesant moins que ce pourcentage du total de leur section "
    "sont regroupées dans la ligne Petite somme, la plus petite d'abord, tant que cette ligne "
    "reste elle-même sous ce pourcentage ; 0 pour ne rien regrouper) ; "
    "include_securities_gains (false par défaut : ajoute les lignes Plus-values des titres et "
    "Moins-values des titres, calculées depuis les cours des titres, sans tenir compte des "
    "filtres de catégorie ; ce ne sont pas des opérations) ; include_loan_principal (false par "
    "défaut : ajoute aux dépenses la ligne Capital remboursé sous la catégorie des crédits, pour "
    "les mensualités payées depuis un compte de l'état ; intérêts et assurance suivent alors le "
    "compte qui paie et ne sont comptés qu'une fois ; sans effet si exclude_transfers vaut false). Une période "
    "relative (year, last_12_months...) se recalcule à chaque lancement."
)
BLOCK_HELP = (
    "display : table, bars, line et area (exigent des colonnes temporelles month, quarter "
    "ou year), donut, kpi (chiffre clé) ou sankey (exige rows = category_tree). width : "
    "third, half ou full (un tiers, la moitié ou toute la largeur). section : la partie de "
    "l'état dessinée par un graphique, expense (défaut) ou income, balance pour kpi "
    "seulement, et both pour bars et line seulement (bars : revenus au-dessus de zéro, dépenses "
    "en dessous, solde en courbe ; line : courbes des revenus, des dépenses et du solde, "
    "rempli en vert au-dessus de zéro et en rouge en dessous). Pour un sankey : sankey_direction (expense = Dépenses vers catégories vers "
    "sous-catégories, income = l'inverse pour les revenus, flow = flux complet revenus "
    "vers Total vers dépenses, épargne et reste ; flow exige un état avec direction all) "
    "et sankey_depth (1 = catégories, 2 = avec sous-catégories). position : rang dans "
    "l'ordre de lecture, 0 = premier (les blocs se suivent de gauche à droite puis "
    "passent à la ligne)."
)
MAX_PIVOT_ROWS = 60

MAX_PROPOSALS = 500
MAX_DELETIONS = 100
MAX_AMOUNT_CORRECTIONS = 100
IMPORT_EXTENSIONS = (".qif", ".ofx", ".csv", ".tsv")
IMPORT_PATH_SERVER_MESSAGE = (
    "Sur un serveur, import_analyze ne lit pas les fichiers de votre PC : "
    "importez le relevé depuis l'onglet Import"
)
MAX_IMPORT_BYTES = import_dispatch.MAX_IMPORT_BYTES
IMPORT_SAMPLE_SIZE = 20


class CategoryProposal(BaseModel):
    """One proposed categorization: a transaction, the category suggested for it, a reason."""

    transaction_id: int
    category_id: int
    reason: str | None = None


class AmountCorrection(BaseModel):
    """One amount correction: a transaction and its new signed amount."""

    transaction_id: int
    amount: float


class SplitPart(BaseModel):
    """One part of a split sent by update_transaction_splits: a category, a signed amount, a memo."""

    category_id: int
    amount: float
    memo: str | None = None


@contextmanager
def _run() -> Iterator[Session]:
    """Open a Session for one tool call; business errors become readable ToolErrors."""
    try:
        with tool_session() as session:
            yield session
    except database.DatabaseLocked as exc:
        # The route guard answers 423 before any tool: this is a lock during the call.
        raise ToolError("NovaCompte est verrouillé : déverrouillez l'application, puis réessayez.") from exc
    except ServiceError as exc:
        raise ToolError(exc.message_fr or exc.message) from exc
    except PydanticValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])} : {err['msg']}"
            for err in exc.errors()
        )
        raise ToolError(f"Valeurs invalides ({details}).") from exc


def _report_params(
    session: Session, saved_report_id: int | None, params: PivotParams | None
) -> PivotParams:
    """Pivot parameters from a saved report id or given directly (exactly one of the two)."""
    if (saved_report_id is None) == (params is None):
        raise ToolError("Indiquer soit saved_report_id, soit params (un seul des deux).")
    if saved_report_id is not None:
        return saved_reports_service.pivot_params_of(
            saved_reports_service.get_saved_report(session, saved_report_id)
        )
    return params


def _truncate_pivot(result: dict, max_rows: int) -> dict:
    """Keep at most max_rows rows per section, telling when and how much was cut."""
    for section in result["sections"]:
        rows = section["rows"]
        section["rows_total"] = len(rows)
        section["truncated"] = len(rows) > max_rows
        section["rows"] = rows[:max_rows]
    return result


def _block_options(
    section: str | None, sankey_direction: str | None, sankey_depth: int | None
) -> dict[str, Any]:
    """Display options of a block from the tool parameters actually given."""
    return _given(section=section, direction=sankey_direction, depth=sankey_depth)


def _given(**fields: Any) -> dict[str, Any]:
    """Keep only the parameters the caller actually passed (not None)."""
    return {name: value for name, value in fields.items() if value is not None}


def _rule_draft(**fields: Any) -> RuleCreate:
    """Build a rule draft from tool parameters; unset optionals keep the schema defaults."""
    return RuleCreate(**_given(**fields))


def _account_dict(account) -> dict[str, Any]:
    """Serialize an account for Claude."""
    return {
        "id": account.id,
        "name": account.name,
        "type": account.type,
        "institution": account.institution,
        "currency": account.currency,
        "owner_id": account.person_id,
        "availability": account.availability,
        "exclude_from_uncategorized": account.exclude_from_uncategorized,
        "tracked_separately": account.tracked_separately,
        "is_closed": account.is_closed,
        "is_favorite": account.is_favorite,
        "has_portfolio": account.has_portfolio,
        "opening_balance": account.opening_balance,
        "opening_date": account.opening_date.isoformat(),
        "notes": account.notes,
    }


def _person_dict(person) -> dict[str, Any]:
    """Serialize a person for Claude."""
    return {"id": person.id, "name": person.name, "color": person.color}


def _category_dict(category) -> dict[str, Any]:
    """Serialize a category for Claude (flat, without children)."""
    return {
        "id": category.id,
        "parent_id": category.parent_id,
        "name": category.name,
        "kind": category.kind,
        "report_group": category.report_group,
        "color": category.color,
        "is_archived": category.is_archived,
    }


def _update_transaction(
    session: Session,
    transaction_id: int,
    category_id: int | None,
    clear_category: bool,
    memo: str | None,
) -> dict[str, Any]:
    """Apply update_transaction's change and serialize the transaction for Claude.

    memo None means "not given" (the MCP parameter is optional), so the memo is kept;
    an empty string clears it.
    """
    memo_arg: Any = {} if memo is None else {"memo": memo}
    transaction = transactions_service.set_category_and_memo(
        session, transaction_id, category_id, clear_category, **memo_arg
    )
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    category = categories.get(transaction.category_id) if transaction.category_id else None
    return {
        "id": transaction.id,
        "date": transaction.date.isoformat(),
        "amount": transaction.amount,
        "payee": transaction.payee,
        "memo": transaction.memo,
        "category_id": transaction.category_id,
        "category_path": category_path(category, categories) if category else None,
        "is_transfer": transaction.is_transfer,
    }


def _delete_transactions(session: Session, transaction_ids: list[int]) -> dict[str, Any]:
    """Delete the transactions (backup first, all or nothing) and return the summary."""
    return transactions_service.delete_transactions(session, transaction_ids)


def _create_named_backup(name: str) -> dict[str, Any]:
    """Take a named backup of the database now (create_backup tool) and describe it for Claude.

    The name is required, unlike the app's optional field: an unnamed backup would be an
    automatic one, removed by the cleanup, which defeats a restore point chosen before a risky
    action. A name with no letter or digit (empty, or only forbidden characters that would all
    become '-') is refused for the same reason: it would not say what the backup is for. The
    call goes through _run() so a locked application answers like any other tool.
    """
    label = backup_service.clean_label(name)
    if not any(char.isalnum() for char in label):
        raise ToolError("Donner un nom à la sauvegarde (name), par exemple \"avant suppression doublons\".")
    with _run():
        if database.DB_PATH is None or not database.DB_PATH.exists():
            raise ToolError("Base de données introuvable : aucune sauvegarde créée.")
        path = backup_service.create_backup(database.DB_PATH, database.BACKUPS_DIR, label)
    created_at = datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    return {"filename": path.name, "label": backup_service.backup_label(path.name), "created_at": created_at}


def _category_tree(categories: list) -> list[dict]:
    """Nest categories under their parent, sorted by name; orphans become roots."""
    by_parent: dict[int | None, list] = {}
    known_ids = {category.id for category in categories}
    for category in categories:
        parent_id = category.parent_id if category.parent_id in known_ids else None
        by_parent.setdefault(parent_id, []).append(category)

    def build(parent_id: int | None) -> list[dict]:
        nodes = sorted(by_parent.get(parent_id, []), key=lambda c: c.name.casefold())
        return [
            {
                "id": category.id,
                "name": category.name,
                "kind": category.kind,
                "report_group": category.report_group,
                "color": category.color,
                "is_archived": category.is_archived,
                "children": build(category.id),
            }
            for category in nodes
        ]

    return build(None)


def register_tools(server: MCPServer) -> None:
    """Register every NovaCompte tool on the MCP server.

    Each tool's description= is what Claude reads to decide when to call it: keep it precise,
    in French. Every new tool must also be added to TOOL_KINDS.
    """
    @server.tool(
        name="list_accounts",
        description=(
            "Liste tous les comptes : id, nom, type, établissement, devise, propriétaire "
            "(owner_name, null si aucun), disponibilité (daily, immediate, locked, invested, debt ou "
            "null si non renseignée), compte fermé ou non (is_closed), compte suivi à part ou non "
            "(tracked_separately : compte commun ou d'un enfant, hors patrimoine de l'utilisateur) "
            "et solde courant (balance, arrondi à 2 décimales)."
        ),
    )
    def list_accounts() -> list[dict]:
        with _run() as session:
            owners = {p.id: p.name for p in persons_service.list_persons(session)}
            return [
                {
                    "id": account.id,
                    "name": account.name,
                    "type": account.type,
                    "institution": account.institution,
                    "currency": account.currency,
                    "owner_id": account.person_id,
                    "owner_name": owners.get(account.person_id),
                    "availability": account.availability,
                    "is_closed": account.is_closed,
                    "tracked_separately": account.tracked_separately,
                    "balance": round(
                        accounts_service.get_account_balance(session, account.id), 2
                    ),
                }
                for account in accounts_service.list_accounts(session)
            ]

    @server.tool(
        name="list_persons",
        description="Liste les personnes (propriétaires de comptes) : id, nom, couleur.",
    )
    def list_persons() -> list[dict]:
        with _run() as session:
            return [
                {"id": person.id, "name": person.name, "color": person.color}
                for person in persons_service.list_persons(session)
            ]

    @server.tool(
        name="list_categories",
        description=(
            "Renvoie l'arbre des catégories : chaque catégorie a id, name, kind (depense, "
            "revenu ou transfert), report_group, color (#rrggbb ou null), is_archived et children (ses "
            "sous-catégories). Les ids servent à filtrer une recherche ou à proposer une "
            "catégorie."
        ),
    )
    def list_categories() -> list[dict]:
        with _run() as session:
            return _category_tree(categories_service.list_categories(session))

    @server.tool(
        name="search_transactions",
        description=(
            "Cherche des transactions sur tous les comptes. Critères optionnels et "
            "combinables : amount (valeur ABSOLUE, le signe est ignoré), tolerance (écart "
            "accepté sur le montant, 0,01 par défaut), direction ('expense' ne garde que les "
            "dépenses, 'income' que les revenus, 'any' les deux : c'est direction qui filtre "
            "le signe, pas amount), text (cherché dans le libellé, le libellé brut et le "
            "mémo, sans tenir compte de la casse ni des accents), account_id, date_from et "
            "date_to (AAAA-MM-JJ), category_id, uncategorized_only, flagged_only (opérations "
            "marquées \"!\" par l'utilisateur). Résultats triés par date "
            "décroissante, limités à limit (50 par défaut, 500 max). Renvoie {total, items} : "
            "total compte toutes les correspondances ; chaque item donne id, date, amount "
            "(négatif pour une dépense), compte, libellé, mémo, chemin de catégorie, "
            "is_transfer, is_split (opération ventilée : ses parts se lisent avec "
            "get_transaction_splits), le marqueur (flagged, flag_note) et la proposition de "
            "catégorie en attente éventuelle."
        ),
    )
    def search_transactions(
        amount: float | None = None,
        tolerance: float = 0.01,
        direction: Literal["any", "expense", "income"] = "any",
        text: str | None = None,
        account_id: int | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        category_id: int | None = None,
        uncategorized_only: bool = False,
        flagged_only: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        if tolerance < 0:
            raise ToolError("La tolérance ne peut pas être négative.")
        with _run() as session:
            return search.search_transactions(
                session,
                amount=amount,
                tolerance=tolerance,
                direction=direction,
                text=text,
                account_id=account_id,
                date_from=date_from,
                date_to=date_to,
                category_id=category_id,
                uncategorized_only=uncategorized_only,
                flagged_only=flagged_only,
                limit=limit,
            )

    @server.tool(
        name="month_status",
        description=(
            "Bilan d'un mois (month au format AAAA-MM, mois en cours par défaut), virements "
            "liés exclus : revenus, dépenses, mis de côté (revenus moins dépenses), taux "
            "d'épargne, virements du mois vers les comptes d'épargne, top des catégories de "
            "dépense et comparaison avec le mois précédent. La réponse contient des "
            "avertissements (transactions non catégorisées, virements probables non liés) à "
            "répéter à l'utilisateur car ils peuvent fausser le chiffre mis de côté. Les comptes "
            "suivis à part (tracked_separately) sont exclus des montants, virements vers "
            "l'épargne compris. Les montants sont dans une seule devise (currency) ; "
            "other_currencies nomme celles qui ne sont pas comptées, à signaler."
        ),
    )
    def month_status(month: str | None = None) -> dict[str, Any]:
        with _run() as session:
            return month_status_service.month_status(session, month)

    @server.tool(
        name="available_savings",
        description=(
            "Soldes des comptes ouverts regroupés par disponibilité : immediate (épargne "
            "disponible tout de suite, avec son total), locked (bloquée), invested (investie), "
            "daily (comptes courants, à part), et la liste des comptes dont la disponibilité "
            "n'est pas renseignée (unspecified_accounts), à signaler à l'utilisateur. Les "
            "comptes fermés et les comptes suivis à part (tracked_separately) sont exclus."
        ),
    )
    def available_savings() -> dict[str, Any]:
        with _run() as session:
            return savings.available_savings(session)

    @server.tool(
        name="run_report",
        description=(
            "Lance l'état (rapport) de l'application pour les questions que les autres outils "
            "ne couvrent pas. period : current_month, previous_month, year ou custom (custom "
            "exige date_from et date_to au format AAAA-MM-JJ). group_by : category, "
            "subcategory, report_group, month, account ou person. scope : all, account ou "
            "person (account et person exigent scope_id). exclude_transfers vaut true par "
            "défaut : il écarte les virements entre comptes et les montants rangés dans une "
            "catégorie de type transfert. Renvoie {rows: [{label, total, count}], total, "
            "currency, other_currencies} : une seule devise par état, other_currencies nomme "
            "celles qui ne sont pas comptées (viser leurs comptes avec scope pour les lire)."
        ),
    )
    def run_report(
        period: Literal["current_month", "previous_month", "year", "custom"],
        group_by: Literal["category", "subcategory", "report_group", "month", "account", "person"],
        date_from: date | None = None,
        date_to: date | None = None,
        scope: Literal["all", "account", "person"] = "all",
        scope_id: int | None = None,
        exclude_transfers: bool = True,
    ) -> dict[str, Any]:
        if period == "custom":
            if date_from is None or date_to is None:
                raise ToolError(
                    "Période personnalisée : date_from et date_to sont obligatoires "
                    "(format AAAA-MM-JJ)."
                )
            if date_from > date_to:
                raise ToolError("date_from doit être antérieure ou égale à date_to.")
        if scope != "all" and scope_id is None:
            raise ToolError(f"Le périmètre '{scope}' exige scope_id.")
        params = ReportParams(
            period=period,
            date_from=date_from,
            date_to=date_to,
            scope=scope,
            scope_id=scope_id,
            group_by=group_by,
            exclude_transfers=exclude_transfers,
        )
        with _run() as session:
            result = reporting.run_report(session, params)
        return {
            "rows": [{**row, "total": round(row["total"], 2)} for row in result["rows"]],
            "total": round(result["total"], 2),
            "currency": result["currency"],
            "other_currencies": result["other_currencies"],
        }

    @server.tool(
        name="check_data",
        description=(
            "Contrôle la qualité des données : transactions non catégorisées par compte (hors "
            "comptes marqués exclude_from_uncategorized et comptes clos), "
            "propositions de catégorie en attente, virements probables non confirmés, comptes "
            "sans disponibilité (hors comptes suivis à part), transactions ventilées dont la somme des parts diffère du "
            "montant, parts de ventilation sans catégorie (split_parts_without_category), références "
            "vers une ligne disparue (orphan_references), comptes Carte au solde positif après leur règlement "
            "(positive_cards : achat manquant ou règlement en trop), et "
            "date du dernier import par compte. À utiliser avant de se fier aux "
            "chiffres d'un bilan."
        ),
    )
    def check_data() -> dict[str, Any]:
        with _run() as session:
            return checks.check_data(session)

    @server.tool(
        name="list_pending_suggestions",
        description=(
            "Liste les propositions de catégorie en attente, avec la transaction concernée, "
            "la catégorie proposée et la raison. Une proposition ne modifie jamais la "
            "transaction : c'est l'utilisateur qui valide la catégorisation dans "
            "l'application (onglet des propositions). Renvoie {total, items} : les plus "
            "anciennes d'abord, au plus limit (100 par défaut, 500 max) ; total les compte toutes."
        ),
    )
    def list_pending_suggestions(limit: int = 100) -> dict[str, Any]:
        if not 1 <= limit <= 500:
            raise ToolError("limit doit être compris entre 1 et 500.")
        with _run() as session:
            proposals = suggestions_service.list_pending(session)
        return {"total": len(proposals), "items": proposals[:limit]}

    # ---- Outils d'écriture : comptes, personnes, catégories. Jamais de suppression de compte ou de personne. ----

    @server.tool(
        name="create_account",
        description=(
            "Crée un compte. name, type et opening_date (AAAA-MM-JJ) sont obligatoires. type : "
            "courant, carte, especes (daily), epargne = livret (immediate), epargne_bloquee = PEL, "
            "CEL, CAT (locked), assurance_vie (invested), pea (invested), per (locked), pee = "
            "épargne salariale (locked), titres = compte titres (invested) ; un compte crédit se "
            "crée avec son prêt (create_loan). Optionnels : person_id (propriétaire, voir "
            "list_persons), institution, currency (EUR par défaut), opening_balance (0 par "
            "défaut), availability (daily, immediate, locked, invested ou debt ; sans elle, celle "
            "du type entre parenthèses), notes et "
            "exclude_from_uncategorized (True : ses opérations non catégorisées ne comptent pas "
            "dans les totaux à faire, par exemple un compte commun tenu par quelqu'un d'autre) et "
            "tracked_separately (True : compte suivi à part, par exemple un compte commun ou celui "
            "d'un enfant ; il ne compte ni dans le patrimoine, ni dans les virements probables, ni "
            "dans l'épargne disponible). "
            "Renvoie le compte créé. Un compte ne se supprime pas via MCP."
        ),
    )
    def create_account(
        name: str,
        opening_date: date,
        type: str,
        person_id: int | None = None,
        institution: str | None = None,
        currency: str = "EUR",
        opening_balance: float = 0.0,
        availability: Availability | None = None,
        notes: str | None = None,
        exclude_from_uncategorized: bool = False,
        tracked_separately: bool = False,
    ) -> dict[str, Any]:
        with _run() as session:
            account = accounts_service.create_account(
                session,
                AccountCreate(
                    name=name,
                    opening_date=opening_date,
                    type=type,
                    person_id=person_id,
                    institution=institution,
                    currency=currency,
                    opening_balance=opening_balance,
                    availability=availability,
                    notes=notes,
                    exclude_from_uncategorized=exclude_from_uncategorized,
                    tracked_separately=tracked_separately,
                ),
            )
            return _account_dict(account)

    @server.tool(
        name="update_account",
        description=(
            "Modifie un compte (account_id). Seuls les paramètres fournis sont changés : name, "
            "type, institution, currency, opening_balance, opening_date (AAAA-MM-JJ), notes, "
            "person_id (propriétaire), availability (daily, immediate, locked, invested ou debt ; "
            "un nouveau type donné sans availability apporte la disponibilité de ce type, voir "
            "create_account), "
            "exclude_from_uncategorized (exclure ses non catégorisées des totaux), "
            "tracked_separately (compte suivi à part : hors patrimoine, virements probables et "
            "épargne disponible) et is_closed. Un compte ne se supprime pas via MCP : pour clôturer un compte, appeler "
            "update_account avec is_closed=True (is_closed=False le rouvre). Limite : on ne "
            "peut pas effacer une valeur facultative (par exemple retirer le propriétaire ou la "
            "disponibilité), seulement la remplacer. Renvoie le compte mis à jour."
        ),
    )
    def update_account(
        account_id: int,
        name: str | None = None,
        type: str | None = None,
        institution: str | None = None,
        currency: str | None = None,
        opening_balance: float | None = None,
        opening_date: date | None = None,
        notes: str | None = None,
        person_id: int | None = None,
        availability: Availability | None = None,
        exclude_from_uncategorized: bool | None = None,
        tracked_separately: bool | None = None,
        is_closed: bool | None = None,
    ) -> dict[str, Any]:
        changes = _given(
            name=name,
            type=type,
            institution=institution,
            currency=currency,
            opening_balance=opening_balance,
            opening_date=opening_date,
            notes=notes,
            person_id=person_id,
            availability=availability,
            exclude_from_uncategorized=exclude_from_uncategorized,
            tracked_separately=tracked_separately,
            is_closed=is_closed,
        )
        with _run() as session:
            return _account_dict(accounts_service.patch_account(session, account_id, **changes))

    @server.tool(
        name="create_person",
        description=(
            "Crée une personne (propriétaire possible de comptes) : name obligatoire, color "
            "facultative (ex. #3366ff). Renvoie la personne créée. Une personne ne se supprime "
            "pas via MCP."
        ),
    )
    def create_person(name: str, color: str | None = None) -> dict[str, Any]:
        with _run() as session:
            person = persons_service.create_person(session, PersonCreate(name=name, color=color))
            return _person_dict(person)

    @server.tool(
        name="update_person",
        description=(
            "Modifie une personne (person_id). Seuls name et color fournis sont changés ; on "
            "ne peut pas effacer la couleur, seulement la remplacer. Une personne ne se "
            "supprime pas via MCP. Renvoie la personne mise à jour."
        ),
    )
    def update_person(
        person_id: int, name: str | None = None, color: str | None = None
    ) -> dict[str, Any]:
        with _run() as session:
            return _person_dict(
                persons_service.patch_person(session, person_id, **_given(name=name, color=color))
            )

    @server.tool(
        name="create_category",
        description=(
            "Crée une catégorie. name et kind (depense, revenu ou transfert) sont obligatoires ; "
            "parent_id en fait une sous-catégorie (2 niveaux maximum, même kind que le parent, "
            "nom unique parmi ses voisines) ; report_group et color (au format #rrggbb, ex. "
            "#3366ff) sont facultatifs. Les règles de "
            "l'arbre sont appliquées, une erreur explique ce qui est refusé. Renvoie la "
            "catégorie créée. Une catégorie en trop se fusionne dans une autre "
            "(merge_category) ou, si rien ne l'utilise, se supprime (delete_category)."
        ),
    )
    def create_category(
        name: str,
        kind: CategoryKind,
        parent_id: int | None = None,
        report_group: str | None = None,
        color: str | None = None,
    ) -> dict[str, Any]:
        with _run() as session:
            category = categories_service.create_category(
                session,
                CategoryCreate(
                    name=name,
                    kind=kind,
                    parent_id=parent_id,
                    report_group=report_group,
                    color=color,
                ),
            )
            return _category_dict(category)

    @server.tool(
        name="update_category",
        description=(
            "Modifie ou déplace une catégorie (category_id). Seuls les paramètres fournis sont "
            "changés : name, kind (depense, revenu ou transfert), parent_id (la rattache à "
            "cette catégorie parente), report_group et color (#rrggbb ; une chaîne vide "
            "retire la couleur). parent_id absent signifie parent "
            "inchangé ; pour remonter une sous-catégorie à la racine, passer make_root=True "
            "(sans parent_id, sinon erreur). Les règles de l'arbre s'appliquent (2 niveaux, "
            "pas de cycle, même kind que le parent, nom unique parmi les voisines). Limite : "
            "on ne peut pas effacer report_group, seulement le remplacer. Renvoie la "
            "catégorie mise à jour. Les catégories du module Crédits (Intérêts d'emprunt, "
            "Assurance emprunteur) peuvent être renommées ou déplacées : il les retrouve par "
            "leur identifiant. "
            "Si le changement touche le nom, le type ou le parent d'une catégorie utilisée "
            "par des règles (elle ou ses sous-catégories), l'outil refuse et liste ces "
            "règles : les montrer à l'utilisateur, obtenir son accord, puis rappeler avec "
            "confirm_rules=True."
        ),
    )
    def update_category(
        category_id: int,
        name: str | None = None,
        kind: CategoryKind | None = None,
        parent_id: int | None = None,
        report_group: str | None = None,
        color: str | None = None,
        make_root: bool = False,
        confirm_rules: bool = False,
    ) -> dict[str, Any]:
        if make_root and parent_id is not None:
            raise ToolError(
                "parent_id et make_root=True sont incompatibles : choisir l'un ou l'autre."
            )
        changes = _given(
            name=name, kind=kind, parent_id=parent_id, report_group=report_group, color=color
        )
        if make_root:
            changes["parent_id"] = None
        with _run() as session:
            if not confirm_rules:
                rules = categories_service.rules_affected_by_change(session, category_id, changes)
                if rules:
                    listed = " ; ".join(f"{rule['label']} (vers {rule['category_path']})" for rule in rules)
                    raise ToolError(
                        f"{len(rules)} règle(s) utilisent cette catégorie : {listed}. Montrer cette "
                        "liste à l'utilisateur et obtenir son accord, puis rappeler avec "
                        "confirm_rules=True."
                    )
            return _category_dict(
                categories_service.patch_category(session, category_id, **changes)
            )

    @server.tool(
        name="archive_category",
        description=(
            "Archive une catégorie (is_archived=True, par défaut) ou la désarchive "
            "(is_archived=False). Une catégorie archivée n'est plus proposée mais n'est pas "
            "supprimée : ses transactions gardent leur catégorie. Pour la faire disparaître, "
            "la fusionner (merge_category) ou, si rien ne l'utilise, la supprimer "
            "(delete_category). Renvoie la catégorie mise à jour."
        ),
    )
    def archive_category(category_id: int, is_archived: bool = True) -> dict[str, Any]:
        with _run() as session:
            return _category_dict(
                categories_service.archive_category(session, category_id, is_archived)
            )

    @server.tool(
        name="category_usage",
        description=(
            "Compte ce qui utilise une catégorie (category_id) : transactions, parts de "
            "ventilation (splits), règles, mémoires de libellés (memories), propositions en "
            "attente (suggestions), sous-catégories (children) et opérations écrites par le "
            "module Crédits (loan_operations, qui interdisent fusion et suppression). À "
            "appeler avant merge_category ou delete_category pour montrer à l'utilisateur ce "
            "qui sera touché, règles nommées comprises. Renvoie {category, usage, rules_list} "
            "(rules_list : les règles qui visent la catégorie ou ses sous-catégories, "
            "[{id, label, category_path, status}])."
        ),
    )
    def category_usage(category_id: int) -> dict[str, Any]:
        with _run() as session:
            return categories_service.usage_detail(session, category_id)

    @server.tool(
        name="merge_category",
        description=(
            "Fusionne une catégorie (source_id) dans une autre (target_id) : les "
            "transactions, parts de ventilation, règles, mémoires de libellés (compteurs "
            "additionnés) et propositions passent sur la cible, sans marquer les opérations "
            "« catégorie manuelle », puis la source est supprimée. Comme le bouton Fusionner "
            "de l'onglet Catégories ; une sauvegarde de la base est créée juste avant. Avant "
            "d'appeler cet outil, montrer à l'utilisateur la source et la cible (chemin "
            "complet) et ce qui sera déplacé (category_usage, dont la liste des règles "
            "rules_list), et obtenir son accord explicite "
            "dans la conversation ; ne jamais fusionner de sa propre initiative. reason "
            "(obligatoire) dit pourquoi. Refusé : même catégorie, source qui a encore des "
            "sous-catégories (fusionner ou déplacer les sous-catégories d'abord), cible "
            "archivée, sens différent (dépense ou revenu), source tenue par le module Crédits. "
            "Renvoie {transactions_moved, splits_moved, rules_moved, backup}."
        ),
    )
    def merge_category(source_id: int, target_id: int, reason: str) -> dict[str, Any]:
        if not reason.strip():
            raise ToolError("Donner la raison de la fusion (reason).")
        with _run() as session:
            return categories_service.merge_category(session, source_id, target_id)

    @server.tool(
        name="delete_category",
        description=(
            "Supprime définitivement une catégorie (category_id) que plus rien n'utilise : "
            "aucune transaction, part de ventilation, règle ni sous-catégorie, par exemple "
            "un parent vidé par des fusions. Ses mémoires de libellés et propositions en "
            "attente partent avec elle. Une catégorie encore utilisée se fusionne "
            "(merge_category) ou s'archive (archive_category). Ne supprimer qu'à la demande "
            "de l'utilisateur ; reason (obligatoire) dit pourquoi. Renvoie {deleted, name}."
        ),
    )
    def delete_category(category_id: int, reason: str) -> dict[str, Any]:
        if not reason.strip():
            raise ToolError("Donner la raison de la suppression (reason).")
        with _run() as session:
            return categories_service.delete_unused_category(session, category_id)

    @server.tool(
        name="assign_transfer",
        description=(
            "Fait d'une opération un virement vers un autre compte (transaction_id, "
            "target_account_id). Si le compte cible contient l'opération opposée (montant "
            "inverse, 3 jours d'écart au plus, 15 pour un compte Carte), les deux "
            "sont reliées (state=linked). Sinon "
            "l'opération reste en attente de sa contrepartie (state=pending) : elle sera "
            "reliée automatiquement à l'import du compte cible. Avec create_mirror=True, "
            "l'opération opposée est créée dans le compte cible (state=mirror_created) : à "
            "réserver aux comptes qui ne reçoivent pas de relevé bancaire, sinon l'opération "
            "arriverait en double à l'import. Un débit vers un compte Crédit (prêt) ou Carte "
            "(règlement d'une carte à débit différé) reçoit toujours son opération opposée, sans "
            "create_mirror, sauf s'il est antérieur à la date d'ouverture de ce compte. "
            "Un virement n'a pas de catégorie : celle de "
            "l'opération est effacée. Refusé pour une opération ventilée, un compte cible "
            "clos ou le compte de l'opération elle-même. Pour défaire un virement, "
            "l'utilisateur donne une catégorie à l'opération dans l'application. Renvoie "
            "{state, linked_transaction_id}."
        ),
    )
    def assign_transfer(
        transaction_id: int, target_account_id: int, create_mirror: bool = False
    ) -> dict[str, Any]:
        with _run() as session:
            return transfer_matcher.assign_transfer(
                session, transaction_id, target_account_id, create_mirror
            )

    # ---- Correction d'opérations : à la demande explicite de l'utilisateur. ----

    @server.tool(
        name="update_transaction",
        description=(
            "Corrige directement la catégorie et/ou le mémo d'une opération "
            "(transaction_id), à n'utiliser que sur demande explicite de l'utilisateur : pour "
            "une simple suggestion, préférer propose_categories. category_id : nouvelle "
            "catégorie (non archivée) ; clear_category=True retire la catégorie (jamais avec "
            "category_id). memo : nouveau mémo, une chaîne vide l'efface ; absent, le mémo ne "
            "change pas. La date, le montant et le libellé ne sont jamais modifiés. Donner une "
            "catégorie à un virement le transforme en opération ordinaire (les deux côtés sont "
            "déliés), comme dans l'application. Refusé pour la catégorie d'une opération "
            "ventilée : changer alors ses parts avec update_transaction_splits. La catégorie posée est marquée manuelle, nourrit la mémoire des "
            "libellés et efface la proposition en attente. Renvoie l'opération mise à jour "
            "(id, date, amount, payee, memo, category_id, category_path, is_transfer)."
        ),
    )
    def update_transaction(
        transaction_id: int,
        category_id: int | None = None,
        clear_category: bool = False,
        memo: str | None = None,
    ) -> dict[str, Any]:
        if clear_category and category_id is not None:
            raise ToolError("Choisir category_id ou clear_category, pas les deux.")
        if category_id is None and not clear_category and memo is None:
            raise ToolError("Rien à modifier : donner category_id, clear_category ou memo.")
        with _run() as session:
            return _update_transaction(
                session, transaction_id, category_id, clear_category, memo
            )

    @server.tool(
        name="update_transaction_amounts",
        description=(
            "Corrige le montant d'une ou plusieurs opérations (corrections : liste de "
            "{transaction_id, amount}, 100 au plus par appel), par exemple des centimes perdus "
            "ou un montant mal saisi. Avant d'appeler cet outil, montrer à l'utilisateur la "
            "liste exacte (id, date, libellé, montant actuel, nouveau montant) et obtenir son "
            "accord explicite dans la conversation ; ne jamais corriger de sa propre "
            "initiative. Grouper en un seul appel les corrections d'une même demande : une "
            "seule sauvegarde de la base est créée, juste avant l'écriture. amount : nouveau "
            "montant signé (négatif pour une dépense, positif pour un revenu), arrondi au "
            "centime. reason (obligatoire) dit pourquoi. Tout ou rien : si une ligne est "
            "refusée (id inconnu ou en double, montant nul ou inchangé, opération ventilée, "
            "les deux côtés d'un même virement dans le lot), rien n'est corrigé et le message "
            "liste chaque ligne refusée avec sa raison ; la retirer et relancer. Une opération "
            "ventilée se corrige dans l'application, avec sa ventilation (update_transaction_splits "
            "ne change que la répartition, pas le total). Seul le montant "
            "change (date, libellé, mémo et catégorie restent) ; l'autre côté d'un virement "
            "relié prend le montant opposé. Pour le mémo, utiliser update_transaction. "
            "Renvoie {corrected, corrections: [{id, date, payee, previous_amount, amount, "
            "linked_transaction_id}], backup}."
        ),
    )
    def update_transaction_amounts(
        corrections: list[AmountCorrection], reason: str
    ) -> dict[str, Any]:
        if not corrections:
            raise ToolError("Aucune correction à faire.")
        if len(corrections) > MAX_AMOUNT_CORRECTIONS:
            raise ToolError(
                f"Trop de corrections en un seul appel ({len(corrections)}) : "
                f"{MAX_AMOUNT_CORRECTIONS} au maximum, envoyer par lots."
            )
        if any(not math.isfinite(line.amount) for line in corrections):
            raise ToolError("Montant invalide.")
        if not reason.strip():
            raise ToolError("Donner la raison de la correction (reason).")
        with _run() as session:
            return transactions_service.correct_amounts(
                session, [(line.transaction_id, line.amount) for line in corrections]
            )

    @server.tool(
        name="get_transaction_splits",
        description=(
            "Lit la ventilation d'une opération (transaction_id) : ses parts, chacune avec "
            "sa catégorie (category_id, category_path), son montant signé et son mémo. "
            "search_transactions signale une opération ventilée par is_split. Renvoie {id, "
            "date, amount, payee, memo, is_transfer, is_split, splits: [{id, category_id, "
            "category_path, amount, memo}]} ; splits est vide pour une opération non ventilée."
        ),
    )
    def get_transaction_splits(transaction_id: int) -> dict[str, Any]:
        with _run() as session:
            return transactions_service.describe_splits(session, transaction_id)

    @server.tool(
        name="update_transaction_splits",
        description=(
            "Remplace la ventilation d'une opération (transaction_id) : splits est la liste "
            "COMPLÈTE des nouvelles parts ({category_id, amount, memo facultatif}), deux au "
            "moins. Sert à changer la catégorie d'une part, à répartir autrement le montant ou "
            "à ventiler une opération qui ne l'était pas. Lire d'abord les parts actuelles avec "
            "get_transaction_splits et les recopier telles quelles pour celles qui ne changent "
            "pas (même catégorie, montant, mémo). Avant d'appeler cet outil, montrer à "
            "l'utilisateur les parts actuelles et les nouvelles, et obtenir son accord "
            "explicite dans la conversation ; ne jamais ventiler de sa propre initiative. "
            "amount : montant signé, du même signe que l'opération (négatif pour une dépense), "
            "arrondi au centime ; la somme des parts doit égaler le montant de l'opération, "
            "qui ne change pas. reason (obligatoire) dit pourquoi. Refusé, sans rien écrire, "
            "pour un virement, moins de deux parts, une part nulle, une catégorie inconnue ou "
            "archivée, ou une somme différente du montant. Retirer une ventilation reste à "
            "faire dans l'application. Une sauvegarde de la base est créée juste avant "
            "l'écriture. Renvoie l'opération comme get_transaction_splits, plus "
            "previous_splits (les parts d'avant) et backup."
        ),
    )
    def update_transaction_splits(
        transaction_id: int, splits: list[SplitPart], reason: str
    ) -> dict[str, Any]:
        if any(not math.isfinite(part.amount) for part in splits):
            raise ToolError("Montant invalide.")
        if not reason.strip():
            raise ToolError("Donner la raison de la correction (reason).")
        with _run() as session:
            return transactions_service.correct_splits(
                session,
                transaction_id,
                [
                    TransactionSplitCreate(
                        category_id=part.category_id, amount=part.amount, memo=part.memo
                    )
                    for part in splits
                ],
            )

    @server.tool(
        name="flag_transaction",
        description=(
            "Pose ou retire le marqueur \"!\" d'une opération (transaction_id) : un pense-bête "
            "pour la garder de côté quand l'utilisateur a un doute (achat inconnu, erreur "
            "possible, quelqu'un à qui demander). flagged=True (par défaut) la marque, avec une "
            "note courte facultative (note, 200 caractères au plus) ; flagged=False retire le "
            "marqueur et sa note. Rien d'autre de l'opération ne change. Pour retrouver les "
            "opérations marquées : search_transactions(flagged_only=True). Renvoie {id, date, "
            "amount, payee, flagged, flag_note}."
        ),
    )
    def flag_transaction(transaction_id: int, flagged: bool = True, note: str | None = None) -> dict[str, Any]:
        with _run() as session:
            transaction = transactions_service.set_flag(session, transaction_id, flagged, note)
            return {
                "id": transaction.id,
                "date": transaction.date.isoformat(),
                "amount": transaction.amount,
                "payee": transaction.payee,
                "flagged": transaction.flagged,
                "flag_note": transaction.flag_note,
            }

    @server.tool(
        name="delete_transactions",
        description=(
            "Supprime définitivement des opérations (transaction_ids, 100 au plus par "
            "appel), par exemple des doublons créés par un import. Avant d'appeler cet outil, "
            "montrer à l'utilisateur la liste exacte (id, date, libellé, montant) et obtenir "
            "son accord explicite dans la conversation ; ne jamais supprimer de sa propre "
            "initiative. reason (obligatoire) dit pourquoi. Une sauvegarde de la base est "
            "créée juste avant. Tout est refusé si un id est inconnu (rien n'est supprimé). "
            "Les ventilations et propositions des opérations supprimées partent avec elles ; "
            "l'autre côté d'un virement lié est délié et reste un virement en attente vers le "
            "compte de l'opération supprimée (un nouvel import de ce compte le relie). "
            "Renvoie {deleted, deleted_ids, unlinked_transfers, backup}."
        ),
    )
    def delete_transactions(transaction_ids: list[int], reason: str) -> dict[str, Any]:
        ids = list(dict.fromkeys(transaction_ids))
        if not ids:
            raise ToolError("Aucune opération à supprimer.")
        if len(ids) > MAX_DELETIONS:
            raise ToolError(
                f"Trop d'opérations en un seul appel ({len(ids)}) : "
                f"{MAX_DELETIONS} au maximum, envoyer par lots."
            )
        if not reason.strip():
            raise ToolError("Donner la raison de la suppression (reason).")
        with _run() as session:
            return _delete_transactions(session, ids)

    # ---- Sauvegarde nommée : un point de retour choisi avant une action risquée. ----

    @server.tool(
        name="create_backup",
        description=(
            "Crée tout de suite une sauvegarde complète de la base, avec un nom (name, "
            "obligatoire, 60 caractères au plus) qui dit à quoi elle sert, par exemple "
            "\"avant suppression doublons Boursorama\". À appeler avant une action critique "
            "ou une série de modifications (suppressions, corrections de montants, import, "
            "réorganisation des catégories), en plus de la sauvegarde automatique que ces "
            "outils font d'eux-mêmes : une seule sauvegarde nommée avant toute la série "
            "donne un point de retour unique et facile à retrouver. Une sauvegarde nommée "
            "n'est jamais supprimée par le nettoyage des sauvegardes automatiques. Les "
            "caractères refusés dans un nom de fichier (/ \\ : * ? \" < > |) deviennent un "
            "tiret. Seul l'utilisateur peut restaurer une sauvegarde, dans l'application "
            "(Options > Sauvegardes) : dire le nom renvoyé pour qu'il la retrouve. Renvoie "
            "{filename, label, created_at}."
        ),
    )
    def create_backup_tool(name: str) -> dict[str, Any]:
        return _create_named_backup(name)

    # ---- Propositions de catégorie : Claude propose, l'utilisateur valide dans l'app. ----

    @server.tool(
        name="propose_categories",
        description=(
            "Propose une catégorie pour des transactions (suggestions : liste de "
            "{transaction_id, category_id, reason}, 500 lignes maximum par appel ; reason, "
            "facultative, explique le choix). Rien n'est appliqué : la catégorie de la "
            "transaction n'est jamais modifiée tant que l'utilisateur n'a pas validé la "
            "proposition dans l'application (onglet Transactions, vue \"À valider\"). Une seule "
            "proposition en attente par transaction : une nouvelle proposition remplace la "
            "précédente (si une transaction apparaît plusieurs fois dans l'appel, la dernière "
            "ligne l'emporte). Les lignes sont traitées une par une : une transaction ventilée, "
            "un virement (transfert), une catégorie archivée ou un id inconnu est refusé "
            "sans bloquer les autres. Renvoie {accepted: [{transaction_id, suggestion_id}], "
            "refused: [{transaction_id, reason}]}. Pour choisir les ids, utiliser "
            "search_transactions(uncategorized_only=True) pour trouver les transactions à "
            "catégoriser et list_categories pour les catégories possibles."
        ),
    )
    def propose_categories(suggestions: list[CategoryProposal]) -> dict[str, Any]:
        if len(suggestions) > MAX_PROPOSALS:
            raise ToolError(
                f"Trop de propositions en un seul appel ({len(suggestions)}) : "
                f"{MAX_PROPOSALS} au maximum, envoyer par lots."
            )
        if not suggestions:
            return {"accepted": [], "refused": []}
        items = [proposal.model_dump() for proposal in suggestions]
        with _run() as session:
            return suggestions_service.propose(session, items)

    # ---- Import : analyse sans écriture, puis validation explicite de l'utilisateur. ----

    @server.tool(
        name="import_analyze",
        description=(
            "Analyse un fichier de relevé (.qif, .ofx ou .csv, 10 Mo maximum) situé sur ce "
            "PC (file_path : chemin absolu) pour le compte account_id, sans rien importer. "
            "Renvoie {token, filename, format (\"qif\" | \"ofx\" | \"csv\"), summary: {total, new, "
            "duplicates, probable_duplicates, mirrors, uncategorized, transfers}, sample: 20 premières "
            "lignes} et, pour un OFX, ledger_balance et ledger_balance_date (solde annoncé par "
            "la banque). Pour un CSV, csv dit comment les colonnes ont été lues : mapping (numéros de "
            "colonne à partir de 0 : date, label, amount ou debit et credit, direction (colonne D ou C à côté d'un montant sans signe), "
            "balance, memo, account), "
            "columns (noms et exemples), origin (remembered, guessed, chosen ; doubtful = à faire "
            "vérifier ; missing = colonnes introuvables), balance_check (proven : les soldes du "
            "fichier confirment les montants ; gaps : dates où le solde ne suit pas), unread (lignes "
            "non lues, à signaler) et accounts (comptes présents dans le fichier : s'il y en a "
            "plusieurs, demander lequel et le donner dans account_value). Si origin vaut doubtful ou "
            "missing, ou si l'utilisateur corrige, rappeler import_analyze avec csv_mapping ; "
            "invert true inverse les signes (relevé de carte aux achats positifs), date_order (dmy "
            "ou mdy) force l'ordre des dates. sign_notice, s'il n'est pas null, est à rapporter : les achats de la "
            "carte semblent écrits en positif. Un doublon probable (is_probable_duplicate, duplicate_of = opération "
            "déjà présente) a le même montant, une date à 3 jours près et un libellé voisin ou "
            "tronqué : il n'est pas importé sauf demande explicite (voir import_commit). Une "
            "ligne avec mirror_of (opération déjà saisie dans l'appli avec « Créer l'opération en "
            "face », même montant, date à 3 jours près) prend la place de ce miroir au lieu "
            "d'être ajoutée : le virement garde son lien et reçoit la date et le libellé de la "
            "banque. "
            "Obligatoire avant import_commit : montrer ce résumé à l'utilisateur (nombre de "
            "nouvelles lignes, doublons ignorés, compte visé) et obtenir son accord explicite "
            "avant d'appeler import_commit avec le token. Ne jamais enchaîner les deux sans "
            "cette confirmation."
        ),
    )
    def import_analyze(file_path: str, account_id: int, csv_mapping: CsvMapping | None = None) -> dict[str, Any]:
        if server_mode.enabled():
            # The server cannot read files of the user's PC: refuse before any path handling.
            raise ToolError(IMPORT_PATH_SERVER_MESSAGE)
        path = Path(file_path).expanduser()
        if not path.exists():
            raise ToolError(f"Fichier introuvable : {file_path}")
        if not path.is_file():
            raise ToolError(f"Ce chemin n'est pas un fichier (dossier ?) : {file_path}")
        if path.suffix.lower() not in IMPORT_EXTENSIONS:
            raise ToolError(
                f"Format non pris en charge ({path.suffix or 'sans extension'}) : "
                "seuls les fichiers .qif, .ofx et .csv sont acceptés."
            )
        if path.stat().st_size > MAX_IMPORT_BYTES:
            raise ToolError(import_dispatch.TOO_LARGE_MESSAGE)
        with _run() as session:
            if session.get(Account, account_id) is None:
                raise ToolError(f"Compte introuvable (id {account_id}).")
            raw_bytes = path.read_bytes()
            try:
                analysis = import_dispatch.analyze_import(
                    session, account_id, path.name, raw_bytes, csv_mapping
                )
            except (ValueError, UnicodeDecodeError) as exc:
                raise ToolError(f"Fichier illisible : {exc}") from exc
        result = {
            "token": analysis["token"],
            "filename": analysis["filename"],
            "format": "csv" if "csv" in analysis else "ofx" if is_ofx(raw_bytes) else "qif",
            "summary": analysis["summary"],
            "sample": analysis["lines"][:IMPORT_SAMPLE_SIZE],
        }
        # date_notice: how the dates of a QIF file were read (month first, or ambiguous and
        # read day first); Claude must relay it so the user checks the dates before importing.
        for key in ("ledger_balance", "ledger_balance_date", "date_notice", "sign_notice", "csv"):
            if key in analysis:
                result[key] = analysis[key]
        return result

    @server.tool(
        name="import_commit",
        description=(
            "Importe définitivement un fichier analysé par import_analyze (token renvoyé "
            "par l'analyse). À n'appeler qu'après l'accord explicite de l'utilisateur sur le "
            "résumé de l'analyse. Une sauvegarde de la base est créée juste avant l'import ; "
            "les doublons sont ignorés, de même que les doublons probables sauf ceux dont la "
            "position dans les lignes de l'analyse (0 = première) figure dans include_lines, "
            "à ne remplir que si l'utilisateur confirme que ce ne sont pas des doublons ; une "
            "ligne mirror_of dont la position y figure est importée à part et le miroir reste tel "
            "quel. "
            "edits corrige des lignes avant l'écriture (fichiers bancaires seulement) : "
            "[{position, category_id?, transfer_account_id?, memo?}], category_id null = sans "
            "catégorie, transfer_account_id = virement vers ce compte (relié à l'opération d'en "
            "face ou mis en attente, prioritaire sur category_id), une clé absente garde la "
            "valeur de l'analyse ; à ne remplir qu'à la demande de "
            "l'utilisateur. Un token ne sert qu'une fois. Renvoie {import_batch_id, summary: "
            "{total, new, duplicates, probable_duplicates, mirrors, uncategorized}} (mirrors : "
            "miroirs complétés par le relevé)."
        ),
    )
    def import_commit(
        token: str, include_lines: list[int] | None = None, edits: list[ImportLineEdit] | None = None
    ) -> dict[str, Any]:
        """Commit an analyzed file; edits are the per-line category, transfer and memo corrections."""
        # Only the keys Claude sent: a key left out keeps the value of the analysis.
        sent = None if edits is None else [edit.model_dump(exclude_unset=True) for edit in edits]
        with _run() as session:
            try:
                return import_dispatch.commit_import(session, token, include_lines, sent)
            except FileNotFoundError as exc:
                raise ToolError("Jeton d'import inconnu ou déjà utilisé.") from exc

    # ---- Règles de catégorisation : Claude lit, propose, et avec l'accord de l'utilisateur
    # modifie, désactive ou supprime ; activer une règle reste à l'utilisateur, dans l'app. ----

    @server.tool(
        name="list_rules",
        description=(
            "Liste les règles de catégorisation automatique (actives, désactivées ou "
            "proposées) : id, name, conditions_text (conditions en clair, par exemple "
            "\"Libelle contient TESLA et Memo contient ABONNEMENT\"), category_path (chemin de "
            "la catégorie), status (active, disabled ou proposed), source (user ou claude), "
            "match_count (nombre d'opérations existantes que la règle reconnaît, seule), note, "
            "direction, amount_min, amount_max, scope_account_id et priority ; problem, présent "
            "seulement pour une règle jamais appliquée (motif regex trop coûteux). À consulter avant "
            "de proposer une règle pour éviter les doublons."
        ),
    )
    def list_rules() -> list[dict]:
        with _run() as session:
            return rules_service.rules_overview(session)

    @server.tool(
        name="preview_rule",
        description=(
            "Simule une règle sans rien enregistrer. Mêmes paramètres que propose_rule (sans "
            "note) : field (payee = libellé normalisé, memo ou raw_payee = libellé brut), "
            "match_type (contient, exact, commence ou regex) et pattern sont obligatoires, "
            "plus soit category_id (catégorie), soit transfer_account_id (compte de virement "
            "ouvert : la règle ferait de chaque opération reconnue un virement vers ce "
            "compte), jamais les deux ; optionnels : extra_conditions (liste de {field, match_type, "
            "pattern} qui doivent toutes être vraies), direction (any, expense ou income), "
            "amount_min et amount_max (valeurs absolues), scope_account_id, priority, name. "
            "Renvoie {match_count, uncategorized_count, would_change_count, samples} : "
            "nombre d'opérations reconnues, dont non catégorisées et dont la catégorie "
            "changerait, et un échantillon de 20 opérations."
        ),
    )
    def preview_rule(
        field: RuleField,
        match_type: RuleMatchType,
        pattern: str,
        category_id: int | None = None,
        transfer_account_id: int | None = None,
        extra_conditions: list[RuleCondition] | None = None,
        direction: RuleDirection | None = None,
        amount_min: float | None = None,
        amount_max: float | None = None,
        scope_account_id: int | None = None,
        priority: int | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        with _run() as session:
            draft = _rule_draft(
                field=field,
                match_type=match_type,
                pattern=pattern,
                category_id=category_id,
                transfer_account_id=transfer_account_id,
                extra_conditions=extra_conditions,
                direction=direction,
                amount_min=amount_min,
                amount_max=amount_max,
                scope_account_id=scope_account_id,
                priority=priority,
                name=name,
            )
            return rules_service.preview_rule(session, draft)

    @server.tool(
        name="list_unrecognized_payees",
        description=(
            "Liste les libellés (normalisés) des opérations non catégorisées, regroupés : "
            "normalized_payee, count, total, last_date et sample_transaction_id, du plus "
            "fréquent au moins fréquent. limit (50 par défaut) borne le nombre de groupes. "
            "Sert à repérer les règles utiles à proposer avec propose_rule."
        ),
    )
    def list_unrecognized_payees(limit: int = 50) -> list[dict]:
        if limit < 1:
            raise ToolError("limit doit être au moins 1.")
        with _run() as session:
            return rules_service.unrecognized_payees(session, limit)

    @server.tool(
        name="rule_conflicts",
        description=(
            "Liste les opérations reconnues par plusieurs règles actives de catégories "
            "différentes : transaction_id, date, libellé, montant, les règles en conflit "
            "(id et category_path) et winner_rule_id, la règle qui l'emporte. Sert à signaler "
            "des règles contradictoires à l'utilisateur, puis les corriger avec son accord "
            "(update_rule, disable_rule)."
        ),
    )
    def rule_conflicts() -> list[dict]:
        with _run() as session:
            return rules_service.rule_conflicts(session)

    @server.tool(
        name="propose_rule",
        description=(
            "Propose une règle de catégorisation. La règle est enregistrée avec le statut "
            "proposed et reste inactive jusqu'à son activation par l'utilisateur dans l'onglet "
            "Règles de l'application : elle ne catégorise rien d'ici là. Claude ne peut pas "
            "l'activer (update_rule la modifie, delete_rule la supprime, avec l'accord de "
            "l'utilisateur). Appeler preview_rule avant pour "
            "vérifier combien d'opérations elle reconnaît, et list_rules pour éviter les "
            "doublons. Paramètres obligatoires : field (payee = libellé normalisé, memo ou "
            "raw_payee = libellé brut), match_type (contient, exact, commence ou regex), "
            "pattern, note (la raison de la proposition, obligatoire) et soit category_id "
            "(catégorie non archivée), soit transfer_account_id (compte de virement ouvert : "
            "la règle ferait de chaque opération reconnue un virement vers ce compte), jamais "
            "les deux. Optionnels : extra_conditions (liste de {field, "
            "match_type, pattern}, toutes doivent être vraies), direction (any, expense ou "
            "income), amount_min et amount_max (valeurs absolues), scope_account_id, priority, "
            "name. Une règle identique déjà existante (quel que soit son statut) est refusée. "
            "Renvoie la règle créée."
        ),
    )
    def propose_rule(
        field: RuleField,
        match_type: RuleMatchType,
        pattern: str,
        note: str,
        category_id: int | None = None,
        transfer_account_id: int | None = None,
        extra_conditions: list[RuleCondition] | None = None,
        direction: RuleDirection | None = None,
        amount_min: float | None = None,
        amount_max: float | None = None,
        scope_account_id: int | None = None,
        priority: int | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        with _run() as session:
            draft = _rule_draft(
                field=field,
                match_type=match_type,
                pattern=pattern,
                category_id=category_id,
                transfer_account_id=transfer_account_id,
                extra_conditions=extra_conditions,
                direction=direction,
                amount_min=amount_min,
                amount_max=amount_max,
                scope_account_id=scope_account_id,
                priority=priority,
                name=name,
            )
            rule = rules_service.propose_rule(session, draft, note)
            return rules_service.rule_read(rule)

    @server.tool(
        name="update_rule",
        description=(
            "Modifie une règle existante (rule_id), par exemple pour la faire viser une autre "
            "catégorie pendant un rangement des catégories. Seuls les paramètres fournis "
            "changent : field, match_type, pattern, category_id ou transfer_account_id (donner "
            "l'un retire l'autre), extra_conditions (remplace toute la liste), direction, "
            "amount_min, amount_max, scope_account_id, priority, name. clear vide des champs "
            "(amount_min, amount_max, scope_account_id, name, extra_conditions). Le statut ne "
            "change pas : une règle proposée ou désactivée le reste, seul l'utilisateur active "
            "une règle. Les opérations déjà catégorisées ne bougent pas (l'utilisateur peut "
            "appliquer la règle depuis l'onglet Règles). Avant d'appeler cet outil, montrer à "
            "l'utilisateur la règle (list_rules) et le changement, au besoin simulé avec "
            "preview_rule, et obtenir son accord explicite dans la conversation. reason "
            "(obligatoire) dit pourquoi : elle est ajoutée, datée, à la note de la règle. "
            "Renvoie la règle modifiée et before (ses conditions avant)."
        ),
    )
    def update_rule(
        rule_id: int,
        reason: str,
        field: RuleField | None = None,
        match_type: RuleMatchType | None = None,
        pattern: str | None = None,
        category_id: int | None = None,
        transfer_account_id: int | None = None,
        extra_conditions: list[RuleCondition] | None = None,
        direction: RuleDirection | None = None,
        amount_min: float | None = None,
        amount_max: float | None = None,
        scope_account_id: int | None = None,
        priority: int | None = None,
        name: str | None = None,
        clear: list[RuleClearable] | None = None,
    ) -> dict[str, Any]:
        if not reason.strip():
            raise ToolError("Donner la raison de la modification (reason).")
        changes = _given(
            field=field, match_type=match_type, pattern=pattern, category_id=category_id,
            transfer_account_id=transfer_account_id, direction=direction, amount_min=amount_min,
            amount_max=amount_max, scope_account_id=scope_account_id, priority=priority, name=name,
        )
        if extra_conditions is not None:
            changes["extra_conditions"] = [condition.model_dump() for condition in extra_conditions]
        with _run() as session:
            rule, before = rules_service.patch_rule(session, rule_id, changes, list(clear or []), reason)
            return {**rules_service.rule_read(rule), "before": before}

    @server.tool(
        name="disable_rule",
        description=(
            "Désactive une règle (rule_id) : elle ne catégorise plus les imports, et les "
            "opérations qu'elle a déjà catégorisées gardent leur catégorie. reason "
            "(obligatoire) est le commentaire ajouté, daté, à la note de la règle, pour que "
            "l'utilisateur sache plus tard pourquoi. Demander l'accord de l'utilisateur avant. "
            "Seul l'utilisateur la réactive, dans l'onglet Règles. Renvoie la règle."
        ),
    )
    def disable_rule(rule_id: int, reason: str) -> dict[str, Any]:
        if not reason.strip():
            raise ToolError("Donner la raison de la désactivation (reason).")
        with _run() as session:
            return rules_service.rule_read(rules_service.disable_rule_with_note(session, rule_id, reason))

    @server.tool(
        name="delete_rule",
        description=(
            "Supprime définitivement une règle (rule_id). Les opérations qu'elle a "
            "catégorisées gardent leur catégorie. Avant d'appeler cet outil, montrer à "
            "l'utilisateur la règle (nom, conditions, catégorie) et obtenir son accord explicite "
            "dans la conversation ; ne jamais supprimer de sa propre initiative. Préférer "
            "disable_rule quand la règle peut resservir. reason (obligatoire) dit pourquoi. Une "
            "sauvegarde de la base est créée juste avant. Renvoie {deleted, name, "
            "conditions_text, backup}."
        ),
    )
    def delete_rule(rule_id: int, reason: str) -> dict[str, Any]:
        if not reason.strip():
            raise ToolError("Donner la raison de la suppression (reason).")
        with _run() as session:
            return rules_service.delete_rule_with_backup(session, rule_id)

    @server.tool(
        name="search_help",
        description=(
            "Cherche dans la documentation de NovaCompte (démarrage, guide utilisateur, "
            "architecture, documentation développeur). À utiliser pour toute question sur "
            "l'utilisation ou le fonctionnement du logiciel (comment importer, ventiler, "
            "lire un état, activer Claude...). Recherche sans accents ni majuscules, tous "
            "les mots doivent être présents. Renvoie les sections trouvées, meilleures "
            "d'abord : doc_id, doc_title, section, anchor, snippet, score. Lire ensuite la "
            "section avec read_help."
        ),
    )
    def search_help(query: str, limit: int = 10) -> list[dict]:
        with _run():
            return help_docs.search(query, limit)

    @server.tool(
        name="read_help",
        description=(
            "Lit un document de l'aide de NovaCompte en Markdown : doc_id parmi demarrage, "
            "guide-utilisateur, architecture, developpeur. Avec anchor (renvoyé par "
            "search_help), seule cette section est renvoyée, sous-sections comprises ; "
            "sans anchor, le document entier."
        ),
    )
    def read_help(doc_id: str, anchor: str | None = None) -> str:
        with _run():
            if anchor:
                return help_docs.read_section(doc_id, anchor)
            return help_docs.read_doc(doc_id)["content"]

    # ---- Etats du tableau croisé et tableau de bord (onglet Summary). ----

    @server.tool(
        name="list_saved_reports",
        description=(
            "Liste les états sauvegardés (favoris de l'onglet États) : id, name, config "
            "(paramètres du tableau croisé), on_dashboard (true si un bloc du tableau de bord "
            "l'affiche). Un état garde ses paramètres, pas ses chiffres : le lancer avec "
            "run_pivot(saved_report_id)."
        ),
    )
    def list_saved_reports() -> list[dict]:
        with _run() as session:
            return jsonable_encoder(saved_reports_service.list_saved_pivots(session))

    @server.tool(
        name="run_pivot",
        description=(
            "Lance un état du tableau croisé, soit sauvegardé (saved_report_id), soit décrit "
            "par params. " + PIVOT_PARAMS_HELP + " Renvoie {start, end, columns, sections: "
            "[{key (income | expense), label, rows: [{key, label, level, parent_key, values "
            "par colonne, total, count, monthly_average, et compare_total, delta, delta_pct "
            "si comparaison}], total, rows_total, truncated}], column_totals, grand_total "
            "(solde), compare, currency, other_currencies}. Un état porte sur une seule devise "
            "(currency) ; other_currencies nomme celles qui ne sont pas comptées, à signaler : "
            "les lire en ciblant leurs comptes (account_ids). Les montants des sections sont positifs (une dépense de 50 "
            "se lit 50) ; grand_total garde le signe réel. Chaque section est limitée à "
            "max_rows lignes (60 par défaut) : truncated vaut true quand des lignes manquent, "
            "resserrer alors les filtres ou augmenter max_rows."
        ),
    )
    def run_pivot(
        saved_report_id: int | None = None,
        params: PivotParams | None = None,
        max_rows: int = MAX_PIVOT_ROWS,
    ) -> dict[str, Any]:
        if max_rows < 1:
            raise ToolError("max_rows doit valoir au moins 1.")
        with _run() as session:
            result = pivot.run_pivot(session, _report_params(session, saved_report_id, params))
        return _truncate_pivot(result, max_rows)

    @server.tool(
        name="run_sankey",
        description=(
            "Calcule le diagramme de Sankey (flux d'argent) d'un état sauvegardé "
            "(saved_report_id) ou de params (mêmes paramètres que run_pivot ; rows, columns et "
            "compare sont ignorés, les virements sont toujours exclus des catégories). "
            "direction : expense (Dépenses vers catégories vers sous-catégories), income "
            "(sous-catégories vers catégories vers Revenus) ou flow (catégories de revenus "
            "vers Total vers catégories de dépenses, Epargne et reste ; exige direction = "
            "all dans l'état). depth : 1 (catégories) ou 2 (avec sous-catégories). Renvoie "
            "{start, end, nodes: [{key, label, column, total}], links: [{source, target, "
            "value}], omitted: [{label, amount}] (catégories de signe contraire, non "
            "dessinées, à signaler), savings_mode, unspecified_accounts, currency, "
            "other_currencies (comme run_pivot)}. En flow, "
            "savings_mode = transfers : l'épargne est le net des virements vers les comptes "
            "dont la disponibilité est immediate, locked ou invested ; = remainder : aucun "
            "compte d'épargne ou état filtré, seul le solde revenus moins dépenses est "
            "montré. unspecified_accounts liste les comptes ouverts sans disponibilité, à "
            "faire renseigner pour un calcul d'épargne fiable."
        ),
    )
    def run_sankey(
        saved_report_id: int | None = None,
        params: PivotParams | None = None,
        direction: SankeyDirection = "expense",
        depth: Literal[1, 2] = 2,
    ) -> dict[str, Any]:
        with _run() as session:
            return sankey.run_sankey(
                session, _report_params(session, saved_report_id, params), direction, depth
            )

    @server.tool(
        name="get_review",
        description=(
            "Bilan d'une période (vue Bilan de l'onglet États) : à utiliser pour « fais le bilan de mon année » ou "
            "« pourquoi mon patrimoine a-t-il changé ». date_from et date_to : JJ inclus, au format AAAA-MM-JJ (une "
            "fin future est ramenée à aujourd'hui). tracked : without (défaut, le patrimoine de l'utilisateur), with "
            "(avec les comptes suivis à part) ou only ; person_ids : les comptes de ces personnes. Renvoie key "
            "(patrimoine au début et à la fin, income, expense, left = revenus moins dépenses, left_rate en %, "
            "before = même période un an avant), explained (la variation du patrimoine : left, gains = titres, "
            "other = ni revenu ni dépense, par exemple un virement vers un compte non compté), net_worth (accounts et "
            "groups avec start, end, change), cashflow (income et expense par catégorie, months), largest (les 10 "
            "plus grosses dépenses), subscriptions (paiements suivis, coût à l'an), placements et loans. kept : où est "
            "allé l'argent gardé (left), par disponibilité des comptes ; years : les 5 dernières années civiles ; "
            "cushion : mois que couvre l'épargne disponible, charges fixes et sorties par mois. placements.titles : chaque "
            "titre, du meilleur au moins bon, avec gain, income (dividendes), performance en %, reference et gap (écart en points avec "
            "la référence, mesurée sur les jours où le titre était détenu), since (gain depuis l'achat) et stale "
            "(cours trop ancien). reference_id : le titre auquel comparer (placements.references), sinon la moyenne des titres. "
            "Donner des faits, jamais un conseil d'achat ou de vente. compare est null si l'année d'avant n'a pas "
            "d'opération. Montants dans une seule devise (currency)."
        ),
    )
    def get_review(
        date_from: date, date_to: date, tracked: Tracked = "without", person_ids: list[int] | None = None,
        reference_id: int | None = None,
    ) -> dict[str, Any]:
        """The review without its curve, which only serves the drawing."""
        with _run() as session:
            data = build_review(session, date_from, date_to, AccountChoice(person_ids=person_ids, tracked=tracked), reference_id=reference_id)
        del data["net_worth"]["points"]
        return jsonable_encoder(data)

    @server.tool(
        name="save_report",
        description=(
            "Enregistre un état du tableau croisé : le crée (name et params), ou remplace le "
            "nom et les paramètres de l'état saved_report_id s'il est donné. "
            + PIVOT_PARAMS_HELP + " S'applique tout de suite. Modifier un état affiché sur le "
            "tableau de bord (on_dashboard) change aussi ses blocs : prévenir l'utilisateur. "
            "Renvoie l'état enregistré {id, name, config, on_dashboard}."
        ),
    )
    def save_report(
        name: str, params: PivotParams, saved_report_id: int | None = None
    ) -> dict[str, Any]:
        if not name.strip():
            raise ToolError("Le nom de l'état est obligatoire.")
        with _run() as session:
            if saved_report_id is None:
                saved = saved_reports_service.create_saved_pivot(session, name.strip(), params)
            else:
                saved = saved_reports_service.update_saved_pivot(
                    session, saved_report_id, name.strip(), params
                )
            return jsonable_encoder(saved_reports_service.get_saved_pivot(session, saved.id))

    @server.tool(
        name="delete_saved_report",
        description=(
            "Supprime un état sauvegardé. Refusé tant qu'un bloc du tableau de bord "
            "l'affiche : retirer d'abord ces blocs avec remove_dashboard_block. Ne supprimer "
            "qu'à la demande de l'utilisateur."
        ),
    )
    def delete_saved_report(saved_report_id: int) -> dict[str, Any]:
        with _run() as session:
            saved_reports_service.delete_saved_report(session, saved_report_id, force=False)
        return {"deleted": saved_report_id}

    @server.tool(
        name="get_dashboard",
        description=(
            "Lit le tableau de bord (onglet Summary) : ses blocs dans l'ordre de lecture. "
            "Chaque bloc : id, position, width (third, half, full), kind (builtin = bloc "
            "intégré, report = état sauvegardé), builtin_key, saved_report_id, display, "
            "label (titre affiché), options, report {id, name, config}, compatible_displays "
            "(affichages possibles pour cet état) et sankey_directions. Blocs intégrés "
            "possibles : net_worth (patrimoine), alerts (à faire), balance_history (solde "
            "sur 12 mois), top_categories, by_account, by_person. Ne renvoie pas les "
            "chiffres : les obtenir avec run_pivot(saved_report_id)."
        ),
    )
    def get_dashboard() -> list[dict]:
        with _run() as session:
            return jsonable_encoder(dashboard.list_blocks(session))

    @server.tool(
        name="add_dashboard_block",
        description=(
            "Ajoute un bloc au tableau de bord : un état sauvegardé (saved_report_id, à "
            "créer d'abord avec save_report) ou un bloc intégré absent (builtin_key). "
            + BLOCK_HELP + " Sans position, le bloc va à la fin. S'applique tout de suite ; "
            "l'utilisateur le voit en rouvrant l'onglet Summary. Renvoie le bloc créé."
        ),
    )
    def add_dashboard_block(
        saved_report_id: int | None = None,
        builtin_key: BuiltinBlock | None = None,
        display: BlockDisplay = "table",
        width: BlockWidth | None = None,
        title: str | None = None,
        position: int | None = None,
        section: BlockSection | None = None,
        sankey_direction: SankeyDirection | None = None,
        sankey_depth: Literal[1, 2] | None = None,
    ) -> dict[str, Any]:
        payload = DashboardBlockCreate(
            saved_report_id=saved_report_id,
            builtin_key=builtin_key,
            display=None if builtin_key is not None else display,
            width=width,
            title=title,
            position=position,
            options=_block_options(section, sankey_direction, sankey_depth),
        )
        with _run() as session:
            return jsonable_encoder(dashboard.add_block(session, payload))

    @server.tool(
        name="update_dashboard_block",
        description=(
            "Modifie un bloc du tableau de bord (block_id, voir get_dashboard) : seuls les "
            "paramètres donnés changent. " + BLOCK_HELP + " title : titre affiché, une "
            "chaîne vide rend le nom de l'état. Un bloc intégré n'accepte que width, title "
            "et position. Renvoie le bloc modifié."
        ),
    )
    def update_dashboard_block(
        block_id: int,
        display: BlockDisplay | None = None,
        width: BlockWidth | None = None,
        title: str | None = None,
        position: int | None = None,
        section: BlockSection | None = None,
        sankey_direction: SankeyDirection | None = None,
        sankey_depth: Literal[1, 2] | None = None,
    ) -> dict[str, Any]:
        options = _block_options(section, sankey_direction, sankey_depth)
        payload = DashboardBlockUpdate(
            display=display, width=width, title=title, position=position, options=options or None
        )
        with _run() as session:
            return jsonable_encoder(dashboard.update_block(session, block_id, payload))

    @server.tool(
        name="remove_dashboard_block",
        description=(
            "Retire un bloc du tableau de bord (block_id). L'état sauvegardé qu'il affichait "
            "est conservé ; un bloc intégré retiré peut être remis avec add_dashboard_block."
        ),
    )
    def remove_dashboard_block(block_id: int) -> dict[str, Any]:
        with _run() as session:
            dashboard.remove_block(session, block_id)
        return {"removed": block_id}

    @server.tool(
        name="list_watchlist",
        description=(
            "Liste de surveillance de l'onglet Bourse (lecture seule) : les valeurs suivies "
            "dans l'ordre de l'utilisateur, chacune avec symbol, name, exchange, currency et "
            "son cours du jour lu sur Yahoo (quote : price, change_pct en %, fetched_at en "
            "secondes epoch), ou error et error_kind (unknown = symbole inconnu ou radié, "
            "unavailable = pas de connexion). Cours différés, sans lien avec les comptes ni "
            "les titres détenus."
        ),
    )
    def list_watchlist() -> list[dict]:
        with _run() as session:
            rows = watchlist_service.watchlist_with_quotes(session)
        # The sparkline is for the screen only: dozens of numbers Claude does not need.
        for row in rows:
            if row.get("quote"):
                row["quote"].pop("spark", None)
        return rows

    # ---- Titres (onglet Placements) et saisie d'une opération : module à part. ----
    register_portfolio_tools(server, _run)

    # ---- Crédits (onglet Crédits) : module à part. ----
    register_loan_tools(server, _run)

    # ---- Paiements réguliers (onglet Abonnements) : module à part. ----
    register_subscription_tools(server, _run)
