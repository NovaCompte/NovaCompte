"""MCP tools of the Abonnements tab: read the regular payments, follow or dismiss them, update them.

Registered by tools.register_tools. Claude reads and proposes; it follows, dismisses or marks as cancelled
only at the user's request, and never touches an operation.
"""

from datetime import date
from typing import Any, Callable, ContextManager, Literal

from mcp.server import MCPServer
from sqlmodel import Session

from backend.services import subscriptions_service
from backend.services.net_worth import AccountChoice, Tracked

Rhythm = Literal["weekly", "monthly", "bimonthly", "quarterly", "semiannual", "yearly"]
PAYMENTS_SHOWN = 6


def _short(item: dict) -> dict:
    """A line for Claude: the last payments are enough, search_transactions gives the others."""
    return {**item, "payments": item["payments"][:PAYMENTS_SHOWN]}


def register_subscription_tools(server: MCPServer, run: Callable[[], ContextManager[Session]]) -> None:
    """Register the subscription tools on the MCP server; run is backend.mcp.tools._run."""

    @server.tool(
        name="list_subscriptions",
        description=(
            "Paiements réguliers de l'onglet Abonnements (abonnements, factures, assurances), calculés depuis les "
            "opérations. items : ceux que l'utilisateur suit ; proposals : ceux que NovaCompte a trouvés et qui "
            "attendent son choix (id null) ; ended : résiliés ; dismissed : écartés. Chaque ligne : name, renamed "
            "(vrai : nom donné par l'utilisateur, le libellé de la banque est dans payments), note, kind "
            "(subscription, bill, insurance, loan, other, ou un type ajouté par l'utilisateur), rhythm (weekly, monthly, bimonthly, quarterly, semiannual, "
            "yearly), amount (prix actuel, ou moyenne si steady est faux), yearly et monthly (coût ramené à l'an et "
            "au mois), last_date, next_date, state (ok, late = attendu et pas venu, stopped = plus de paiement, "
            "ended), changes (changements de prix : date, before, after), evolution (variation en % d'une facture "
            "sur un an), accounts, category, names (autres noms retenus), near (opérations proches quand un paiement manque), payments (les 6 derniers). kinds : tous les types. totals : coût des paiements suivis, par "
            "devise et par type. alerts : hausse (increase), paiement manquant (missing), paiement après "
            "résiliation (after_end). tracked : comptes suivis à part laissés de côté (without, par défaut), ajoutés (with) ou "
            "seuls (only) ; account_ids et person_ids : seulement ces comptes ou ces personnes. hidden : paiements suivis sur les autres "
            "comptes. À utiliser pour « combien "
            "me coûtent mes abonnements », « qu'est-ce qui a augmenté » ou « que puis-je résilier »."
        ),
    )
    def list_subscriptions(
        tracked: Tracked = "without", account_ids: list[int] | None = None, person_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """The overview of the tab, with the last payments only."""
        with run() as session:
            data = subscriptions_service.overview(session, AccountChoice(account_ids, person_ids, tracked=tracked))
        return {
            key: [_short(item) for item in value] if key in ("items", "proposals", "ended", "dismissed") else value
            for key, value in data.items()
        }

    @server.tool(
        name="track_subscription",
        description=(
            "Suit (status active) ou écarte (status dismissed) un paiement régulier, à la demande de l'utilisateur. "
            "Pour une proposition de list_subscriptions : donner sa key, son amount et son rhythm tels quels, et en transaction_id "
            "une opération de ses payments (deux comptes peuvent payer le même montant au même nom). Pour "
            "un paiement que NovaCompte n'a pas trouvé seul : donner transaction_id (une dépense, voir "
            "search_transactions) et rhythm. Facultatifs : name (nom affiché), kind (un de kinds, ou un nouveau nom de type) et note. Ne modifie aucune "
            "opération. Renvoie {id}."
        ),
    )
    def track_subscription(
        rhythm: Rhythm, status: Literal["active", "dismissed"] = "active", key: str | None = None, amount: float | None = None,
        transaction_id: int | None = None, name: str | None = None, kind: str | None = None, note: str | None = None,
    ) -> dict[str, Any]:
        """Record one decision."""
        with run() as session:
            ids = subscriptions_service.decide(session, [{
                "rhythm": rhythm, "status": status, "key": key, "amount": amount, "transaction_id": transaction_id,
                "name": name, "kind": kind, "note": note,
            }])
            return {"id": ids[0]}

    @server.tool(
        name="link_subscription_transactions",
        description=(
            "Rattache des opérations à un paiement suivi, ou les en détache (attached false), à la demande de l'utilisateur. "
            "Utile quand la banque a changé le libellé et que le paiement paraît en retard : near de list_subscriptions "
            "compte les opérations qui y ressemblent, search_transactions les trouve. Le nom d'une opération rattachée est "
            "retenu (names) : les paiements suivants sous ce nom sont reconnus seuls. Une opération détachée n'y revient "
            "plus. Aucune opération n'est modifiée. Renvoie {id}."
        ),
    )
    def link_subscription_transactions(subscription_id: int, transaction_ids: list[int], attached: bool = True) -> dict[str, Any]:
        """Attach or take out operations."""
        with run() as session:
            change = subscriptions_service.attach if attached else subscriptions_service.detach
            change(session, subscription_id, transaction_ids)
            return {"id": subscription_id}

    @server.tool(
        name="update_subscription",
        description=(
            "Modifie un paiement suivi (subscription_id, voir list_subscriptions), à la demande de l'utilisateur ; un "
            "paramètre omis ne change pas : name, kind (un de kinds, ou un nouveau nom de type), rhythm, note (texte vide = effacer), status (active, ended = "
            "résilié, dismissed = écarté), ended_on (date de résiliation, AAAA-MM-JJ, aujourd'hui par défaut ; un paiement "
            "pris après cette date donne une alerte), seen (true = alertes vues, elles disparaissent). Marquer un "
            "abonnement résilié ne le résilie pas auprès du fournisseur : le rappeler à l'utilisateur. Renvoie {id}."
        ),
    )
    def update_subscription(
        subscription_id: int, name: str | None = None, kind: str | None = None, rhythm: Rhythm | None = None,
        note: str | None = None, status: Literal["active", "ended", "dismissed"] | None = None,
        ended_on: date | None = None, seen: bool = False,
    ) -> dict[str, Any]:
        """Change a decision; only what was sent."""
        sent = {"name": name, "kind": kind, "rhythm": rhythm, "note": note, "status": status, "ended_on": ended_on}
        changes = {field: value for field, value in sent.items() if value is not None}
        with run() as session:
            subscriptions_service.update(session, subscription_id, {**changes, "seen": seen})
            return {"id": subscription_id}
