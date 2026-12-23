"""Searching the payments of a loan, past included (I-254).

A loan created midway is tracked from its start date only: the installments paid before stay
ordinary bank operations, often filed in a transfer category, and reports miss them. This
module moves the start of a loan back so that those installments become tracked, reviews
the bank operations that could pay each installment (before and since the start) and applies
what the user validated. It builds on loans_service (payments, linking, generated operations).
"""


from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlmodel import Session, func, select

from backend.models import HELD_LOAN_PARTS, Account, Category, Loan, LoanInstallment, Transaction
from backend.services.dedup import payee_similarity, significant_words
from backend.services.loan_schedule import add_months
from backend.services.loans_service import (
    BANK_RECALIBRATION_LIMIT, CHECK_AMOUNT_TOLERANCE, _check_linkable, _installments, _match_payments, _money,
    _refuse, _round, _tracked, _waits_for_loan, declare_outside, declare_unfound, get_loan, link_payments, sync_loan,
    take_link_backup, write_adjustment,
)
from backend.services.errors import NotFoundError
from backend.services.suggestions_service import category_path


def move_start(session: Session, loan: Loan, first_number: int) -> None:
    """Make installment ``first_number`` the first tracked one, earlier than now. Does not commit.

    The start date becomes the due date of the installment before it (the loan is tracked from
    its origin when ``first_number`` is 1) and the credit account opens there with the capital
    left after that installment. The stored schedule is not touched. At the former start date,
    the gap between the schedule's capital left and the bank's figure given at creation is
    written as a "Recalage" operation, and that figure becomes the stored recalibration unless a
    later one exists: a later rebuild of the terms then keeps the installments that followed it.
    On a bank schedule a gap above one euro is refused (the table is the reference).
    ValidationError when the installment does not exist or is not before the first tracked one.
    The caller commits and runs ``sync_loan``, which generates the interest and insurance of the
    installments now tracked (kept out of here so that a whole validation commits at once).
    """
    rows = _installments(session, loan)
    tracked = _tracked(loan, rows)
    current_first = tracked[0].number if tracked else None
    if loan.start_date is None or current_first is None or not 1 <= first_number < current_first:
        _refuse("La nouvelle date de départ doit être avant le début actuel du suivi, sur une échéance du tableau.")
    by_number = {row.number: row for row in rows}
    old_start, old_balance = loan.start_date, loan.start_balance
    before_old = by_number.get(current_first - 1)
    scheduled = before_old.remaining if before_old is not None else None
    if scheduled is None:
        _refuse("Le tableau d'amortissement ne remonte pas avant le début actuel du suivi.")
    difference = _round(scheduled - old_balance)
    if loan.schedule_source == "banque" and abs(difference) > BANK_RECALIBRATION_LIMIT:
        _refuse(f"L'écart avec le tableau de la banque est de {difference} € à l'ancienne date de départ : "
                "reprenez le tableau d'amortissement complet de la banque.")

    account = session.get(Account, loan.account_id)
    if first_number == 1:
        first = by_number[1]
        if loan.schedule_source == "banque":
            loan.principal = first.principal + first.remaining
        loan.start_date = loan.start_balance = None
        account.opening_balance = float(-loan.principal)
        account.opening_date = add_months(first.due_date, -1, first.due_date.day)
    else:
        previous = by_number[first_number - 1]
        loan.start_date, loan.start_balance = previous.due_date, previous.remaining
        account.opening_balance, account.opening_date = float(-previous.remaining), previous.due_date
    write_adjustment(session, loan, old_start, difference, old_balance)
    if loan.schedule_source == "calcul" and (loan.recalibrated_on is None or loan.recalibrated_on < old_start):
        loan.recalibrated_on, loan.recalibrated_capital = old_start, old_balance
    session.add(loan)
    session.add(account)
    session.flush()


# ---- Review: what could pay each installment ----

