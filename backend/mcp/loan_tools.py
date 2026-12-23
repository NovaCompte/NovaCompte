"""MCP tools of the loans (Credits tab): Claude reads a contract or a bank table and does the rest.

Kept apart from backend.mcp.tools. Each tool is a thin wrapper over backend.services.loans_service,
so the same checks as the screen apply and a refusal comes back as a readable French message.

Amounts and rates are Decimal in the database. They are returned as JSON numbers; on the way in,
the parameters accept a number or a text ("4.6") and are turned into Decimal through their text,
so 4.6 stays 4.6. A loan is never deleted from here: that is done in the Credits tab.
"""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, ContextManager, Literal

from fastapi.encoders import jsonable_encoder
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel
from sqlmodel import Session

from backend.schemas import InstallmentInput, LoanCreate, LoanPaymentLink, LoanUpdate
from backend.services import loan_payments, loans_service

LoanKindName = Literal["immobilier", "consommation", "vehicule", "autre"]
LoanClearable = Literal["institution", "person_id", "paying_account_id", "apr", "notes"]
"""The optional fields of a loan update_loan may empty."""
Number = float | str
"""An amount or a rate given by Claude: a JSON number or its text."""

# Past and coming installments shown by get_loan when the whole schedule is not asked for.
NEIGHBOUR_INSTALLMENTS = 3

TERMS_HELP = (
    "nominal_rate est le taux nominal annuel du contrat en % (4,6 pour 4,6 %), pas le TAEG "
    "(apr, facultatif, est le TAEG à titre d'information). installment est la mensualité hors "
    "assurance ; absente, elle est calculée avec le capital, le taux et la durée. "
    "insurance_monthly est l'assurance mensuelle, en plus de la mensualité. share est la "
    "quotité (1 = tout le crédit est à l'utilisateur, 0,5 = la moitié). first_due_date est la "
    "date de la première échéance. Pour un crédit déjà entamé, donner start_date et "
    "start_balance (capital restant dû à cette date) ensemble."
)

SCHEDULE_HELP = (
    "Une ligne du tableau d'amortissement de la banque = due_date (AAAA-MM-JJ), payment "
    "(mensualité hors assurance), principal (capital remboursé), interest (intérêts), insurance "
    "(assurance, 0 si absente) et remaining (capital restant dû après l'échéance)."
)


class ScheduleRow(BaseModel):
    """One line of a bank amortization table: date, payment, capital, interest, insurance, remaining."""

    due_date: date
    payment: Number
    principal: Number
    interest: Number
    insurance: Number = 0
    remaining: Number


def _decimal(value: Number | None) -> Decimal | None:
    """Exact Decimal of a number given by Claude, through its text; a refusal in French when unreadable."""
    if value is None:
        return None
    try:
        result = Decimal(str(value).replace(",", "."))
    except InvalidOperation:
        result = None
    if result is None or not result.is_finite():
        raise ToolError(f"Nombre illisible : « {value} ».")
    return result


def _plain(value: Any) -> Any:
    """JSON-ready copy of a service result: dates as text, Decimals as numbers."""
    return jsonable_encoder(value, custom_encoder={Decimal: float})


def _detail(result: dict, installments: list | None = None) -> dict[str, Any]:
    """A loan_detail result for Claude: the loan, its status and the given (or all) installments."""
    rows = result["installments"] if installments is None else installments
    return _plain({
        "loan": result["loan"].model_dump(),
        "status": result["status"],
        "installments": [row.model_dump() for row in rows],
    })


def _neighbours(rows: list, today: date) -> list:
    """The last installments due by today and the next ones, in order."""
    past = [row for row in rows if row.due_date <= today]
    coming = [row for row in rows if row.due_date > today]
    return past[-NEIGHBOUR_INSTALLMENTS:] + coming[:NEIGHBOUR_INSTALLMENTS]


