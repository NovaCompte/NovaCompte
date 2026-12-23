"""REST routes of the loans (/loans): creation, schedule, payments, recalibration.

Thin wrappers around loans_service. Amounts and rates travel as JSON text (the response
models are typed, so a Decimal never goes through a float). Refusals come as ServiceError and
the application maps them to 404, 409 or 422, the message being in ``detail``.
"""

from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Query, Response
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import (
    InstallmentCandidatesRead,
    LoanCreate,
    LoanDetailRead,
    LoanInstallmentHelperRead,
    LoanPaymentsRead,
    LoanPaymentsWrite,
    PaymentReviewRead,
    ReviewCandidateRead,
    LoanRecalibrateRead,
    LoanRecalibrateWrite,
    LoanScheduleWrite,
    LoanStatusRead,
    LoanUpdate,
)
from backend.services import loan_payments, loan_schedule, loans_service
from backend.services.errors import ValidationError

router = APIRouter(prefix="/loans", tags=["loans"])


@router.get("", response_model=list[LoanStatusRead])
def list_loans(session: Session = Depends(get_db_session)) -> list[dict]:
    """Status of every loan (the generated operations are brought up to date once a day)."""
    return loans_service.list_loans_status(session)


@router.post("", response_model=LoanDetailRead, status_code=201)
def create_loan(payload: LoanCreate, session: Session = Depends(get_db_session)) -> dict:
    """Create a loan with its credit account and schedule; returns the loan in detail."""
    loan = loans_service.create_loan(session, payload)
    return loans_service.loan_detail(session, loan.id)


@router.get("/installment", response_model=LoanInstallmentHelperRead)
def computed_installment(
    principal: Decimal, rate: Decimal, term: int = Query(ge=1)
) -> dict:
    """Monthly installment (insurance excluded) for a capital, a nominal annual rate in % and a term in months.

    Declared before ``/{loan_id}`` so the word "installment" is not read as an id.
    """
    try:
        if principal <= 0 or rate < 0:
            raise ValidationError("Capital positif et taux non négatif attendus.",
                                  "Capital positif et taux non négatif attendus.")
        return {"installment": loan_schedule.monthly_payment(principal, rate, term)}
    except InvalidOperation as error:  # NaN, or an amount too large for the Decimal precision
        message = "Capital ou taux illisible ou trop grand."
        raise ValidationError(message, message) from error


@router.get("/{loan_id}", response_model=LoanDetailRead)
def get_loan(loan_id: int, session: Session = Depends(get_db_session)) -> dict:
    """One loan with its status and its schedule."""
    return loans_service.loan_detail(session, loan_id)


@router.put("/{loan_id}", response_model=LoanDetailRead)
def update_loan(loan_id: int, payload: LoanUpdate, session: Session = Depends(get_db_session)) -> dict:
    """Change a loan; only the fields sent (and different from the stored ones) apply."""
    loans_service.update_loan(session, loan_id, payload)
    return loans_service.loan_detail(session, loan_id)


@router.delete("/{loan_id}", status_code=204)
def delete_loan(loan_id: int, session: Session = Depends(get_db_session)) -> Response:
    """Delete a loan, its credit account and its generated operations (409 if the account is still used)."""
    loans_service.delete_loan(session, loan_id)
    return Response(status_code=204)


@router.put("/{loan_id}/schedule", response_model=LoanDetailRead)
def set_schedule(loan_id: int, payload: LoanScheduleWrite, session: Session = Depends(get_db_session)) -> dict:
    """Replace the schedule by the bank's table, as ``text`` (pasted) or ``rows``; a refusal names the line."""
    loans_service.set_bank_schedule(session, loan_id, rows=payload.rows, text=payload.text)
    return loans_service.loan_detail(session, loan_id)


@router.get("/{loan_id}/payment-candidates", response_model=list[InstallmentCandidatesRead])
def payment_candidates(loan_id: int, session: Session = Depends(get_db_session)) -> list[dict]:
    """For each due installment without payment, the bank debits that could be it."""
    return loans_service.payment_candidates(session, loan_id)


@router.get("/{loan_id}/payment-review", response_model=PaymentReviewRead)
def payment_review(loan_id: int, session: Session = Depends(get_db_session)) -> dict:
    """What could pay each due installment, before and since the start of the tracking (read only)."""
    return loan_payments.review_payments(session, loan_id)


@router.get("/{loan_id}/payment-search", response_model=list[ReviewCandidateRead])
def payment_search(loan_id: int, installment: int, days: int = 45,
                   session: Session = Depends(get_db_session)) -> list[dict]:
    """Bank debits of any amount around an installment's due date, to designate its payment by hand."""
    return loan_payments.search_payment(session, loan_id, installment, days)


@router.post("/{loan_id}/payments", response_model=LoanPaymentsRead)
def link_payments(loan_id: int, payload: LoanPaymentsWrite, session: Session = Depends(get_db_session)) -> dict:
    """Turn bank debits into payments (transfers) of the loan, after a safety backup.

    With ``links``, ``outside``, ``unfound`` or ``start_from``, applies a validated review
    (loan_payments.apply_review); otherwise links ``transaction_ids`` by their date.
    """
    if payload.links or payload.outside or payload.unfound or payload.start_from is not None:
        return loan_payments.apply_review(
            session, loan_id, [(link.transaction_id, link.installment_number) for link in payload.links],
            payload.outside, payload.start_from, unfound=payload.unfound)
    result = loans_service.link_payments(session, loan_id, payload.transaction_ids)
    return {**result, "outside": 0, "unfound": 0, "start_date": loans_service.get_loan(session, loan_id).start_date}


@router.delete("/{loan_id}/payments/{transaction_id}", status_code=204)
def unlink_payment(loan_id: int, transaction_id: int, session: Session = Depends(get_db_session)) -> Response:
    """Undo the linking of a payment (the bank debit becomes an ordinary operation again)."""
    loans_service.unlink_payment(session, loan_id, transaction_id)
    return Response(status_code=204)


@router.post("/{loan_id}/recalibrate", response_model=LoanRecalibrateRead)
def recalibrate(loan_id: int, payload: LoanRecalibrateWrite, session: Session = Depends(get_db_session)) -> dict:
    """Align the loan on the bank's remaining capital at a date."""
    return loans_service.recalibrate(session, loan_id, payload.date, payload.remaining)
