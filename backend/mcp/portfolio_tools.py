"""MCP tools of the securities portfolio (Placements tab), and create_transaction.

Kept apart from backend.mcp.tools, which was already long. Each tool is a thin wrapper over
portfolio_service or transactions_service: the same checks as the screen apply (the whole
journal of the account is replayed before any write, all or nothing).

Units, prices and amounts are Decimal in the database. They are returned as JSON numbers,
which is enough to read them; on the way in, the tool parameters accept a number or a text
("33.7725") and are turned into Decimal through their text, so 27.82 stays 27.82.
"""

from datetime import date
from decimal import Decimal
from typing import Any, Callable, ContextManager, Literal

from fastapi.encoders import jsonable_encoder
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel
from sqlmodel import Session, select

from backend.mcp.loan_tools import _decimal
from backend.models import Category, Instrument
from backend.schemas import (
    DatedPrice,
    InstrumentWrite,
    PortfolioOperationWrite,
    StatementLine,
    TransactionCreate,
)
from backend.services import portfolio_gains, portfolio_service, transactions_service
from backend.services.suggestions_service import category_path

MAX_OPERATION_DELETIONS = 100

SecurityKind = Literal["action", "etf", "fonds", "obligation", "fonds_euros", "autre"]
OperationKind = Literal["buy", "sell", "statement"]
Number = float | str
"""A unit count, price or amount given by Claude: a JSON number or its text."""

OPERATION_FIELDS_HELP = (
    "kind : buy (achat : le nombre de parts augmente, les espèces du compte baissent de "
    "quantity x unit_price + fees), sell (vente : les parts baissent, les espèces montent de "
    "quantity x unit_price - fees) ou statement (relevé : fixe le nombre de parts détenu à "
    "cette date sans toucher aux espèces, avec cost = coût total facultatif, pour des frais "
    "pris en parts, des parts gratuites, un abondement ou une position de départ). Un achat ou "
    "une vente demande quantity et unit_price, sans cost ; un relevé demande quantity, sans "
    "unit_price ni fees. Un achat ou une vente n'est ni une dépense ni un revenu dans les états. "
    "Pour un titre coté en % du nominal (quoted_in_percent), un unit_price de 10 ou plus est "
    "un pourcentage : il est enregistré divisé par 100."
)


class PriceInput(BaseModel):
    """One price to record: a security and its price on the tool's date."""

    instrument_id: int
    price: Number


class StatementInput(BaseModel):
    """One line of a statement; a field left out is not changed (units, price or cost)."""

    instrument_id: int
    quantity: Number | None = None
    price: Number | None = None
    cost: Number | None = None


def _plain(value: Any) -> Any:
    """JSON-ready copy of a service result: dates as text, Decimals as numbers."""
    return jsonable_encoder(value, custom_encoder={Decimal: float})


def _opening_warning(name: str) -> str:
    """What Claude must tell the user when a statement brings in a security not held before."""
    return (
        f"{name} : position de départ. Sa valeur s'ajoute au patrimoine, mais n'apparaît ni dans "
        "list_portfolio_gains, ni dans les plus-values des états, et les espèces ne bougent pas. "
        "Si ce titre a été payé avec les espèces du compte, remplacer ce relevé par un achat "
        "(update_portfolio_operation, kind buy). Le dire à l'utilisateur."
    )


def _written_operation(session: Session, operation) -> dict[str, Any]:
    """A journal line just written, with a warning when it is a starting position."""
    result = _operation_dict(session, operation)
    if portfolio_service.opens_position(session, operation):
        result["warning"] = _opening_warning(result["instrument_name"])
    return result


def _operation_dict(session: Session, operation) -> dict[str, Any]:
    """A journal line for Claude, with the name of its security."""
    instrument = session.get(Instrument, operation.instrument_id)
    return _plain({
        "id": operation.id,
        "account_id": operation.account_id,
        "instrument_id": operation.instrument_id,
        "instrument_name": instrument.name if instrument else None,
        "date": operation.date,
        "kind": operation.kind,
        "quantity": operation.quantity,
        "unit_price": operation.unit_price,
        "fees": operation.fees,
        "cost": operation.cost,
        "note": operation.note,
    })