def register_loan_tools(server: MCPServer, run: Callable[[], ContextManager[Session]]) -> None:
    """Register the loan tools on the MCP server.

    run is backend.mcp.tools._run, passed in because tools.py imports this module: it opens
    the session and turns business errors into readable ToolErrors.
    """

    @server.tool(
        name="list_loans",
        description=(
            "Liste les crédits suivis dans l'onglet Crédits avec leur état : loan_id, account_id "
            "(le compte Crédit), name, kind, remaining (capital restant dû), remaining_share "
            "(part de l'utilisateur), principal, paid_ratio, interest_paid, interest_remaining, "
            "insurance_paid, total_cost, end_date, next_installment (number, due_date, amount "
            "mensualité + assurance), installment_gap et checks (écarts entre le tableau et les "
            "prélèvements rattachés : missing, amount, date). Point d'entrée avant get_loan."
        ),
    )
    def list_loans() -> list[dict]:
        with run() as session:
            return _plain(loans_service.list_loans_status(session))

    @server.tool(
        name="get_loan",
        description=(
            "Un crédit (loan_id, voir list_loans) : ses conditions (loan), son état (status, comme "
            "list_loans) et son tableau d'amortissement (installments : number, due_date, payment "
            "hors assurance, principal, interest, insurance, remaining). Par défaut seules les 3 "
            "dernières échéances passées et les 3 prochaines sont données ; include_installments "
            "vrai donne tout le tableau."
        ),
    )
    def get_loan(loan_id: int, include_installments: bool = False) -> dict[str, Any]:
        with run() as session:
            result = loans_service.loan_detail(session, loan_id)
            rows = None if include_installments else _neighbours(result["installments"], date.today())
            return _detail(result, rows)

    @server.tool(
        name="propose_loan_payments",
        description=(
            "Bilan des prélèvements d'un crédit (loan_id), avant et depuis le début de son suivi, sur "
            "tous les comptes (le compte de prélèvement a pu changer). Renvoie history_start (plus "
            "ancienne opération connue), start_number (première échéance suivie), past (échéances "
            "d'avant le suivi), current (échéances suivies échues) et shifts (échéances qui se "
            "suivent, payées avec le même retard : from_number, to_number, days, transaction_ids). "
            "Chaque échéance : installment_number, due_date, expected (mensualité + assurance), "
            "status (found : montant au centime, date à 7 jours et libellé habituel du crédit ; "
            "doubtful : montant à 10 % ou date à 20 jours ou libellé inconnu, avec reasons "
            "amount/date/payee ; missing ; linked ; outside : déclarée payée depuis un compte absent de NovaCompte ; "
            "unfound : relevé manquant, prélèvement à retrouver (candidates toujours cherchés) ; "
            "before_history), candidates (transaction_id, account_id, date, amount, payee, "
            "category_path, reasons), linked et postponed_hint (rien de prélevé ce mois-là entre "
            "deux échéances payées : report d'échéance, relevé manquant ou paiement depuis un autre compte). Ne modifie "
            "rien : montrer le bilan à l'utilisateur, puis link_loan_payments avec ce qu'il valide."
        ),
    )
    def propose_loan_payments(loan_id: int) -> dict[str, Any]:
        with run() as session:
            return _plain(loan_payments.review_payments(session, loan_id))

    @server.tool(
        name="search_loan_payment",
        description=(
            "Cherche à la main le prélèvement d'une échéance (loan_id, installment_number) que "
            "propose_loan_payments n'a pas trouvé : les débits de tout montant, sur tous les "
            "comptes non Crédit, à days jours (45 par défaut) de l'échéance, du plus proche au plus "
            "loin (transaction_id, account_id, date, amount, payee, category_path, reasons). Ne "
            "modifie rien."
        ),
    )
    def search_loan_payment(loan_id: int, installment_number: int, days: int = 45) -> list[dict]:
        with run() as session:
            return _plain(loan_payments.search_payment(session, loan_id, installment_number, days))

    @server.tool(
        name="create_loan",
        description=(
            "Crée un crédit à partir d'un contrat ou d'une capture que Claude a lu : name, kind "
            "(immobilier, consommation, vehicule, autre), principal (capital emprunté), "
            "nominal_rate, first_due_date, term_months (durée en mois). " + TERMS_HELP + " "
            "Facultatifs : institution, person_id, paying_account_id (compte d'où part la "
            "mensualité), tracked_separately, notes. L'outil crée le compte Crédit, le tableau "
            "d'amortissement calculé et les opérations d'intérêts et d'assurance échues. Si la "
            "banque donne son tableau, enchaîner avec set_loan_schedule. Les nombres s'écrivent "
            "en nombre ou en texte. Renvoie {loan, status, installments}. La suppression d'un "
            "crédit se fait dans l'onglet Crédits, pas ici."
        ),
    )
    def create_loan(
        name: str,
        kind: LoanKindName,
        principal: Number,
        nominal_rate: Number,
        first_due_date: date,
        term_months: int,
        institution: str | None = None,
        person_id: int | None = None,
        paying_account_id: int | None = None,
        apr: Number | None = None,
        installment: Number | None = None,
        insurance_monthly: Number = 0,
        share: Number = 1,
        start_date: date | None = None,
        start_balance: Number | None = None,
        tracked_separately: bool | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        given = dict(
            name=name, institution=institution, person_id=person_id, paying_account_id=paying_account_id,
            kind=kind, principal=_decimal(principal), nominal_rate=_decimal(nominal_rate),
            apr=_decimal(apr), first_due_date=first_due_date, term_months=term_months,
            installment=_decimal(installment), insurance_monthly=_decimal(insurance_monthly),
            share=_decimal(share), start_date=start_date, start_balance=_decimal(start_balance),
            tracked_separately=tracked_separately, notes=notes,
        )
        with run() as session:
            loan = loans_service.create_loan(session, LoanCreate(**given))
            return _detail(loans_service.loan_detail(session, loan.id))

    @server.tool(
        name="update_loan",
        description=(
            "Modifie un crédit (loan_id) : seuls les champs donnés changent (mêmes champs que "
            "create_loan, tous facultatifs). " + TERMS_HELP + " Changer le capital, le taux ou la "
            "durée d'un crédit calculé reconstruit son tableau et recalcule la mensualité, sauf "
            "si installment est donné. Un crédit qui suit le tableau de la banque n'accepte que "
            "les champs descriptifs (name, institution, person_id, paying_account_id, kind, apr, "
            "share, notes) : pour ses conditions, set_loan_schedule avec le nouveau tableau. "
            "clear vide des champs facultatifs (institution, person_id, paying_account_id, apr, "
            "notes) ; un champ absent reste inchangé. "
            "Renvoie {loan, status, installments}."
        ),
    )
    def update_loan(
        loan_id: int,
        name: str | None = None,
        institution: str | None = None,
        person_id: int | None = None,
        paying_account_id: int | None = None,
        kind: LoanKindName | None = None,
        principal: Number | None = None,
        nominal_rate: Number | None = None,
        apr: Number | None = None,
        first_due_date: date | None = None,
        term_months: int | None = None,
        installment: Number | None = None,
        insurance_monthly: Number | None = None,
        share: Number | None = None,
        start_date: date | None = None,
        start_balance: Number | None = None,
        tracked_separately: bool | None = None,
        notes: str | None = None,
        clear: list[LoanClearable] | None = None,
    ) -> dict[str, Any]:
        given = dict(
            name=name, institution=institution, person_id=person_id, paying_account_id=paying_account_id,
            kind=kind, principal=_decimal(principal), nominal_rate=_decimal(nominal_rate), apr=_decimal(apr),
            first_due_date=first_due_date, term_months=term_months, installment=_decimal(installment),
            insurance_monthly=_decimal(insurance_monthly), share=_decimal(share), start_date=start_date,
            start_balance=_decimal(start_balance), tracked_separately=tracked_separately, notes=notes,
        )
        sent = {key: value for key, value in given.items() if value is not None}
        both = sorted(set(sent) & set(clear or []))
        if both:
            raise ToolError(f"Un champ ne peut pas être à la fois changé et vidé : {', '.join(both)}.")
        sent.update(dict.fromkeys(clear or [], None))
        if not sent:
            raise ToolError("Aucune modification donnée.")
        with run() as session:
            loans_service.update_loan(session, loan_id, LoanUpdate(**sent))
            return _detail(loans_service.loan_detail(session, loan_id))

    @server.tool(
        name="set_loan_schedule",
        description=(
            "Remplace le tableau d'amortissement d'un crédit (loan_id) par celui de la banque, "
            "lu sur un PDF ou une capture : rows = liste de lignes. " + SCHEDULE_HELP + " Le "
            "tableau est vérifié ligne par ligne (le refus nomme la ligne, rien n'est écrit). "
            "Ensuite le crédit suit la banque : durée, première échéance, mensualité et "
            "assurance viennent du tableau et ne sont plus recalculées. Renvoie {loan, status, "
            "installments}."
        ),
    )
    def set_loan_schedule(loan_id: int, rows: list[ScheduleRow]) -> dict[str, Any]:
        if not rows:
            raise ToolError("Le tableau n'a aucune ligne.")
        parsed = [
            InstallmentInput(
                due_date=line.due_date, payment=_decimal(line.payment), principal=_decimal(line.principal),
                interest=_decimal(line.interest), insurance=_decimal(line.insurance),
                remaining=_decimal(line.remaining),
            )
            for line in rows
        ]
        with run() as session:
            loans_service.set_bank_schedule(session, loan_id, rows=parsed)
            return _detail(loans_service.loan_detail(session, loan_id))

    @server.tool(
        name="link_loan_payments",
        description=(
            "Rattache à un crédit (loan_id) des prélèvements bancaires, après accord de "
            "l'utilisateur sur la liste exacte. Deux formes. (1) transaction_ids : chaque débit est "
            "apparié à l'échéance la plus proche par la date. (2) Le bilan validé de "
            "propose_loan_payments : links ([{transaction_id, installment_number}], appariement "
            "explicite, contrôle de date muet), outside (numéros d'échéances payées depuis un compte "
            "absent de NovaCompte, seulement si l'utilisateur le sait), unfound (numéros d'échéances "
            "dont le relevé manque : rien ne prouve le paiement, elles restent à retrouver et un "
            "lien donné plus tard les remplace) et start_from (nouvelle première échéance suivie : recule la date de "
            "départ ; chaque échéance de start_from jusqu'au début actuel doit être dans links, "
            "outside ou unfound ; outside et unfound font baisser la dette par une opération du compte "
            "Crédit, sans dépense). Ne pas mélanger les deux formes. Une "
            "sauvegarde nommée de la base est toujours faite juste avant. Chaque débit devient un "
            "virement vers le compte Crédit (sa catégorie est retirée) et la contrepartie est "
            "créée sur le compte Crédit : la dette baisse. Tout est refusé, sans sauvegarde, si "
            "le compte Crédit est clos, ou si une opération est déjà un virement (sauf un virement "
            "en attente vers ce compte Crédit, qui reçoit alors sa contrepartie), ventilée, déjà "
            "rattachée ou sur un compte Crédit. Renvoie {linked, outside, unfound, start_date, backup}. "
            "Annulable une opération à la fois avec unlink_loan_payment."
        ),
    )
    def link_loan_payments(loan_id: int, transaction_ids: list[int] | None = None,
                           links: list[LoanPaymentLink] | None = None, outside: list[int] | None = None,
                           unfound: list[int] | None = None, start_from: int | None = None) -> dict[str, Any]:
        review = bool(links or outside or unfound or start_from is not None)
        if review and transaction_ids:
            raise ToolError("Donnez soit transaction_ids, soit links, outside, unfound et start_from, pas les deux.")
        if not review and not transaction_ids:
            raise ToolError("Aucun prélèvement à rattacher.")
        with run() as session:
            if review:
                pairs = [(link.transaction_id, link.installment_number) for link in links or []]
                return _plain(loan_payments.apply_review(session, loan_id, pairs, list(outside or []), start_from,
                                                        unfound=list(unfound or [])))
            result = loans_service.link_payments(session, loan_id, transaction_ids, backup=True)
            return _plain({**result, "outside": 0, "unfound": 0, "start_date": loans_service.get_loan(session, loan_id).start_date})

    @server.tool(
        name="unlink_loan_payment",
        description=(
            "Détache un prélèvement d'un crédit (loan_id) : transaction_id est le débit bancaire "
            "ou sa contrepartie sur le compte Crédit, ou une échéance déclarée payée ailleurs ou sans relevé "
            "(supprimée). La contrepartie est supprimée et le débit redevient une opération "
            "ordinaire, avec la catégorie qu'il avait avant le rattachement (sans catégorie s'il a "
            "été rattaché avant cette mémoire). Renvoie {unlinked: true}."
        ),
    )
    def unlink_loan_payment(loan_id: int, transaction_id: int) -> dict[str, Any]:
        with run() as session:
            loans_service.unlink_payment(session, loan_id, transaction_id)
        return {"unlinked": True}

    @server.tool(
        name="recalibrate_loan",
        description=(
            "Aligne un crédit (loan_id) sur le capital restant dû donné par la banque à une date "
            "(date AAAA-MM-JJ, ni dans le futur ni avant l'ouverture du compte Crédit ; remaining = "
            "capital restant dû ce jour-là). L'écart avec le solde du compte Crédit est écrit en "
            "opération « Recalage » ; sur un crédit calculé, les échéances suivantes sont "
            "recalculées à partir de ce capital (avec la même mensualité), et ce recalage est "
            "gardé si les conditions du crédit changent ensuite (update_loan). Un crédit qui suit le tableau de la banque n'est jamais "
            "recalculé : un écart de plus d'un euro est refusé, importer le nouveau tableau avec "
            "set_loan_schedule. Renvoie {difference, adjustment_id, installments_recomputed}."
        ),
    )
    def recalibrate_loan(loan_id: int, date: date, remaining: Number) -> dict[str, Any]:
        with run() as session:
            return _plain(loans_service.recalibrate(session, loan_id, date, _decimal(remaining)))
