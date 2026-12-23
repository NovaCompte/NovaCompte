"""Account business rules, shared by the REST API and the MCP tools."""

from datetime import date

from sqlmodel import Session, func, or_, select

from backend.models import (
    Account,
    BankAccountLink,
    ImportBatch,
    Loan,
    Person,
    PortfolioOperation,
    Reconciliation,
    Rule,
    Transaction,
)
from backend.schemas import AccountCreate, AccountUpdate
from backend.services.account_types import ACCOUNT_TYPES, default_availability, normalize_type
from backend.services.balances import compute_account_balance, compute_all_balances
from backend.services.errors import ConflictError, NotFoundError, ValidationError


def _get_account(session: Session, account_id: int) -> Account:
    """Load an account or raise NotFoundError."""
    account = session.get(Account, account_id)
    if account is None:
        raise NotFoundError("Account not found", "Compte introuvable")
    return account


def _ensure_person(session: Session, person_id: int | None) -> None:
    """Raise ValidationError when person_id is set but no such person exists."""
    if person_id is not None and session.get(Person, person_id) is None:
        raise ValidationError("Person not found", "Personne introuvable")


def _portfolio_operation_count(session: Session, account_id: int) -> int:
    """Number of lines in the securities journal of an account."""
    return session.exec(
        select(func.count()).select_from(PortfolioOperation).where(PortfolioOperation.account_id == account_id)
    ).one()


def _ensure_portfolio_currency(has_portfolio: bool, currency: str) -> None:
    """Securities are only valued in euros: refuse them on an account in another currency."""
    if has_portfolio and currency != "EUR":
        message = "Un compte qui gère des titres doit être en euros."
        raise ValidationError(message, message)


def _canonical_type(value: str) -> str:
    """A known type in its key form ("PEA " -> "pea"); any other free text kept as typed."""
    key = normalize_type(value)
    return key if key in ACCOUNT_TYPES else value


def list_accounts(session: Session) -> list[Account]:
    """Every account, open and closed."""
    return list(session.exec(select(Account)).all())


def create_account(session: Session, payload: AccountCreate) -> Account:
    """Create an account after checking its owner exists.

    A known type is stored in its key form, and an account sent without availability gets the
    one its type implies (Livret -> immediate, PER -> locked...).
    """
    _ensure_person(session, payload.person_id)
    _ensure_portfolio_currency(payload.has_portfolio, payload.currency)
    fields = payload.model_dump()
    fields["type"] = _canonical_type(payload.type)
    if fields["availability"] is None:
        fields["availability"] = default_availability(fields["type"])
    account = Account(**fields)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def update_account(session: Session, account_id: int, payload: AccountUpdate) -> Account:
    """Replace every editable field of an account (full update).

    is_favorite and has_portfolio are the exceptions: None (field not sent) keeps the current value.

    The account of a loan keeps its type ("credit") and availability ("debt"): the Credits tab,
    the debt figures and the generated interest all rely on them, so a change is refused
    (ValidationError) whatever the client, screen, REST or MCP.
    """
    account = _get_account(session, account_id)
    if (payload.type != account.type or payload.availability != account.availability) and session.exec(
            select(Loan).where(Loan.account_id == account_id)).first() is not None:
        message = ("Le compte d'un crédit garde le type Crédit et la disponibilité Dettes : "
                   "ils ne se changent pas.")
        raise ValidationError(message, message)
    _ensure_person(session, payload.person_id)
    has_portfolio = account.has_portfolio if payload.has_portfolio is None else payload.has_portfolio
    _ensure_portfolio_currency(has_portfolio, payload.currency)
    if account.has_portfolio and not has_portfolio and _portfolio_operation_count(session, account_id):
        message = "Ce compte a encore des mouvements de titres : supprimez-les avant de retirer son portefeuille."
        raise ConflictError(message, message)
    for field, value in payload.model_dump().items():
        if field in ("is_favorite", "has_portfolio") and value is None:
            continue
        setattr(account, field, _canonical_type(value) if field == "type" else value)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def patch_account(session: Session, account_id: int, **changes) -> Account:
    """Change only the given fields of an account.

    The current values are merged with the changes and sent through update_account, so a
    partial change gets the same validation as a full one. A new type sent without an
    availability brings the availability of that type (the previous one belonged to the old
    type); a type outside the list keeps the current availability.
    """
    account = _get_account(session, account_id)
    merged = {field: getattr(account, field) for field in AccountUpdate.model_fields}
    merged.update(changes)
    if changes.get("type") is not None and "availability" not in changes:
        if normalize_type(changes["type"]) != normalize_type(account.type):
            merged["availability"] = default_availability(changes["type"]) or account.availability
    return update_account(session, account_id, AccountUpdate(**merged))