# Found: the amount (installment plus insurance) to the cent, as the checks want it
# (CHECK_AMOUNT_TOLERANCE), the date within 7 days and the label of the loan. A wider amount
# let any purchase of about the same price in.
FOUND_DAYS = 7
# Doubtful: shown, never ticked by default.
DOUBTFUL_AMOUNT = Decimal("0.10")
DOUBTFUL_DAYS = 20
# A label paying the exact amount of this many installments is a label of the loan.
LABEL_MIN = 3
# Share of the words of the shorter label found in the other one for two labels to be the same.
LABEL_SCORE = 0.75
# A regular shift: at least this many installments in a row, late or early by the same days (give or take).
SHIFT_MIN = 3
SHIFT_SLACK = 2


def _history_start(session: Session) -> Optional[date]:
    """Date of the oldest operation of a non-credit account, None when there is none."""
    return session.exec(select(func.min(Transaction.date)).join(Account, Account.id == Transaction.account_id)
                        .where(Account.type != "credit")).one()


def _debits(session: Session, credit: Account, start: date, end: date, account_ids: Optional[set[int]] = None) -> list[Transaction]:
    """Bank debits dated in [start, end] that could still pay ``credit``, by date then id.

    Non-credit accounts only, whatever the paying account of the loan (it may have changed);
    not split; not a transfer, except one still waiting for this credit account.
    """
    query = select(Transaction).join(Account, Account.id == Transaction.account_id).where(
        Account.type != "credit", Transaction.is_split == False,  # noqa: E712
        Transaction.amount < 0, Transaction.date >= start, Transaction.date <= end)
    return [t for t in session.exec(query.order_by(Transaction.date, Transaction.id)).all()
            if not t.is_transfer or _waits_for_loan(t, credit)]


def _candidate(operation: Transaction, categories: dict[int, Category], reasons: list[str]) -> dict:
    """What the review shows of a bank operation."""
    category = categories.get(operation.category_id) if operation.category_id is not None else None
    return {"transaction_id": operation.id, "account_id": operation.account_id, "date": operation.date,
            "amount": operation.amount, "payee": operation.payee,
            "category_path": category_path(category, categories) if category else None, "reasons": reasons}


def _exact(row: LoanInstallment, operation: Transaction) -> bool:
    """Whether an operation has the amount of an installment, insurance included, to the cent."""
    return abs(-_money(operation.amount) - (row.payment + row.insurance)) <= CHECK_AMOUNT_TOLERANCE


def _loan_labels(linked: list[Transaction], rows: list[LoanInstallment], debits: list[Transaction]) -> list[str]:
    """Labels known to pay the loan: those of its linked bank operations, and every label that pays
    the exact amount of at least LABEL_MIN open installments (the bank may have changed).

    Labels are compared by their significant words: the numbers banks add (contract, month)
    change from one installment to the next.
    """
    labels = [operation.payee for operation in linked if significant_words(operation.payee)]
    seen: dict[frozenset, tuple[str, set[int]]] = {}
    for row in rows:
        for operation in debits:
            words = frozenset(significant_words(operation.payee))
            if words and _exact(row, operation) and abs((operation.date - row.due_date).days) <= DOUBTFUL_DAYS:
                seen.setdefault(words, (operation.payee, set()))[1].add(row.number)
    return labels + [payee for payee, numbers in seen.values() if len(numbers) >= LABEL_MIN]


def _grade(row: LoanInstallment, operation: Transaction, labels: list[str]) -> Optional[tuple[int, list[str]]]:
    """(0 found or 1 doubtful, reasons) of an operation against an installment, None when it is not offered.

    ``labels`` are the known labels of the loan (``_loan_labels``). Another label is doubtful with
    the exact amount, and not offered with another amount. With no known label yet, only the
    amount and the date count.
    """
    expected = row.payment + row.insurance
    days = abs((operation.date - row.due_date).days)
    if abs(-_money(operation.amount) - expected) > expected * DOUBTFUL_AMOUNT or days > DOUBTFUL_DAYS:
        return None
    exact = _exact(row, operation)
    foreign = bool(labels) and all(payee_similarity(operation.payee, label) < LABEL_SCORE for label in labels)
    if foreign and not exact:
        return None
    reasons = ([] if exact else ["amount"]) + (["date"] if days > FOUND_DAYS else []) + (["payee"] if foreign else [])
    return (1 if reasons else 0), reasons