def _gains_result(journal: list[dict], limit: int) -> dict[str, Any]:
    """Shape the Variations journal for Claude: flat lines (first limit), count and totals.

    The totals cover the whole journal, not only the lines returned, so a month can be checked
    even when it has more lines than limit. A line's security is flattened to its id and name:
    the full security record is already in list_securities.
    """
    effects = [Decimal(event["effect"]) for event in journal]
    gains = sum((effect for effect in effects if effect > 0), Decimal(0))
    losses = sum((effect for effect in effects if effect < 0), Decimal(0))
    events = []
    for event in journal[:max(limit, 0)]:
        line = {key: value for key, value in event.items() if key != "instrument"}
        line["instrument_id"] = event["instrument"].id
        line["instrument_name"] = event["instrument"].name
        events.append(line)
    return _plain({
        "events": events,
        "count": len(journal),
        "truncated": len(journal) > len(events),
        "totals": {"gains": gains, "losses": losses, "net": gains + losses},
    })


def _operation_write(
    instrument_id: int,
    date_: date,
    kind: str,
    quantity: Number,
    unit_price: Number | None,
    fees: Number,
    cost: Number | None,
    note: str | None,
) -> PortfolioOperationWrite:
    """Validated journal line from the tool parameters (same rules as the screen)."""
    return PortfolioOperationWrite(
        instrument_id=instrument_id,
        date=date_,
        kind=kind,
        quantity=_decimal(quantity),
        unit_price=_decimal(unit_price),
        fees=_decimal(fees),
        cost=_decimal(cost),
        note=note,
    )