def _account_uses(session: Session, account_id: int, loan_account: bool = False) -> list[str]:
    """What still points to an account, in French words for the refusal message.

    Counts its operations, its import batches, the rules scoped to it or targeting it, the loans
    debited from it and the pending transfers of other accounts waiting for it. Empty when the
    account can go.

    With loan_account=True (deleting a loan with its credit account) the loan record, the
    account's own operations and the pending transfers waiting for it are not counted: the
    loan deletion removes or releases them itself.
    """
    uses = []
    operations = 0 if loan_account else session.exec(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id)
    ).one()
    if operations:
        uses.append(f"{operations} opération{'s' if operations > 1 else ''}")
    if not loan_account and session.exec(select(Loan).where(Loan.account_id == account_id)).first() is not None:
        uses.append("une fiche de crédit (à supprimer dans l'onglet Crédits)")
    debited = session.exec(
        select(func.count()).select_from(Loan).where(
            Loan.paying_account_id == account_id, Loan.account_id != account_id
        )
    ).one()
    if debited:
        label = "un crédit prélevé" if debited == 1 else f"{debited} crédits prélevés"
        uses.append(f"{label} sur ce compte (à changer dans l'onglet Crédits)")
    trades = _portfolio_operation_count(session, account_id)
    if trades:
        uses.append(f"{trades} mouvement{'s' if trades > 1 else ''} de titres")
    batches = session.exec(
        select(func.count()).select_from(ImportBatch).where(ImportBatch.account_id == account_id)
    ).one()
    if batches:
        uses.append(f"{batches} import{'s' if batches > 1 else ''} dans l'historique")
    rules = session.exec(
        select(func.count()).select_from(Rule).where(
            or_(Rule.scope_account_id == account_id, Rule.transfer_account_id == account_id)
        )
    ).one()
    if rules:
        uses.append(f"{rules} règle{'s' if rules > 1 else ''}")
    waiting = session.exec(
        select(func.count()).select_from(Transaction).where(
            Transaction.transfer_target_account_id == account_id, Transaction.account_id != account_id
        )
    ).one()
    if waiting and not loan_account:
        uses.append(f"{waiting} virement{'s' if waiting > 1 else ''} en attente vers lui")
    return uses


def release_account_references(session: Session, account_id: int) -> None:
    """Forget what may go with a deleted account: reconciliations and bank links. Does not commit.

    Neither blocks a deletion, but left in place they would pass to the next account created,
    which SQLite may give the same id: a linked bank account would then feed it its statements.
    """
    for link in session.exec(select(BankAccountLink).where(BankAccountLink.account_id == account_id)).all():
        link.account_id = None
        session.add(link)
    for reconciliation in session.exec(
        select(Reconciliation).where(Reconciliation.account_id == account_id)
    ).all():
        session.delete(reconciliation)


def delete_account(session: Session, account_id: int) -> None:
    """Delete an account that nothing uses any more.

    SQLite foreign keys are not enforced here, so deleting a used account would leave orphan
    operations, rules and pending transfers (and a new account reusing the id would inherit
    them). The deletion is therefore refused with ConflictError (409) while anything still
    points to the account; the message says what, and suggests closing the account instead.
    """
    account = _get_account(session, account_id)
    uses = _account_uses(session, account_id)
    if uses:
        detail = (
            f"Le compte \"{account.name}\" ne peut pas être supprimé : il a encore "
            f"{', '.join(uses)}. Pour garder son historique, cochez plutôt \"Compte clôturé\"."
        )
        raise ConflictError(detail, detail)
    release_account_references(session, account_id)
    session.delete(account)
    session.commit()


def _sync_loans(session: Session) -> None:
    """Bring the loans' generated operations up to date (once a day) before a balance is read.

    Imported here: loans_service imports this module, a top-level import would be circular.
    """
    from backend.services.loans_service import sync_once_a_day
    sync_once_a_day(session)


def get_account_balance(session: Session, account_id: int) -> float:
    """Current balance of an account (raises NotFoundError for an unknown id).

    The loans are synced first, so a credit account shows the installments due since the
    last visit (also for the MCP list_accounts tool, which reads balances through here).
    """
    account = _get_account(session, account_id)
    _sync_loans(session)
    return compute_account_balance(session, account)


def list_freshness(session: Session) -> list[dict]:
    """How up to date each account is: date of its last operation and of its last import.

    One entry per account (closed ones included, in list order):
    {account_id, last_operation_date, last_import_at}, None when there is none.
    The last operation is the real measure of freshness (a statement imported today may stop
    a week ago); operations dated after today (scheduled ones) are ignored, or they would make
    an account look up to date.
    """
    today = date.today()
    last_operations = dict(
        session.exec(
            select(Transaction.account_id, func.max(Transaction.date))
            .where(Transaction.date <= today)
            .group_by(Transaction.account_id)
        ).all()
    )
    last_imports = dict(
        session.exec(
            select(ImportBatch.account_id, func.max(ImportBatch.imported_at)).group_by(ImportBatch.account_id)
        ).all()
    )
    return [
        {
            "account_id": account.id,
            "last_operation_date": last_operations.get(account.id),
            "last_import_at": last_imports.get(account.id),
        }
        for account in list_accounts(session)
    ]


def list_balances(session: Session) -> dict[int, float]:
    """Current balance of every account, keyed by account id (see balances.compute_all_balances).

    The loans are synced first, like get_account_balance.
    """
    _sync_loans(session)
    return compute_all_balances(session)