def _shifts(items: list[dict]) -> list[dict]:
    """Runs of at least SHIFT_MIN installments in a row each with a single candidate, doubtful on its date
    only, all late (or early) by the same number of days within SHIFT_SLACK."""
    runs, current = [], []

    def close():
        if len(current) >= SHIFT_MIN:
            runs.append({"from_number": current[0][0]["installment_number"],
                         "to_number": current[-1][0]["installment_number"], "days": current[0][1],
                         "transaction_ids": [i["candidates"][0]["transaction_id"] for i, _ in current]})

    for entry in items:
        candidates = entry["candidates"]
        offset = None
        if entry["status"] == "doubtful" and len(candidates) == 1 and candidates[0]["reasons"] == ["date"]:
            offset = (candidates[0]["date"] - entry["due_date"]).days
        follows = (offset is not None and current
                   and entry["installment_number"] == current[-1][0]["installment_number"] + 1
                   and abs(offset - current[0][1]) <= SHIFT_SLACK)
        if follows:
            current.append((entry, offset))
            continue
        close()
        current = [(entry, offset)] if offset is not None else []
    close()
    return runs


def review_payments(session: Session, loan_id: int, today: Optional[date] = None) -> dict:
    """What could pay each due installment of a loan, before and since the start of its tracking.

    Read only. Returns ``history_start`` (oldest operation of the non-credit accounts),
    ``start_number`` (first tracked installment), ``past`` (installments before it),
    ``current`` (tracked installments due by ``today``) and ``shifts`` (see ``_shifts``). Each
    item: ``installment_number``, ``due_date``, ``expected`` (installment plus insurance),
    ``status`` (found, doubtful, missing, linked, outside, unfound, before_history), ``candidates``
    (found only when there is one, else the doubtful ones, closest date first), ``linked`` (the bank operation, or the "outside"
    operation, that pays it) and ``postponed_hint`` (nothing at all near a missing installment
    whose neighbours are paid: a postponed installment, or one paid from an untracked account).
    An operation is offered for one installment only: found before doubtful, then the closest
    date, then the lower number. The generated operations are brought up to date first.
    """
    today = today or date.today()
    loan = get_loan(session, loan_id)
    sync_loan(session, loan, today)
    credit = session.get(Account, loan.account_id)
    rows = [row for row in _installments(session, loan) if row.due_date <= today]
    tracked_ids = {row.id for row in _tracked(loan, rows)}
    start_number = min((row.number for row in _tracked(loan, _installments(session, loan))), default=None)
    history_start = _history_start(session)
    _, paired = _match_payments(session, loan, today)
    categories = {c.id: c for c in session.exec(select(Category)).all()}

    items: dict[int, dict] = {}
    open_rows = []
    for row in rows:
        entry = {"installment_number": row.number, "due_date": row.due_date, "expected": row.payment + row.insurance,
                 "status": "missing", "candidates": [], "linked": None, "postponed_hint": False}
        items[row.id] = entry
        payment = paired.get(row.id)
        if payment is not None:
            if payment.loan_part in HELD_LOAN_PARTS:
                entry["status"] = payment.loan_part
                shown = payment
            else:
                entry["status"] = "linked"
                shown = session.get(Transaction, payment.linked_transaction_id) or payment
            entry["linked"] = {"transaction_id": shown.id, "account_id": shown.account_id, "date": shown.date,
                               "amount": shown.amount, "payee": shown.payee}
            # A missing statement may have been imported since: its payment is still looked for.
            if entry["status"] == "unfound":
                open_rows.append(row)
        # The margin keeps a late first payment (the oldest operation known) from hiding its installment.
        elif row.id not in tracked_ids and (
                history_start is None or row.due_date < history_start - timedelta(days=DOUBTFUL_DAYS)):
            entry["status"] = "before_history"
        else:
            open_rows.append(row)

    if open_rows:
        window = timedelta(days=DOUBTFUL_DAYS)
        debits = _debits(session, credit, open_rows[0].due_date - window, open_rows[-1].due_date + window)
        linked = [session.get(Transaction, payment.linked_transaction_id) for payment in paired.values()
                  if payment.linked_transaction_id]
        labels = _loan_labels([operation for operation in linked if operation], open_rows, debits)
        pairs = []
        for row in open_rows:
            for operation in debits:
                graded = _grade(row, operation, labels)
                if graded is not None:
                    pairs.append((graded[0], abs((operation.date - row.due_date).days), row.number, row, operation, graded[1]))
        taken: set[int] = set()
        found: set[int] = set()
        for grade, _, _, row, operation, reasons in sorted(pairs, key=lambda p: p[:3] + (p[4].id,)):
            # A found payment stands alone: a doubtful one beside it would only blur the choice.
            if operation.id in taken or (grade and row.id in found):
                continue
            taken.add(operation.id)
            if grade == 0:
                found.add(row.id)
            items[row.id]["candidates"].append((grade, _candidate(operation, categories, reasons)))
        for row in open_rows:
            entry = items[row.id]
            graded = sorted(entry["candidates"], key=lambda c: (c[0], abs((c[1]["date"] - row.due_date).days), c[1]["transaction_id"]))
            entry["candidates"] = [c for _, c in graded]
            if graded and (graded[0][0] == 0 or entry["status"] != "unfound"):
                entry["status"] = "found" if graded[0][0] == 0 else "doubtful"

    ordered = [items[row.id] for row in rows]
    paid = {"found", "linked", "outside"}
    for index, entry in enumerate(ordered):
        if entry["status"] == "missing" and 0 < index < len(ordered) - 1:
            entry["postponed_hint"] = ordered[index - 1]["status"] in paid and ordered[index + 1]["status"] in paid
    past = [entry for row, entry in zip(rows, ordered) if row.id not in tracked_ids]
    current = [entry for row, entry in zip(rows, ordered) if row.id in tracked_ids]
    return {"history_start": history_start, "start_number": start_number, "past": past, "current": current,
            "shifts": _shifts(ordered)}