def register_portfolio_tools(server: MCPServer, run: Callable[[], ContextManager[Session]]) -> None:
    """Register the portfolio tools and create_transaction on the MCP server.

    run is backend.mcp.tools._run, passed in because tools.py imports this module:
    it opens the session and turns business errors into readable ToolErrors.
    """

    @server.tool(
        name="list_portfolio_accounts",
        description=(
            "Liste les comptes dont les titres sont suivis dans l'onglet Placements : account_id, "
            "account_name, is_closed, cash (espèces), total (espèces + valeur des titres), "
            "instrument_count, plus_value, rt_total et rt_annual (fractions, 0,15 = 15 %) et "
            "last_date (dernier relevé ou cours). Point d'entrée avant get_portfolio."
        ),
    )
    def list_portfolio_accounts() -> list[dict]:
        with run() as session:
            return _plain(portfolio_service.list_portfolio_accounts(session))

    @server.tool(
        name="get_portfolio",
        description=(
            "Titres détenus dans un compte (account_id), aujourd'hui ou à une date passée (as_of, "
            "AAAA-MM-JJ) : pour chaque ligne le titre (id, nom, ISIN, nature, symbole), quantity, "
            "price et price_date (dernier cours connu), value, cost (montant investi, null si "
            "inconnu), gain, income (dividendes), plus_value, rt_total, rt_annual ; puis cash "
            "(espèces du compte), total, les totaux et groups (sous-totaux par nature de titre, "
            "titres vendus exclus). C'est la vue Évaluation de l'application."
        ),
    )
    def get_portfolio(account_id: int, as_of: date | None = None) -> dict[str, Any]:
        with run() as session:
            result = portfolio_service.account_portfolio(session, account_id, as_of)
        for line in result["lines"]:
            line.pop("periods", None)
        return _plain(result)

    @server.tool(
        name="list_securities",
        description=(
            "Liste tous les titres enregistrés : id, name, isin, kind (action, etf, fonds, "
            "obligation, fonds_euros, autre), symbol (place de cotation Yahoo), "
            "quoted_in_percent, accounts (comptes qui l'utilisent), operation_count, "
            "income_count, price_count et deletable. Les ids servent aux outils d'achat, de "
            "vente, de relevé et de cours."
        ),
    )
    def list_securities() -> list[dict]:
        with run() as session:
            rows = portfolio_service.instruments_overview(session)
        return [
            _plain({**row["instrument"].model_dump(), **{key: value for key, value in row.items() if key != "instrument"}})
            for row in rows
        ]

    @server.tool(
        name="list_portfolio_operations",
        description=(
            "Journal des titres d'un compte (account_id), du plus récent au plus ancien : id, "
            "date, kind (buy, sell, statement), instrument_id et instrument_name, quantity, "
            "unit_price, fees, cost, note. Les ids servent à corriger ou supprimer un mouvement."
        ),
    )
    def list_portfolio_operations(account_id: int) -> list[dict]:
        with run() as session:
            return [_operation_dict(session, row) for row in portfolio_service.list_operations(session, account_id)]

    @server.tool(
        name="list_portfolio_gains",
        description=(
            "Ce qui a fait monter ou baisser la valeur des titres, du plus récent au plus ancien : "
            "c'est la vue Variations de l'onglet Placements, et le détail des lignes « Plus-values "
            "des titres » et « Moins-values des titres » des états. Filtres : account_ids (liste, "
            "par défaut tous les comptes à titres), date_from et date_to (AAAA-MM-JJ, par défaut "
            "depuis le début et jusqu'à aujourd'hui), limit (500 lignes par défaut). Chaque ligne : "
            "date, account_id, account_name, instrument_id, instrument_name, cause (price = "
            "nouveau cours, buy, sell, statement), entered_price (vrai : un cours saisi ou lu en "
            "ligne le jour d'un achat ou d'une vente, c'est lui qui valorise la ligne), "
            "previous_price, price, quantity, effect (gain positif ou perte en euros) et ses trois "
            "parts qui s'additionnent : held_effect (parts déjà détenues, de l'ancien au nouveau "
            "cours), trade_effect (écart entre le cours du jour et le prix des parts achetées ou "
            "vendues, ou parts ajoutées ou retirées par un relevé) et fees_effect (frais, "
            "négatif) ; change_pct (fraction), unusual (variation de plus de 20 %). totals (gains, losses, net) porte sur toute la période, même quand truncated "
            "est vrai. Pour vérifier un mois : date_from et date_to sur ce mois, puis totals.net."
        ),
    )
    def list_portfolio_gains(
        account_ids: list[int] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 500,
    ) -> dict[str, Any]:
        with run() as session:
            journal = portfolio_gains.gains_journal(session, account_ids, date_from, date_to)
        return _gains_result(journal, limit)

    @server.tool(
        name="list_security_prices",
        description=(
            "Cours enregistrés d'un titre (instrument_id), du plus récent au plus ancien : date, "
            "price, source (manual = saisi, yahoo = lu en ligne, money = repris de Money). Le "
            "cours d'un achat ou d'une vente n'y figure pas : il est dans le journal."
        ),
    )
    def list_security_prices(instrument_id: int) -> list[dict]:
        with run() as session:
            return [
                _plain({"date": row.date, "price": row.price, "source": row.source})
                for row in portfolio_service.list_prices(session, instrument_id)
            ]

    @server.tool(
        name="create_security",
        description=(
            "Ajoute un titre à la liste des titres (avant un premier achat) : name, kind "
            "(action, etf, fonds, obligation, fonds_euros, autre ; autre par défaut), isin "
            "facultatif (refusé s'il est déjà celui d'un autre titre), symbol facultatif "
            "(symbole Yahoo de la place de cotation, par exemple CW8.PA), quoted_in_percent "
            "pour une obligation cotée en % du nominal. Vérifier d'abord avec list_securities "
            "qu'il n'existe pas déjà. Renvoie le titre créé."
        ),
    )
    def create_security(
        name: str,
        kind: SecurityKind | None = None,
        isin: str | None = None,
        symbol: str | None = None,
        quoted_in_percent: bool | None = None,
    ) -> dict[str, Any]:
        with run() as session:
            instrument = portfolio_service.create_instrument(
                session,
                InstrumentWrite(name=name, kind=kind, isin=isin, symbol=symbol, quoted_in_percent=quoted_in_percent),
            )
            return _plain(instrument.model_dump())

    @server.tool(
        name="update_security",
        description=(
            "Modifie un titre existant (instrument_id, voir list_securities) : seuls les champs "
            "donnés changent (name, kind, isin, symbol, quoted_in_percent). Une chaîne vide "
            "efface isin ou symbol. L'ISIN est refusé s'il est mal formé ou déjà celui d'un "
            "autre titre ; un titre qui a des mouvements ne peut ni devenir ni cesser d'être un "
            "fonds_euros. Renvoie le titre modifié."
        ),
    )
    def update_security(
        instrument_id: int,
        name: str | None = None,
        kind: SecurityKind | None = None,
        isin: str | None = None,
        symbol: str | None = None,
        quoted_in_percent: bool | None = None,
    ) -> dict[str, Any]:
        # The service replaces name, isin and symbol together (it serves the screen's PUT):
        # the fields Claude leaves out are filled from the current record, so giving only an
        # ISIN does not erase the symbol.
        with run() as session:
            current = session.get(Instrument, instrument_id)
            if current is None:
                raise ToolError(f"Titre {instrument_id} introuvable.")
            instrument = portfolio_service.update_instrument(
                session,
                instrument_id,
                InstrumentWrite(
                    name=current.name if name is None else name,
                    kind=kind,
                    isin=current.isin if isin is None else isin,
                    symbol=current.symbol if symbol is None else symbol,
                    quoted_in_percent=quoted_in_percent,
                ),
            )
            return _plain(instrument.model_dump())

    @server.tool(
        name="add_portfolio_operation",
        description=(
            "Ajoute un mouvement au journal des titres d'un compte suivi dans Placements "
            "(account_id, instrument_id, date AAAA-MM-JJ). " + OPERATION_FIELDS_HELP + " "
            "quantity, unit_price, fees et cost s'écrivent en nombre ou en texte (\"33.7725\"). "
            "Refusé si une vente dépasse les parts détenues à une date quelconque, ou sur un "
            "compte clos : rien n'est alors enregistré. À faire sur demande de l'utilisateur. "
            "Renvoie le mouvement créé, avec warning pour un relevé qui fait entrer un titre pas "
            "encore détenu : à dire à l'utilisateur."
        ),
    )
    def add_portfolio_operation(
        account_id: int,
        instrument_id: int,
        date: date,
        kind: OperationKind,
        quantity: Number,
        unit_price: Number | None = None,
        fees: Number = 0,
        cost: Number | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        with run() as session:
            payload = _operation_write(instrument_id, date, kind, quantity, unit_price, fees, cost, note)
            return _written_operation(session, portfolio_service.add_operation(session, account_id, payload))

    @server.tool(
        name="update_portfolio_operation",
        description=(
            "Remplace un mouvement du journal des titres (operation_id, voir "
            "list_portfolio_operations) : tous ses champs sont réécrits, le mouvement reste "
            "dans son compte. " + OPERATION_FIELDS_HELP + " Refusé si le journal devient "
            "impossible (vente sans parts) : rien n'est alors modifié. Renvoie le mouvement (et "
            "warning, comme add_portfolio_operation)."
        ),
    )
    def update_portfolio_operation(
        operation_id: int,
        instrument_id: int,
        date: date,
        kind: OperationKind,
        quantity: Number,
        unit_price: Number | None = None,
        fees: Number = 0,
        cost: Number | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        with run() as session:
            payload = _operation_write(instrument_id, date, kind, quantity, unit_price, fees, cost, note)
            return _written_operation(session, portfolio_service.update_operation(session, operation_id, payload))

    @server.tool(
        name="delete_portfolio_operations",
        description=(
            "Supprime définitivement des mouvements du journal des titres (operation_ids, 100 "
            "au plus). Avant d'appeler cet outil, montrer à l'utilisateur la liste exacte (id, "
            "date, titre, nature, nombre) et obtenir son accord explicite. reason "
            "(obligatoire) dit pourquoi. Une sauvegarde de la base est créée juste avant. Tout "
            "est refusé si un id est inconnu ou si une vente ultérieure perdrait ses parts. Les "
            "cours enregistrés du titre restent. Renvoie {deleted, deleted_ids, backup}."
        ),
    )
    def delete_portfolio_operations(operation_ids: list[int], reason: str) -> dict[str, Any]:
        ids = list(dict.fromkeys(operation_ids))
        if not reason.strip():
            raise ToolError("Donner la raison de la suppression (reason).")
        if not ids:
            raise ToolError("Aucun mouvement à supprimer.")
        if len(ids) > MAX_OPERATION_DELETIONS:
            raise ToolError(f"Trop de mouvements en un seul appel ({len(ids)}) : {MAX_OPERATION_DELETIONS} au maximum.")
        with run() as session:
            return portfolio_service.delete_operations(session, ids)

    @server.tool(
        name="set_security_prices",
        description=(
            "Enregistre le cours de plusieurs titres à une date (date AAAA-MM-JJ, jamais dans "
            "le futur ; prices = liste de {instrument_id, price}), comme \"Actualiser tous les "
            "cours\". Un cours déjà noté ce jour-là est remplacé. Un cours vaut pour tous les "
            "comptes qui ont le titre ; celui d'une obligation cotée en % est divisé par 100 "
            "s'il vaut 10 ou plus. Tout ou rien."
        ),
    )
    def set_security_prices(date: date, prices: list[PriceInput]) -> dict[str, Any]:
        if not prices:
            raise ToolError("Aucun cours à enregistrer.")
        with run() as session:
            portfolio_service.set_dated_prices(
                session,
                [DatedPrice(instrument_id=row.instrument_id, date=date, price=_decimal(row.price)) for row in prices],
                "manual",
            )
        return {"saved": len(prices), "date": date.isoformat()}

    @server.tool(
        name="save_portfolio_statement",
        description=(
            "Enregistre un relevé de compte en une fois (account_id, date AAAA-MM-JJ, lines = "
            "liste de {instrument_id, quantity, price, cost}) : pour chaque titre, le nombre de "
            "parts détenu ce jour-là, son cours et le coût total, chacun facultatif (absent = "
            "inchangé). Seul ce qui diffère est écrit ; un relevé du même jour est corrigé, pas "
            "doublé. Un relevé ne touche pas aux espèces : pour un titre réellement acheté avec "
            "les espèces du compte, utiliser add_portfolio_operation (buy). Un titre pas encore "
            "détenu entre comme position de départ : sa valeur s'ajoute au patrimoine sans être "
            "une plus-value ; demander d'abord à l'utilisateur si c'est un achat. Renvoie le "
            "portefeuille du compte à cette date, et warnings (à dire à l'utilisateur) pour ces "
            "titres."
        ),
    )
    def save_portfolio_statement(account_id: int, date: date, lines: list[StatementInput]) -> dict[str, Any]:
        if not lines:
            raise ToolError("Le relevé n'a aucune ligne.")
        with run() as session:
            statement = [
                StatementLine(
                    instrument_id=line.instrument_id,
                    quantity=_decimal(line.quantity),
                    price=_decimal(line.price),
                    cost=_decimal(line.cost),
                )
                for line in lines
            ]
            opened = portfolio_service.save_statement(session, account_id, date, statement)
            result = portfolio_service.account_portfolio(session, account_id, date)
        for line in result["lines"]:
            line.pop("periods", None)
        if opened:
            result["warnings"] = [_opening_warning(name) for name in opened]
        return _plain(result)

    @server.tool(
        name="create_transaction",
        description=(
            "Crée une opération saisie à la main sur un compte ouvert (account_id, date "
            "AAAA-MM-JJ, amount signé : négatif pour une dépense, payee = libellé), avec "
            "category_id et memo facultatifs, et instrument_id pour rattacher un dividende ou "
            "des frais à un titre. Ce n'est jamais un virement entre deux comptes. À faire "
            "uniquement sur demande de l'utilisateur, après lui avoir montré l'opération. "
            "Renvoie l'opération créée (id, date, amount, payee, memo, category_path)."
        ),
    )
    def create_transaction(
        account_id: int,
        date: date,
        amount: float,
        payee: str,
        category_id: int | None = None,
        memo: str | None = None,
        instrument_id: int | None = None,
    ) -> dict[str, Any]:
        if not payee.strip():
            raise ToolError("Donner un libellé (payee).")
        with run() as session:
            # Stricter than the REST route: Claude sees no select list hiding archived categories.
            category = None if category_id is None else session.get(Category, category_id)
            if category is not None and category.is_archived:
                raise ToolError(f"La catégorie {category.name} est archivée.")
            transaction = transactions_service.create_transaction(
                session,
                TransactionCreate(
                    account_id=account_id, date=date, amount=amount, payee=payee.strip(),
                    category_id=category_id, memo=memo, instrument_id=instrument_id,
                ),
            )
            categories = {row.id: row for row in session.exec(select(Category)).all()}
            category = categories.get(transaction.category_id) if transaction.category_id else None
            return {
                "id": transaction.id,
                "account_id": transaction.account_id,
                "date": transaction.date.isoformat(),
                "amount": transaction.amount,
                "payee": transaction.payee,
                "memo": transaction.memo,
                "category_id": transaction.category_id,
                "category_path": category_path(category, categories) if category else None,
                "instrument_id": transaction.instrument_id,
            }
