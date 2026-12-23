"""Loans: create a loan with its credit account and schedule, generate its operations, status, delete.

A loan owns a credit account (type "credit", availability "debt"). Each due installment
produces up to two operations on that account, the interest and the insurance (the capital
part is the user's own payment, linked later as a transfer). The generation is idempotent:
``sync_loan`` makes the operations match the schedule, creating, correcting and deleting as
needed, so it can run after every write and once a day on read.
"""
import functools
import threading
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Callable, Optional

from sqlalchemy import or_
from sqlmodel import Session, func, select

from backend import database
from backend.models import HELD_LOAN_PARTS, Account, Category, Loan, LoanInstallment, Setting, Transaction
from backend.schemas import AccountCreate, InstallmentInput, LoanCreate, LoanUpdate
from backend.services import accounts_service, transfer_matcher
from backend.services import backup as backup_service
from backend.services.categories_transfer import fold
from backend.services.errors import ConflictError, NotFoundError, ValidationError
from backend.services.loan_schedule import (
    CENT, Installment, ScheduleError, add_months, compute_schedule, monthly_payment, parse_schedule_text,
    validate_schedule,
)
from backend.services.payee_normalize import normalize_payee
from backend.services.periods import check_year

PARENT_CATEGORY = "Crédits"
INTEREST_CATEGORY = "Intérêts d'emprunt"
INSURANCE_CATEGORY = "Assurance emprunteur"
# The only values ever written in Transaction.loan_part.
LOAN_PARTS = ("interest", "insurance", "adjustment", *HELD_LOAN_PARTS)
SYNC_SETTING = "loans_synced_on"
# One generation at a time: two reads opening together (Summary and balances) both saw the
# operations missing and wrote them twice, or both inserted the same settings row (C-216).
# The application runs in one process, so a process lock is enough. Re-entrant because
# sync_once_a_day holds it around sync_loan.
_SYNC_LOCK = threading.RLock()
# Settings keys holding the id of the category of each generated part (C-233).
LOAN_CATEGORY_SETTINGS = {
    "interest": "loans_interest_category_id",
    "insurance": "loans_insurance_category_id",
}


def french_number_errors(function: Callable) -> Callable:
    """Decorator: an absurd number (too many digits, NaN) becomes a French ValidationError.

    ``decimal`` raises InvalidOperation when a value overflows its 28 digits or is not a
    number; left alone it would reach the client as a 500 or a raw error. Guarding the public
    writes of this service covers the screen, the REST routes and the MCP tools at once. The
    session is rolled back, so nothing half written stays.
    """
    @functools.wraps(function)
    def guarded(session: Session, *args, **kwargs):
        try:
            return function(session, *args, **kwargs)
        except InvalidOperation as error:
            session.rollback()
            message = "Un des nombres saisis est illisible ou trop grand."
            raise ValidationError(message, message) from error
    return guarded