def search_payment(session: Session, loan_id: int, installment_number: int, days: int = 45) -> list[dict]:
    """Bank debits of any amount within ``days`` of an installment's due date, closest first.

    For designating by hand the payment of an installment the review did not find. Same
    accounts and exclusions as the review (``_debits``); ``reasons`` tells how far it is.
    """
    loan = get_loan(session, loan_id)
    row = next((r for r in _installments(session, loan) if r.number == installment_number), None)
    if row is None:
        _refuse(f"L'échéance {installment_number} n'existe pas.")
    credit = session.get(Account, loan.account_id)
    window = timedelta(days=days)
    categories = {c.id: c for c in session.exec(select(Category)).all()}
    found = []
    for operation in _debits(session, credit, row.due_date - window, row.due_date + window):
        reasons = ([] if _exact(row, operation) else ["amount"]) + (
            ["date"] if abs((operation.date - row.due_date).days) > FOUND_DAYS else [])
        found.append(_candidate(operation, categories, reasons))
    return sorted(found, key=lambda c: (abs((c["date"] - row.due_date).days), c["transaction_id"]))


# ---- Apply what the user validated ----

def apply_review(session: Session, loan_id: int, links: list[tuple[int, int]], outside: list[int],
                 start_from: Optional[int], backup: bool = True, today: Optional[date] = None,
                 unfound: Optional[list[int]] = None) -> dict:
    """Apply a validated review: move the start back, link the payments, declare the outside ones. Commits.

    ``links`` holds ``(transaction id, installment number)``; ``outside`` the numbers paid from
    an untracked account; ``start_from`` the new first tracked installment (None keeps the
    start). Everything is checked first and a refusal (ValidationError, NotFoundError) writes
    nothing: an operation or an installment used twice, an installment not due, already paid
    or not tracked (before the start, without ``start_from`` reaching it), an operation that
    cannot be linked, and a new start whose installments up to the current one are not all
    linked, outside or unfound. ``unfound`` holds the numbers whose statement is missing; an
    installment in that state may be given again as a link or outside, which replaces it. Then one backup "avant rattachement credit <name>" (when ``backup``),
    the move, the links (explicit, see ``link_payments``) and the held installments. Returns
    ``{"linked", "outside", "unfound", "start_date", "backup"}``.
    """
    today = today or date.today()
    loan = get_loan(session, loan_id)
    account = session.get(Account, loan.account_id)
    if account.is_closed:
        _refuse(f"Le crédit \"{account.name}\" est clos : aucun prélèvement ne peut lui être rattaché.")
    rows = {row.number: row for row in _installments(session, loan)}
    tracked = _tracked(loan, list(rows.values()))
    current_first = tracked[0].number if tracked else len(rows) + 1
    first = current_first
    if start_from is not None:
        if not 1 <= start_from < current_first:
            _refuse("La nouvelle date de départ doit être avant le début actuel du suivi.")
        first = start_from
    unfound = list(unfound or [])
    numbers = [number for _, number in links] + list(outside) + unfound
    if len(set(numbers)) != len(numbers):
        _refuse("Une échéance ne peut recevoir qu'un seul prélèvement.")
    ids = [transaction_id for transaction_id, _ in links]
    if len(set(ids)) != len(ids):
        _refuse("Une opération ne peut payer qu'une seule échéance.")
    _, paired = _match_payments(session, loan, today)
    paid = {row.number for row in rows.values() if row.id in paired}
    # Installments without statement that now get a real answer: the operation holding them goes.
    replaced = {number: paired[rows[number].id] for number in paid
                if number in numbers and number not in unfound and paired[rows[number].id].loan_part == "unfound"}
    for number in numbers:
        row = rows.get(number)
        if row is None or row.due_date > today:
            _refuse(f"L'échéance {number} n'existe pas ou n'est pas encore échue.")
        if number < first:
            _refuse(f"L'échéance {number} est avant le début du suivi : reculez la date de départ jusqu'à elle.")
        if number in paid and number not in replaced:
            _refuse(f"L'échéance {number} a déjà son prélèvement.")
    missing = [n for n in range(first, current_first) if n not in numbers]
    if missing:
        _refuse(f"Pour commencer le suivi à l'échéance {first}, chaque échéance jusqu'au début actuel doit "
                f"être rattachée, déclarée payée ailleurs ou marquée relevé manquant (manque l'échéance {missing[0]}).")
    for transaction_id in ids:
        operation = session.get(Transaction, transaction_id)
        if operation is None:
            raise NotFoundError("Transaction not found", "Opération introuvable")
        _check_linkable(session, loan, operation)

    backup_name = take_link_backup(account) if backup and numbers else None
    if start_from is not None:
        move_start(session, loan, start_from)
        session.commit()
    for held in replaced.values():
        session.delete(held)
    session.commit()
    if links:
        link_payments(session, loan.id, ids, backup=False, installments=dict(links))
    for number in outside:
        declare_outside(session, loan, number)
    for number in unfound:
        declare_unfound(session, loan, number)
    session.commit()
    sync_loan(session, loan, today)
    session.refresh(loan)
    return {"linked": len(links), "outside": len(outside), "unfound": len(unfound),
            "start_date": loan.start_date, "backup": backup_name}