def _round(amount: Decimal) -> Decimal:
    """Round an amount to the cent, half up."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _check_part(part: str) -> str:
    """Return ``part`` when it is a legal loan_part, else raise ValueError (a programming error)."""
    if part not in LOAN_PARTS:
        raise ValueError(f"loan_part inconnu : {part}")
    return part


def _find_category(session: Session, name: str, kind: str, parent_id: Optional[int]) -> Optional[Category]:
    """Find a category by name (case and accents ignored), preferring the one under ``parent_id``."""
    wanted = fold(name)
    matches = [c for c in session.exec(select(Category).where(Category.kind == kind)).all()
               if fold(c.name) == wanted]
    for category in matches:
        if category.parent_id == parent_id:
            return category
    return matches[0] if matches else None


def _most_used_category(session: Session, part: str) -> Optional[Category]:
    """The category holding most of the generated operations of one part (interest or insurance)."""
    row = session.exec(
        select(Transaction.category_id, func.count())
        .where(Transaction.loan_part == part, Transaction.category_id.is_not(None))
        .group_by(Transaction.category_id)
        .order_by(func.count().desc())
    ).first()
    return session.get(Category, row[0]) if row else None


def _loan_category(session: Session, part: str, name: str) -> Category:
    """The category of one part, remembered by id in the settings table (C-233).

    Looked up by id first, so the user may rename or move it without breaking the link: a
    lookup by name made a renamed category be recreated the next day, with every generated
    operation moved into the new one. When no id is stored yet (a base from before C-233) or
    the stored category is gone, the category already holding that part's operations is
    taken, then one with the expected name (a user's own "Assurance emprunteur" is reused),
    and only then a new one is created under "Crédits". The id found is stored.
    """
    key = LOAN_CATEGORY_SETTINGS[part]
    stored = session.get(Setting, key)
    category = None
    if stored is not None and stored.value.isdigit():
        category = session.get(Category, int(stored.value))
    if category is None:
        category = _most_used_category(session, part)
    if category is None:
        parent = _find_category(session, PARENT_CATEGORY, "depense", None)
        category = _find_category(session, name, "depense", parent.id if parent else None)
        if category is None:
            if parent is None:
                parent = Category(name=PARENT_CATEGORY, kind="depense")
                session.add(parent)
                session.flush()
            category = Category(name=name, kind="depense", parent_id=parent.id)
            session.add(category)
            session.flush()
    if stored is None:
        stored = Setting(key=key, value="")
    if stored.value != str(category.id):
        stored.value = str(category.id)
        session.add(stored)
    return category


def ensure_loan_categories(session: Session) -> tuple[int, int]:
    """Return the ids of the interest and insurance categories, creating what is missing. Commits.

    Both are remembered by id (see _loan_category): renaming or moving them is safe.
    """
    interest = _loan_category(session, "interest", INTEREST_CATEGORY)
    insurance = _loan_category(session, "insurance", INSURANCE_CATEGORY)
    session.commit()
    return interest.id, insurance.id


def get_loan(session: Session, loan_id: int) -> Loan:
    """Load a loan or raise NotFoundError."""
    loan = session.get(Loan, loan_id)
    if loan is None:
        raise NotFoundError("Loan not found", "Crédit introuvable")
    return loan


def _installments(session: Session, loan: Loan) -> list[LoanInstallment]:
    """The stored schedule of a loan, in order."""
    return list(session.exec(
        select(LoanInstallment).where(LoanInstallment.loan_id == loan.id).order_by(LoanInstallment.number)
    ).all())


# Longest term accepted (50 years): beyond it a typing slip would build a schedule of thousands of lines.
MAX_TERM_MONTHS = 600


def _validate(session: Session, payload: LoanCreate) -> None:
    """Raise ValidationError (in French) when the terms of a new loan make no sense."""
    def refuse(message: str) -> None:
        raise ValidationError(message, message)

    if payload.principal <= 0:
        refuse("Le capital emprunté doit être positif.")
    if payload.nominal_rate < 0:
        refuse("Le taux ne peut pas être négatif.")
    if payload.term_months < 1:
        refuse("La durée doit être d'au moins un mois.")
    if payload.term_months > MAX_TERM_MONTHS:
        refuse(f"La durée ne peut pas dépasser {MAX_TERM_MONTHS} mois (50 ans).")
    if not (Decimal("0") < payload.share <= Decimal("1")):
        refuse("La quotité doit être comprise entre 0 (exclu) et 1.")
    if payload.insurance_monthly < 0:
        refuse("L'assurance ne peut pas être négative.")
    if payload.installment is not None and payload.installment <= 0:
        refuse("La mensualité doit être positive.")
    if (payload.start_date is None) != (payload.start_balance is None):
        refuse("Pour suivre un crédit en cours de route, indiquez la date et le capital restant dû.")
    if payload.start_balance is not None and payload.start_balance <= 0:
        refuse("Le capital restant dû doit être positif.")
    if payload.paying_account_id is not None and session.get(Account, payload.paying_account_id) is None:
        refuse("Compte de prélèvement introuvable.")
    check_year(payload.first_due_date.year)
    if payload.start_date is not None:
        check_year(payload.start_date.year)


def _build_schedule(payload: LoanCreate, installment: Decimal) -> list[Installment]:
    """Compute the schedule, from the origin or from a known balance (start midway).

    Midway, the installments due up to ``start_date`` come from the origin schedule and the
    later ones are recomputed from the known balance with the same installment, so the
    interest follows the balance the user actually owes.
    """
    insurance = payload.insurance_monthly
    full = compute_schedule(payload.principal, payload.nominal_rate, payload.first_due_date,
                            payload.term_months, installment, insurance)
    if payload.start_date is None:
        return full
    kept = [row for row in full if row.due_date <= payload.start_date]
    left = payload.term_months - len(kept)
    if left < 1:
        raise ScheduleError("La date de départ est après la dernière échéance.")
    next_due = add_months(payload.first_due_date, len(kept), payload.first_due_date.day)
    tail = compute_schedule(payload.start_balance, payload.nominal_rate, next_due, left,
                            installment, insurance, first_number=len(kept) + 1,
                            anchor_day=payload.first_due_date.day)
    return kept + tail


@french_number_errors
def create_loan(session: Session, payload: LoanCreate, today: date | None = None) -> Loan:
    """Create a loan, its credit account and its schedule, then generate the due operations.

    Raises ValidationError on inconsistent terms or an unknown paying account. The schedule
    is computed before anything is written so a refusal leaves no orphan account.
    """
    _validate(session, payload)
    try:
        installment = payload.installment if payload.installment is not None else monthly_payment(
            payload.principal, payload.nominal_rate, payload.term_months)
        rows = _build_schedule(payload, installment)
    except ScheduleError as error:
        raise ValidationError(str(error), str(error)) from error

    if payload.tracked_separately is not None:
        tracked = payload.tracked_separately
    elif payload.paying_account_id is not None:
        tracked = session.get(Account, payload.paying_account_id).tracked_separately
    else:
        tracked = False
    if payload.start_date is not None:
        opening_balance, opening_date = -payload.start_balance, payload.start_date
    else:
        opening_balance = -payload.principal
        opening_date = add_months(payload.first_due_date, -1, payload.first_due_date.day)
    account = accounts_service.create_account(session, AccountCreate(
        name=payload.name, person_id=payload.person_id, type="credit", institution=payload.institution,
        opening_balance=float(opening_balance), opening_date=opening_date, availability="debt",
        tracked_separately=tracked, notes=payload.notes))

    loan = Loan(
        account_id=account.id, paying_account_id=payload.paying_account_id, kind=payload.kind,
        principal=payload.principal, nominal_rate=payload.nominal_rate, apr=payload.apr,
        first_due_date=payload.first_due_date, term_months=payload.term_months, installment=installment,
        insurance_monthly=payload.insurance_monthly, share=payload.share, start_date=payload.start_date,
        start_balance=payload.start_balance, schedule_source="calcul", notes=payload.notes)
    session.add(loan)
    session.flush()
    for row in rows:
        session.add(LoanInstallment(
            loan_id=loan.id, number=row.number, due_date=row.due_date, payment=row.payment,
            principal=row.principal, interest=row.interest, insurance=row.insurance, remaining=row.remaining))
    session.commit()
    session.refresh(loan)
    sync_loan(session, loan, today)
    return loan


def _store_schedule(session: Session, loan: Loan, rows: list[Installment], from_number: int = 1) -> None:
    """Replace the stored installments numbered ``from_number`` and above by ``rows``. Does not commit.

    The generated operations of the removed installments go first (``sync_loan`` recreates the
    ones still wanted), so no operation keeps pointing to a deleted installment. The other
    operations that point to one (an explicitly linked payment) are moved to the new
    installment of the same number, or lose the link when that number is gone.
    """
    old = [row for row in _installments(session, loan) if row.number >= from_number]
    old_ids = {row.id for row in old}
    old_numbers = {row.id: row.number for row in old}
    for operation in session.exec(select(Transaction).where(
            Transaction.account_id == loan.account_id, Transaction.loan_part.in_(("interest", "insurance")))).all():
        if operation.loan_installment_id in old_ids:
            session.delete(operation)
    for row in old:
        session.delete(row)
    session.flush()
    for row in rows:
        session.add(LoanInstallment(
            loan_id=loan.id, number=row.number, due_date=row.due_date, payment=row.payment,
            principal=row.principal, interest=row.interest, insurance=row.insurance, remaining=row.remaining))
    session.flush()
    if old_ids:
        new_ids = {row.number: row.id for row in _installments(session, loan)}
        for operation in session.exec(select(Transaction).where(
                Transaction.account_id == loan.account_id, Transaction.loan_installment_id.in_(old_ids))).all():
            operation.loan_installment_id = new_ids.get(old_numbers[operation.loan_installment_id])
            session.add(operation)
        session.flush()


def _recalibrated_tail(nominal_rate: Decimal, first_due_date: date, term_months: int, installment: Decimal,
                       insurance: Decimal, kept_count: int, remaining: Decimal) -> list[Installment]:
    """The installments after a recalibration: ``remaining`` repaid with the same installment.

    ``kept_count`` installments (those due up to the recalibration date) stay as they are; the
    tail starts with the next number and date, within the contract term ``term_months``, and
    stops as soon as the capital is repaid (an early repayment shortens the loan). Empty when
    nothing remains or the contract term is over. Raises ScheduleError when the installment
    cannot cover the first interest.
    """
    left = term_months - kept_count
    if remaining <= 0 or left < 1:
        return []
    next_due = add_months(first_due_date, kept_count, first_due_date.day)
    return compute_schedule(remaining, nominal_rate, next_due, left, installment, insurance,
                            first_number=kept_count + 1, anchor_day=first_due_date.day)


def _opening_date(terms: LoanCreate) -> date:
    """Opening date of the credit account for these terms: the start date midway, else one month before the first due date."""
    if terms.start_date is not None:
        return terms.start_date
    return add_months(terms.first_due_date, -1, terms.first_due_date.day)


def _surviving_recalibration(loan: Loan, terms: LoanCreate) -> tuple[date, Decimal] | None:
    """The stored recalibration ``(date, capital)`` to re-apply on a schedule rebuilt from ``terms``.

    None when the loan has none, or when it falls before the opening date of the new terms (a
    later start point or first due date): the new starting figure then supersedes it.
    """
    if loan.recalibrated_on is None or loan.recalibrated_capital is None:
        return None
    if loan.recalibrated_on < _opening_date(terms):
        return None
    return loan.recalibrated_on, loan.recalibrated_capital


# Fields that shape the schedule: refused on a loan whose schedule comes from the bank.
SCHEDULE_FIELDS = ("principal", "nominal_rate", "first_due_date", "term_months", "installment",
                   "insurance_monthly", "start_date", "start_balance")
# Fields stored in non-nullable columns (the loan's, and the account's tracked_separately): an
# explicit None means "not sent", it would otherwise reach the database as NULL (a 500).
REQUIRED_FIELDS = ("name", "kind", "principal", "nominal_rate", "first_due_date", "term_months",
                   "insurance_monthly", "share", "tracked_separately")
ACCOUNT_FIELDS = ("name", "institution", "person_id", "tracked_separately", "notes")


@french_number_errors
def update_loan(session: Session, loan_id: int, payload: LoanUpdate, today: date | None = None) -> Loan:
    """Change a loan; only the fields sent in ``payload`` apply. Commits.

    The name, institution, person, separate tracking and notes go to the credit account. When
    a schedule field changes on a computed loan, the schedule is rebuilt and the installment is
    recomputed unless one is given (changing the principal, rate or term without an
    installment recomputes it; a given installment is kept). A loan with a bank schedule only
    accepts descriptive fields: the new table has to be imported instead. A field whose value
    equals the stored one counts as not sent. Raises ValidationError on inconsistent terms,
    nothing being written.

    The rebuilt schedule re-applies the last recalibration (see ``_surviving_recalibration``):
    without it, changing only the insurance would rebuild from the origin and lose an early
    repayment, leaving a balance gap and a lump as the last installment.
    """
    loan = get_loan(session, loan_id)
    account = session.get(Account, loan.account_id)
    terms = dict(
        name=account.name, institution=account.institution, person_id=account.person_id,
        paying_account_id=loan.paying_account_id, kind=loan.kind, principal=loan.principal,
        nominal_rate=loan.nominal_rate, apr=loan.apr, first_due_date=loan.first_due_date,
        term_months=loan.term_months, installment=loan.installment, insurance_monthly=loan.insurance_monthly,
        share=loan.share, start_date=loan.start_date, start_balance=loan.start_balance,
        tracked_separately=account.tracked_separately, notes=account.notes)
    # A field resent with its stored value counts as not sent: a form that posts everything back
    # neither refuses a bank-schedule loan nor rebuilds a computed schedule for nothing.
    sent = {name: getattr(payload, name) for name in payload.model_fields_set
            if not (getattr(payload, name) is None and name in REQUIRED_FIELDS)
            and getattr(payload, name) != terms[name]}
    changed_schedule = [name for name in SCHEDULE_FIELDS if name in sent]
    if "person_id" in sent:  # the account is written directly, past accounts_service's own check
        accounts_service._ensure_person(session, sent["person_id"])
    if changed_schedule and loan.schedule_source == "banque":
        _refuse("Ce crédit suit le tableau de la banque : pour changer ses conditions, "
                "importez le nouveau tableau d'amortissement.")

    terms.update(sent)
    if any(name in sent for name in ("principal", "nominal_rate", "term_months")) and sent.get("installment") is None:
        terms["installment"] = None  # recomputed below, a given installment would have been kept
    merged = LoanCreate(**terms)
    _validate(session, merged)
    rows = None
    recalibration = None
    if changed_schedule:
        recalibration = _surviving_recalibration(loan, merged)
        try:
            installment = merged.installment if merged.installment is not None else monthly_payment(
                merged.principal, merged.nominal_rate, merged.term_months)
            rows = _build_schedule(merged, installment)
            if recalibration is not None:
                as_of, capital = recalibration
                kept = [row for row in rows if row.due_date <= as_of]
                rows = kept + _recalibrated_tail(merged.nominal_rate, merged.first_due_date, merged.term_months,
                                                 installment, merged.insurance_monthly, len(kept), capital)
        except ScheduleError as error:
            raise ValidationError(str(error), str(error)) from error
        loan.installment = installment
        loan.recalibrated_on, loan.recalibrated_capital = recalibration or (None, None)

    for name in ("paying_account_id", "kind", "apr", "share", "notes", *SCHEDULE_FIELDS):
        if name in sent and name != "installment":  # the installment was settled above
            setattr(loan, name, getattr(merged, name))
    for name in ACCOUNT_FIELDS:
        if name in sent:
            setattr(account, name, getattr(merged, name))
    if changed_schedule:
        if merged.start_date is not None:
            account.opening_balance, account.opening_date = float(-merged.start_balance), merged.start_date
        else:
            account.opening_balance = float(-merged.principal)
            account.opening_date = add_months(merged.first_due_date, -1, merged.first_due_date.day)
        _store_schedule(session, loan, rows)
    session.add(loan)
    session.add(account)
    session.commit()
    session.refresh(loan)
    sync_loan(session, loan, today)
    return loan


@french_number_errors
def set_bank_schedule(session: Session, loan_id: int, rows: list[InstallmentInput] | None = None,
                      text: str | None = None, today: date | None = None) -> Loan:
    """Replace the schedule by the bank's amortization table, given as ``rows`` or pasted ``text``. Commits.

    Exactly one of the two is expected. The table is checked line by line (a refusal names the
    line, nothing is written). The loan then follows the bank: ``schedule_source`` is
    "banque", the term, first due date, installment and insurance come from the table and are
    never recomputed. A loan tracked from the origin gets its principal and its opening balance
    from the first line (capital left after it plus its capital part). A stored recalibration
    is forgotten: the bank's table already holds what happened (an early repayment included).
    """
    if (rows is None) == (text is None):
        _refuse("Indiquez le tableau de la banque soit en lignes, soit en texte, pas les deux ni aucun.")
    loan = get_loan(session, loan_id)
    try:
        if text is not None:
            parsed = parse_schedule_text(text)
        else:
            parsed = [Installment(index, row.due_date, row.payment, row.principal, row.interest,
                                  row.insurance, row.remaining) for index, row in enumerate(rows, start=1)]
        validate_schedule(parsed)
    except ScheduleError as error:
        raise ValidationError(str(error), str(error)) from error
    first = parsed[0]
    loan.schedule_source = "banque"
    loan.term_months = len(parsed)
    loan.first_due_date = first.due_date
    loan.installment = first.payment
    loan.insurance_monthly = first.insurance
    loan.recalibrated_on = loan.recalibrated_capital = None
    if loan.start_date is None:
        account = session.get(Account, loan.account_id)
        loan.principal = first.principal + first.remaining
        account.opening_balance = float(-loan.principal)
        account.opening_date = add_months(first.due_date, -1, first.due_date.day)
        session.add(account)
    _store_schedule(session, loan, parsed)
    session.add(loan)
    session.commit()
    session.refresh(loan)
    sync_loan(session, loan, today)
    return loan


def write_adjustment(session: Session, loan: Loan, as_of: date, difference: Decimal, remaining: Decimal) -> int | None:
    """Write a gap of the credit account as a "Recalage" operation dated ``as_of``. Does not commit.

    ``remaining`` is the bank's figure the gap aligns on (quoted in the memo). Nothing is
    written for a zero gap. Returns the id of the operation, or None.
    """
    if difference == 0:
        return None
    interest_id, _ = ensure_loan_categories(session)
    memo = f"Recalage : capital restant dû selon la banque {remaining}, écart {difference}"
    adjustment = Transaction(
        account_id=loan.account_id, date=as_of, amount=float(difference), raw_payee="Recalage",
        payee="Recalage", normalized_payee=normalize_payee("Recalage"), memo=memo,
        category_id=interest_id, category_source="loan", loan_part=_check_part("adjustment"))
    session.add(adjustment)
    session.flush()
    return adjustment.id


# A bank schedule is never recomputed: a recalibration gap above this amount is refused.
BANK_RECALIBRATION_LIMIT = Decimal("1")


@french_number_errors
def recalibrate(session: Session, loan_id: int, as_of: date, remaining: Decimal,
                today: date | None = None) -> dict:
    """Align the loan on the bank's remaining capital at ``as_of``. Commits.

    The balance of the credit account (operations dated up to ``as_of``) is compared with
    ``-remaining``; a gap is written as an "adjustment" operation (interest category, payee
    "Recalage") and ``difference`` is its amount (0 and no operation when there is none). On a
    computed schedule the installments after ``as_of`` are rebuilt from ``remaining`` with the
    same installment, so the loan ends earlier when the capital runs out sooner; the
    recalibration is stored on the loan (``recalibrated_on``, ``recalibrated_capital``) so a
    later edit of the terms re-applies it, and ``term_months`` stays the contract term. A bank
    schedule is never recomputed: a gap above one euro is refused (ValidationError; apart from the
    idempotent sync of the generated operations, nothing is written), a smaller one is only written as the adjustment. A date after ``today`` is
    refused (the bank cannot know a future balance), and so is a date before the opening of
    the credit account (there is no balance to compare yet). The last figure entered wins: a
    "Recalage" dated after ``as_of`` is removed, otherwise the same gap would be corrected
    twice (the schedule after ``as_of`` no longer knows the later figure). Returns ``{"difference": Decimal,
    "adjustment_id": int | None, "installments_recomputed": int}``.

    The generated operations are brought up to date first: compared with stale ones, the
    balance would miss the interest of the last installments and the adjustment would count
    it a second time once they are generated.
    """
    today = today or date.today()
    loan = get_loan(session, loan_id)
    if remaining < 0:
        _refuse("Le capital restant dû ne peut pas être négatif.")
    if as_of > today:
        _refuse("La date du recalage ne peut pas être dans le futur.")
    account = session.get(Account, loan.account_id)
    if as_of < account.opening_date:
        _refuse(f"La date du recalage est avant l'ouverture du compte Crédit, le "
                f"{account.opening_date.strftime('%d/%m/%Y')}.")
    sync_loan(session, loan, today)
    tail: list[Installment] | None = None
    kept_count = 0
    if loan.schedule_source == "calcul":
        kept_count = sum(1 for row in _installments(session, loan) if row.due_date <= as_of)
        try:
            tail = _recalibrated_tail(loan.nominal_rate, loan.first_due_date, loan.term_months, loan.installment,
                                      loan.insurance_monthly, kept_count, remaining)
        except ScheduleError as error:
            raise ValidationError(str(error), str(error)) from error
    total = session.exec(select(func.sum(Transaction.amount)).where(
        Transaction.account_id == loan.account_id, Transaction.date <= as_of)).one()
    current = _money(account.opening_balance + (total or 0.0))
    difference = _round(-remaining - current)
    if loan.schedule_source == "banque" and abs(difference) > BANK_RECALIBRATION_LIMIT:
        _refuse(f"L'écart avec le tableau de la banque est de {difference} € : au-delà d'un euro, "
                "importez le nouveau tableau d'amortissement plutôt que de recaler.")
    for later in session.exec(select(Transaction).where(
            Transaction.account_id == loan.account_id, Transaction.loan_part == "adjustment",
            Transaction.date > as_of)).all():
        session.delete(later)
    adjustment_id = write_adjustment(session, loan, as_of, difference, remaining)
    recomputed = 0
    if tail is not None:
        _store_schedule(session, loan, tail, from_number=kept_count + 1)
        loan.recalibrated_on, loan.recalibrated_capital = as_of, remaining
        session.add(loan)
        recomputed = len(tail)
    session.commit()
    session.refresh(loan)
    sync_loan(session, loan, today)
    return {"difference": difference, "adjustment_id": adjustment_id, "installments_recomputed": recomputed}


def _wanted_operations(loan: Loan, rows: list[LoanInstallment], today: date) -> dict:
    """The operations the schedule calls for: {(installment id, part): (date, amount, payee)}.

    Only installments due by ``today`` and after the start date count; a zero interest or a
    zero insurance produces nothing.
    """
    wanted = {}
    total = len(rows)
    for row in rows:
        if row.due_date > today or (loan.start_date is not None and row.due_date <= loan.start_date):
            continue
        label = f"Échéance {row.number}/{total}"
        if row.interest != 0:
            wanted[(row.id, _check_part("interest"))] = (row.due_date, float(-row.interest), f"{label} - intérêts")
        if row.insurance > 0:
            wanted[(row.id, _check_part("insurance"))] = (row.due_date, float(-row.insurance), f"{label} - assurance")
    return wanted


def sync_loan(session: Session, loan: Loan, today: date | None = None) -> None:
    """Make the generated operations of a loan match its schedule. Commits.

    Creates the missing operations, corrects the ones whose date, amount, label or category
    differ (a hand edit), and deletes the ones whose installment is gone or not yet due, plus
    duplicates. "adjustment" operations are never touched. Running it twice changes nothing.
    Holds ``_SYNC_LOCK``: the caller must have no uncommitted write, or the holder of the lock
    could be waiting for the database that this caller keeps.
    """
    with _SYNC_LOCK:
        _sync_loan(session, loan, today)


def _sync_loan(session: Session, loan: Loan, today: date | None) -> None:
    """Body of ``sync_loan``, run under ``_SYNC_LOCK``."""
    today = today or date.today()
    interest_id, insurance_id = ensure_loan_categories(session)
    categories = {"interest": interest_id, "insurance": insurance_id}
    wanted = _wanted_operations(loan, _installments(session, loan), today)
    existing = session.exec(select(Transaction).where(
        Transaction.account_id == loan.account_id, Transaction.loan_part.in_(("interest", "insurance"))
    ).order_by(Transaction.id)).all()
    seen = set()
    for operation in existing:
        key = (operation.loan_installment_id, operation.loan_part)
        if key not in wanted or key in seen:
            session.delete(operation)
            continue
        seen.add(key)
        when, amount, payee = wanted[key]
        category = categories[operation.loan_part]
        if (operation.date, operation.amount, operation.payee, operation.category_id) != (when, amount, payee, category):
            operation.date, operation.amount = when, amount
            operation.raw_payee = operation.payee = payee
            operation.normalized_payee = normalize_payee(payee)
            operation.category_id, operation.category_source = category, "loan"
            session.add(operation)
    for (installment_id, part), (when, amount, payee) in wanted.items():
        if (installment_id, part) not in seen:
            session.add(Transaction(
                account_id=loan.account_id, date=when, amount=amount, raw_payee=payee, payee=payee,
                normalized_payee=normalize_payee(payee), category_id=categories[part],
                category_source="loan", loan_part=part, loan_installment_id=installment_id))
    _sync_held(session, loan)
    session.commit()


# End of the label of a held installment, by loan_part.
_HELD_LABELS = {
    "outside": "payée ailleurs (compte absent de NovaCompte)",
    "unfound": "relevé manquant, prélèvement à retrouver",
}


def _held_values(row: LoanInstallment, total: int, part: str) -> tuple[date, float, str]:
    """(date, amount, payee) of the operation holding an installment: the whole installment, insurance included."""
    return row.due_date, float(row.payment + row.insurance), f"Échéance {row.number}/{total} - {_HELD_LABELS[part]}"


def _held(session: Session, loan: Loan) -> list[Transaction]:
    """The operations of a loan that hold an installment without bank operation (HELD_LOAN_PARTS)."""
    return list(session.exec(select(Transaction).where(
        Transaction.account_id == loan.account_id, Transaction.loan_part.in_(HELD_LOAN_PARTS))).all())


def _sync_held(session: Session, loan: Loan) -> None:
    """Put the held installments of a loan back on their date, amount and label. Does not commit.

    One without installment (its number left the schedule) is kept as it is: it was declared
    by the user, the balance check shows the gap.
    """
    rows = {row.id: row for row in _installments(session, loan)}
    for operation in _held(session, loan):
        row = rows.get(operation.loan_installment_id)
        if row is None:
            continue
        when, amount, payee = _held_values(row, len(rows), operation.loan_part)
        if (operation.date, operation.amount, operation.payee) != (when, amount, payee):
            operation.date, operation.amount = when, amount
            operation.raw_payee = operation.payee = payee
            operation.normalized_payee = normalize_payee(payee)
            session.add(operation)


def _hold(session: Session, loan: Loan, installment_number: int, part: str) -> Transaction:
    """Write the operation that holds an installment without bank operation. Does not commit.

    On the credit account, positive, of the whole installment (insurance included), tied to its
    installment and without category: the debt goes down as with a payment, no bank account
    moves, and reports leave it out. Raises ValidationError when the installment is not tracked
    or already held.
    """
    rows = _installments(session, loan)
    row = next((r for r in _tracked(loan, rows) if r.number == installment_number), None)
    if row is None:
        _refuse(f"L'échéance {installment_number} n'existe pas ou n'est pas suivie par ce crédit.")
    if any(operation.loan_installment_id == row.id for operation in _held(session, loan)):
        _refuse(f"L'échéance {installment_number} est déjà déclarée payée ailleurs ou sans relevé.")
    when, amount, payee = _held_values(row, len(rows), part)
    operation = Transaction(
        account_id=loan.account_id, date=when, amount=amount, raw_payee=payee, payee=payee,
        normalized_payee=normalize_payee(payee), category_source="loan", loan_part=_check_part(part),
        loan_installment_id=row.id)
    session.add(operation)
    session.flush()
    return operation


def declare_outside(session: Session, loan: Loan, installment_number: int) -> Transaction:
    """Record that an installment was paid from an account NovaCompte does not know (see ``_hold``)."""
    return _hold(session, loan, installment_number, "outside")


def declare_unfound(session: Session, loan: Loan, installment_number: int) -> Transaction:
    """Record that the statement of an installment is missing (see ``_hold``).

    Nothing proves the payment: the sheet never calls the installment paid, and the search
    keeps looking for its bank operation, which then replaces this one.
    """
    return _hold(session, loan, installment_number, "unfound")


def _capital_left(loan: Loan, due: list[LoanInstallment], today: date) -> Decimal | None:
    """Capital left at ``today`` according to the last thing known: a recalibration or an installment.

    The bank's figure of a recalibration holds from its date until the next installment falls
    due (for ever after a total early repayment, no installment following it). Reading the last
    installment only showed the old capital and reported a balance gap right after the user had
    aligned the loan. None when neither exists (the caller takes the starting figure).
    """
    last = due[-1] if due else None
    if (loan.recalibrated_on is not None and loan.recalibrated_capital is not None
            and loan.recalibrated_on <= today and (last is None or loan.recalibrated_on >= last.due_date)):
        return loan.recalibrated_capital
    return last.remaining if last is not None else None


def loan_status(session: Session, loan: Loan, today: date | None = None) -> dict:
    """Computed state of a loan at ``today`` (see the keys below).

    "Tracked" installments are those after the start date. ``remaining`` is the capital left
    after the last installment due, or the figure of a later recalibration (see
    ``_capital_left``; the starting balance when neither exists). ``paid_ratio``
    is the share of the principal repaid, on the principal even for a loan followed midway
    (the screen says "du capital"), and 0 for a zero principal rather than a division error.
    ``checks`` comes from ``loan_checks``. ``installment_gap`` is the entered installment minus
    the one computed on the contract term, so a rounding difference shows up. ``elsewhere`` and
    ``unfound`` are the numbers of the installments declared paid elsewhere and of those whose
    statement is missing: neither is an error, but the second ones still have to be found.
    """
    today = today or date.today()
    numbers = {row.id: row.number for row in _installments(session, loan)}
    held = {part: sorted(numbers[op.loan_installment_id] for op in _held(session, loan)
                         if op.loan_part == part and op.loan_installment_id in numbers) for part in HELD_LOAN_PARTS}
    tracked = [row for row in _installments(session, loan)
               if loan.start_date is None or row.due_date > loan.start_date]
    due = [row for row in tracked if row.due_date <= today]
    upcoming = [row for row in tracked if row.due_date > today]
    basis = loan.start_balance if loan.start_balance is not None else loan.principal
    known = _capital_left(loan, due, today)
    remaining = basis if known is None else known
    computed = monthly_payment(loan.principal, loan.nominal_rate, loan.term_months)
    next_row = upcoming[0] if upcoming else None
    interest_paid = sum((row.interest for row in due), Decimal("0"))
    interest_remaining = sum((row.interest for row in upcoming), Decimal("0"))
    insurance_all = sum((row.insurance for row in tracked), Decimal("0"))
    return {
        "loan_id": loan.id,
        "account_id": loan.account_id,
        "name": session.get(Account, loan.account_id).name,
        "kind": loan.kind,
        "share": loan.share,
        "remaining": remaining,
        "remaining_share": _round(remaining * loan.share),
        "principal": loan.principal,
        "paid_ratio": Decimal("0") if loan.principal <= 0 else (Decimal("1") - remaining / loan.principal).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP),
        "interest_paid": interest_paid,
        "interest_remaining": interest_remaining,
        "insurance_paid": sum((row.insurance for row in due), Decimal("0")),
        "total_cost": interest_paid + interest_remaining + insurance_all,
        "end_date": tracked[-1].due_date if tracked else None,
        "next_installment": None if next_row is None else {
            "number": next_row.number, "due_date": next_row.due_date,
            "amount": next_row.payment + next_row.insurance},
        "installment_gap": loan.installment - computed,
        "checks": loan_checks(session, loan, today),
        "elsewhere": held["outside"],
        "unfound": held["unfound"],
    }


def sync_once_a_day(session: Session, today: date | None = None) -> None:
    """Sync every loan unless the setting says it already ran today. Commits.

    Called by every reader of balances (Summary, Etats net worth, account balances, the MCP
    account list) and of the Credits tab: an installment that fell due since the last visit
    must lower the balance everywhere, not only once the Credits tab is opened. The daily
    stamp keeps it to one query on later reads. Without any loan nothing is written, not even
    the stamp.
    """
    today = today or date.today()
    stamp = session.get(Setting, SYNC_SETTING)
    if stamp is not None and stamp.value == today.isoformat():
        return
    with _SYNC_LOCK:
        # Read again: the read that held the lock may have done the day's work and stamped it.
        stamp = session.get(Setting, SYNC_SETTING, populate_existing=True)
        if stamp is not None and stamp.value == today.isoformat():
            return
        loans = session.exec(select(Loan)).all()
        if not loans:
            return
        for loan in loans:
            sync_loan(session, loan, today)
        if stamp is None:
            stamp = Setting(key=SYNC_SETTING, value=today.isoformat())
        stamp.value = today.isoformat()
        session.add(stamp)
        session.commit()


def list_loans_status(session: Session, today: date | None = None) -> list[dict]:
    """Status of every loan, after the once-a-day synchronisation."""
    today = today or date.today()
    sync_once_a_day(session, today)
    return [loan_status(session, loan, today) for loan in session.exec(select(Loan).order_by(Loan.id)).all()]


def loan_detail(session: Session, loan_id: int, today: date | None = None) -> dict:
    """One loan with its status and schedule, after the once-a-day synchronisation."""
    today = today or date.today()
    loan = get_loan(session, loan_id)
    sync_once_a_day(session, today)
    return {"loan": loan, "status": loan_status(session, loan, today),
            "installments": _installments(session, loan)}


def _release_payment(session: Session, mirror: Transaction) -> None:
    """Free a payment linked to the credit account and delete its mirror operation.

    ``mirror`` is the operation on the credit account; its partner (the user's bank
    operation) goes back to being an ordinary operation. Does not commit, so a caller can
    group it with other writes; shared with the payment unlinking.
    """
    transfer_matcher._free(session, mirror)
    session.delete(mirror)


# ---- Payments: matching, candidates, linking, checks ----

# A payment is paired with the closest due installment within this many days.
MATCH_WINDOW_DAYS = 20
# A candidate debit may differ from the expected amount by this share and sits within this many days.
CANDIDATE_AMOUNT_TOLERANCE = Decimal("0.01")
CANDIDATE_DAYS = 7
# Checks: an amount gap above one cent, a date gap above this many days.
CHECK_AMOUNT_TOLERANCE = Decimal("0.01")
CHECK_DAYS = 7


def _money(value: float) -> Decimal:
    """A float amount of an operation as a Decimal rounded to the cent."""
    return _round(Decimal(str(value)))


def _tracked(loan: Loan, rows: list[LoanInstallment]) -> list[LoanInstallment]:
    """Installments after the start point (all of them when the loan is tracked from the origin)."""
    return [row for row in rows if loan.start_date is None or row.due_date > loan.start_date]


def _payments(session: Session, loan: Loan) -> list[Transaction]:
    """Payments seen on the credit account, by date then id.

    The positive transfers (counterparts of bank payments) and the installments held
    without bank operation (HELD_LOAN_PARTS: paid elsewhere, statement missing).
    """
    return list(session.exec(select(Transaction).where(
        Transaction.account_id == loan.account_id, Transaction.amount > 0,
        or_(Transaction.is_transfer == True, Transaction.loan_part.in_(HELD_LOAN_PARTS)),  # noqa: E712
    ).order_by(Transaction.date, Transaction.id)).all())


def _match_payments(session: Session, loan: Loan, today: date) -> tuple[list[LoanInstallment], dict]:
    """Pair the payments with the due installments; returns (due installments, {installment id: payment}).

    A payment whose counterpart carries its installment (``loan_installment_id``, an explicit
    link) is paired with it first, whatever the date gap; it is never paired by date. Then, in
    date order, each other payment takes the closest installment not yet paired (the earlier one
    on a tie) within MATCH_WINDOW_DAYS, so one late payment does not steal the next month's.
    A payment with no installment in range simply stays unmatched.
    """
    due = [row for row in _tracked(loan, _installments(session, loan)) if row.due_date <= today]
    due_ids = {row.id for row in due}
    paired: dict[int, Transaction] = {}
    payments = _payments(session, loan)
    for payment in payments:
        if payment.loan_installment_id in due_ids and payment.loan_installment_id not in paired:
            paired[payment.loan_installment_id] = payment
    for payment in payments:
        if payment.loan_installment_id is not None:
            continue
        free = [row for row in due if row.id not in paired
                and abs((payment.date - row.due_date).days) <= MATCH_WINDOW_DAYS]
        if free:
            best = min(free, key=lambda row: (abs((payment.date - row.due_date).days), row.number))
            paired[best.id] = payment
    return due, paired


def _waits_for_loan(operation: Transaction, account: Account) -> bool:
    """True for a pending transfer (no partner yet) whose target is the credit account ``account``.

    Before the credit target always got its mirror, a transfer rule or the import preview left
    such debits waiting for a counterpart that never comes (the credit account is never
    imported). They are the loan's payments: linking them creates the missing mirror. A credit
    or a debit dated before the credit account's opening is never a payment (see
    ``transfer_matcher._pays_into_credit``).
    """
    if not operation.is_transfer or operation.linked_transaction_id is not None:
        return False
    if operation.amount >= 0 or (account.opening_date is not None and operation.date < account.opening_date):
        return False
    if operation.transfer_target_account_id is not None:
        return operation.transfer_target_account_id == account.id
    return operation.transfer_target_name is not None and operation.transfer_target_name == account.name


def payment_candidates(session: Session, loan_id: int, today: date | None = None) -> list[dict]:
    """For each due installment without a payment, the bank debits that could be it.

    A candidate sits on the paying account (every non-credit account when none is set), is an
    ordinary debit (not a transfer, not split) or a transfer still waiting for this loan's
    credit account (see ``_waits_for_loan``), differs from the installment plus insurance by at
    most 1 % and is dated within 7 days of the due date. Installments up to the start point
    are never listed. Each item has ``installment_number``, ``due_date``, ``expected`` and
    ``candidates`` (``transaction_id``, ``account_id``, ``date``, ``amount``, ``payee``). The
    generated operations are brought up to date first, like every read of the Credits tab.

    The debits are read once, limited to the dates the unpaid installments can reach, and each
    amount is converted to a Decimal once: a big account holds thousands of debits and the
    installments are many.
    """
    today = today or date.today()
    loan = get_loan(session, loan_id)
    sync_loan(session, loan, today)
    credit = session.get(Account, loan.account_id)
    due, paired = _match_payments(session, loan, today)
    unpaid = [row for row in due if row.id not in paired]
    debits: list[tuple[Transaction, Decimal]] = []
    if unpaid:
        window = timedelta(days=CANDIDATE_DAYS)
        query = select(Transaction).join(Account, Account.id == Transaction.account_id).where(
            Account.type != "credit", Transaction.is_split == False,  # noqa: E712
            Transaction.amount < 0,
            Transaction.date >= unpaid[0].due_date - window, Transaction.date <= unpaid[-1].due_date + window)
        if loan.paying_account_id is not None:
            query = query.where(Transaction.account_id == loan.paying_account_id)
        debits = [(t, -_money(t.amount)) for t in session.exec(query.order_by(Transaction.date, Transaction.id)).all()
                  if not t.is_transfer or _waits_for_loan(t, credit)]
    result = []
    for row in unpaid:
        expected = row.payment + row.insurance
        found = [t for t, paid in debits
                 if abs((t.date - row.due_date).days) <= CANDIDATE_DAYS
                 and abs(paid - expected) <= expected * CANDIDATE_AMOUNT_TOLERANCE]
        found.sort(key=lambda t: (abs((t.date - row.due_date).days), t.id))
        result.append({
            "installment_number": row.number, "due_date": row.due_date, "expected": expected,
            "candidates": [{"transaction_id": t.id, "account_id": t.account_id, "date": t.date,
                            "amount": t.amount, "payee": t.payee} for t in found]})
    return result


def _refuse(message: str) -> None:
    """Raise a ValidationError whose French message is also the log message."""
    raise ValidationError(message, message)


def _check_linkable(session: Session, loan: Loan, operation: Transaction) -> None:
    """Raise when ``operation`` cannot become a payment of ``loan`` (nothing is written).

    A transfer still waiting for this loan's credit account is accepted: linking it creates the
    mirror it never got (see ``_waits_for_loan``).
    """
    label = f"L'opération du {operation.date.strftime('%d/%m/%Y')} ({operation.payee})"
    account = session.get(Account, operation.account_id)
    if account.type == "credit":
        _refuse(f"{label} appartient déjà à un compte Crédit.")
    if operation.is_transfer and not _waits_for_loan(operation, session.get(Account, loan.account_id)):
        partner = session.get(Transaction, operation.linked_transaction_id) if operation.linked_transaction_id else None
        if partner is not None and session.exec(select(Loan).where(Loan.account_id == partner.account_id)).first():
            _refuse(f"{label} est déjà rattachée à un crédit.")
        _refuse(f"{label} est déjà un virement.")
    if operation.is_split:
        _refuse(f"{label} est ventilée : elle ne peut pas devenir un virement.")
    if operation.amount >= 0:
        _refuse(f"{label} n'est pas un débit.")


def take_link_backup(account: Account) -> str | None:
    """Named backup "avant rattachement credit <name>" of the database, taken before linking payments.

    Returns the backup's file name, or None when there is no database file (tests, first start).
    """
    if database.DB_PATH is None or not database.DB_PATH.exists():
        return None
    label = backup_service.clean_label(f"avant rattachement credit {account.name}")
    return backup_service.create_backup(database.DB_PATH, database.BACKUPS_DIR, label).name


def link_payments(session: Session, loan_id: int, transaction_ids: list[int], backup: bool = True,
                  installments: dict[int, int] | None = None) -> dict:
    """Turn bank debits into transfers to the credit account of a loan.

    One commit for the whole list: a failure on the way leaves none of them linked.

    The whole list is validated first (NotFoundError for an unknown operation, ValidationError
    for a transfer, a split operation, an operation of a credit account or one already linked
    to a loan), so a refusal writes nothing, not even the backup. A transfer still waiting for
    this loan's credit account is not refused: it is one of its payments left without mirror.
    Then, when ``backup`` is true and the database file exists, a named backup "avant
    rattachement credit <name>" is taken; each debit becomes a transfer with its counterpart
    created on the credit account. Returns
    ``{"linked": count, "backup": file name or None}``.

    The generated operations are brought up to date once the list is accepted, before the
    backup (a refusal still writes nothing), and again after the linking.

    ``installments`` maps a transaction id to the number of the installment it pays: its
    counterpart then carries that installment (``loan_installment_id``) and is paired with it
    whatever the date gap (see ``_match_payments``). The number must be a tracked installment
    of the loan, else the whole list is refused.
    """
    loan = get_loan(session, loan_id)
    tracked = {row.number: row.id for row in _tracked(loan, _installments(session, loan))}
    for number in (installments or {}).values():
        if number not in tracked:
            _refuse(f"L'échéance {number} n'existe pas ou n'est pas suivie par ce crédit.")
    account = session.get(Account, loan.account_id)
    if account.is_closed:
        _refuse(f"Le crédit \"{account.name}\" est clos : aucun prélèvement ne peut lui être rattaché.")
    operations = []
    for transaction_id in dict.fromkeys(transaction_ids):
        operation = session.get(Transaction, transaction_id)
        if operation is None:
            raise NotFoundError("Transaction not found", "Opération introuvable")
        _check_linkable(session, loan, operation)
        operations.append(operation)
    if operations:
        sync_loan(session, loan)
    backup_name = take_link_backup(account) if operations and backup else None
    for operation in operations:
        # Kept so that unlinking gives the category back (assign_transfer clears it).
        operation.category_before_link = operation.category_id
        session.add(operation)
        transfer_matcher.assign_transfer(session, operation.id, loan.account_id, create_mirror=True, commit=False)
        number = (installments or {}).get(operation.id)
        if number is not None:
            mirror = session.get(Transaction, operation.linked_transaction_id)
            mirror.loan_installment_id = tracked[number]
            session.add(mirror)
    session.commit()
    sync_loan(session, loan)
    return {"linked": len(operations), "backup": backup_name}


def unlink_payment(session: Session, loan_id: int, transaction_id: int) -> None:
    """Undo the linking of a payment: delete its counterpart and free the bank debit. Commits.

    The bank debit gets back the category it had when it was linked (``category_before_link``);
    a payment linked before that column existed stays without category.

    ``transaction_id`` is either the bank operation or its counterpart on the credit account, or
    an installment held without bank operation (HELD_LOAN_PARTS), which is then deleted.
    Raises NotFoundError for an unknown operation and ValidationError when it is not a
    payment linked to this loan.
    """
    loan = get_loan(session, loan_id)
    operation = session.get(Transaction, transaction_id)
    if operation is None:
        raise NotFoundError("Transaction not found", "Opération introuvable")
    if operation.loan_part in HELD_LOAN_PARTS and operation.account_id == loan.account_id:
        session.delete(operation)
        session.commit()
        return
    mirror = None
    if operation.is_transfer and operation.account_id == loan.account_id:
        mirror = operation
    elif operation.is_transfer and operation.linked_transaction_id is not None:
        partner = session.get(Transaction, operation.linked_transaction_id)
        if partner is not None and partner.account_id == loan.account_id:
            mirror = partner
    if mirror is None:
        _refuse("Cette opération n'est pas un prélèvement rattaché à ce crédit.")
    bank = session.get(Transaction, mirror.linked_transaction_id) if mirror.linked_transaction_id else None
    _release_payment(session, mirror)
    if bank is not None and bank.category_before_link is not None:
        bank.category_id, bank.category_source = bank.category_before_link, "manual"
        bank.category_before_link = None
        session.add(bank)
    session.commit()


def _accepted_gap(session: Session, loan: Loan, today: date) -> Decimal:
    """Total of the "Recalage" operations of a bank-schedule loan, when small enough to be accepted.

    0 on a computed schedule (rebuilt from the recalibrated figure, so nothing to forgive) and
    above ``BANK_RECALIBRATION_LIMIT``: a large total is a real gap and stays reported.
    """
    if loan.schedule_source != "banque":
        return Decimal("0")
    total = session.exec(select(func.sum(Transaction.amount)).where(
        Transaction.account_id == loan.account_id, Transaction.loan_part == "adjustment",
        Transaction.date <= today)).one()
    gap = _money(total or 0.0)
    return gap if abs(gap) <= BANK_RECALIBRATION_LIMIT else Decimal("0")


def loan_checks(session: Session, loan: Loan, today: date | None = None) -> list[dict]:
    """Gaps between the schedule and the linked payments, computed on read and never stored.

    Kinds: ``missing`` (due installment without payment), ``amount`` (payment differing from
    installment plus insurance by more than one cent), ``date`` (payment more than 7 days from
    its due date) and ``balance`` (credit account balance as of today against the capital left
    after the last due installment, tolerance one cent). Each item has ``kind``,
    ``installment_number``, ``due_date``, ``expected``, ``actual`` and ``transaction_id`` (the
    bank operation of the payment, None when there is none). Sorted by installment then kind.
    A recalibration dated after the last due installment replaces its capital in ``balance``.
    On a bank schedule, which is never recomputed, the small gap accepted by a recalibration
    stays on the account for good: it is not reported again (see ``_accepted_gap``).
    """
    today = today or date.today()
    due, paired = _match_payments(session, loan, today)
    checks = []
    for row in due:
        expected = row.payment + row.insurance
        payment = paired.get(row.id)
        if payment is None:
            checks.append({"kind": "missing", "installment_number": row.number, "due_date": row.due_date,
                           "expected": expected, "actual": None, "transaction_id": None})
            continue
        shown = payment.linked_transaction_id or payment.id
        actual = _money(payment.amount)
        if abs(actual - expected) > CHECK_AMOUNT_TOLERANCE:
            checks.append({"kind": "amount", "installment_number": row.number, "due_date": row.due_date,
                           "expected": expected, "actual": actual, "transaction_id": shown})
        # An explicit link was accepted by the user with its date gap: no date check for it.
        if payment.loan_installment_id is None and abs((payment.date - row.due_date).days) > CHECK_DAYS:
            checks.append({"kind": "date", "installment_number": row.number, "due_date": row.due_date,
                           "expected": row.due_date, "actual": payment.date, "transaction_id": shown})
    if due:
        last = due[-1]
        account = session.get(Account, loan.account_id)
        total = session.exec(select(func.sum(Transaction.amount)).where(
            Transaction.account_id == loan.account_id, Transaction.date <= today)).one()
        actual = _money(account.opening_balance + (total or 0.0))
        capital = _capital_left(loan, due, today)
        if abs(actual - _accepted_gap(session, loan, today) + capital) > CHECK_AMOUNT_TOLERANCE:
            checks.append({"kind": "balance", "installment_number": last.number, "due_date": last.due_date,
                           "expected": -capital, "actual": actual, "transaction_id": None})
    order = {"missing": 0, "amount": 1, "date": 2, "balance": 3}
    return sorted(checks, key=lambda c: (c["installment_number"], order[c["kind"]]))


def delete_loan(session: Session, loan_id: int) -> None:
    """Delete a loan, its schedule, its generated operations and its credit account.

    Refuses first (ConflictError, nothing written) when something else still uses the
    account: a rule, an import batch or securities. Linked payments are then released (the
    bank side stays, as an ordinary operation), as are pending transfers waiting for the
    account, and everything goes in one commit so a failure cannot leave an orphan account.
    """
    loan = get_loan(session, loan_id)
    account_id = loan.account_id
    account = session.get(Account, account_id)
    uses = accounts_service._account_uses(session, account_id, loan_account=True)
    if uses:
        detail = (f"Le crédit \"{account.name}\" ne peut pas être supprimé : son compte a encore "
                  f"{', '.join(uses)}.")
        raise ConflictError(detail, detail)
    for mirror in session.exec(select(Transaction).where(
            Transaction.account_id == account_id, Transaction.is_transfer == True)).all():  # noqa: E712
        _release_payment(session, mirror)
    for waiting in session.exec(select(Transaction).where(
            Transaction.transfer_target_account_id == account_id)).all():
        transfer_matcher._free(session, waiting)
    session.flush()
    # With their parts, proposals and dismissed pairs, as any other deletion. Imported here:
    # only this function needs the transactions service.
    from backend.services.transactions_service import delete_transaction_rows

    delete_transaction_rows(
        session, list(session.exec(select(Transaction).where(Transaction.account_id == account_id)).all()))
    for row in _installments(session, loan):
        session.delete(row)
    session.delete(loan)
    accounts_service.release_account_references(session, account_id)
    session.delete(account)
    session.commit()


def share_by_account(session: Session) -> dict[int, float]:
    """Return ``{account_id: share}`` for the loans whose share is not 1.

    The share only weighs on net-worth figures (Summary, Etats net worth): the credit
    account itself keeps the full remaining capital, so a caller multiplies the account's
    balance by this factor where it adds balances up. Loans at full share are left out so
    callers can skip them without any arithmetic.
    """
    return {loan.account_id: float(loan.share)
            for loan in session.exec(select(Loan)).all() if loan.share != 1}
