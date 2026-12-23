"""Loan edition: update, bank schedule import, recalibration."""
from datetime import date
from decimal import ROUND_HALF_UP

import pytest
from sqlmodel import select

from backend.models import Account, Loan, Transaction
from backend.schemas import InstallmentInput, LoanCreate, LoanUpdate
from backend.services import transfer_matcher
from backend.services.errors import ValidationError
from backend.services.loan_schedule import compute_schedule
from backend.services.loans_service import (
    create_loan, link_payments, loan_checks, loan_status, payment_candidates, recalibrate, set_bank_schedule,
    update_loan,
)
from tests.loan_helpers import (
    D, TODAY, add, balance_at, bank_op, generated_ops, installment, installments, open_session, pay_all,
    piscine, piscine_paid_from,
)


@pytest.fixture
def session(tmp_path):
    """Session on a throwaway database with the current schema."""
    with open_session(tmp_path) as db_session:
        yield db_session


def reload(session, model, row_id):
    """Fresh copy of a row, bypassing the session cache."""
    session.expire_all()
    return session.get(model, row_id)


def table_text(principal=D("14000"), rate=D("3.445"), term=48, insurance=D("5.72"), first=date(2024, 11, 7)):
    """A bank table pasted from Excel: header, then date, payment, capital, interest, insurance, remaining."""
    lines = ["Date\tEcheance\tCapital\tInterets\tAssurance\tCapital restant"]
    payment = D("312.64")
    for row in compute_schedule(principal, rate, first, term, payment, insurance):
        lines.append("\t".join([row.due_date.strftime("%d/%m/%Y")] + [
            str(v).replace(".", ",") for v in (row.payment, row.principal, row.interest, row.insurance, row.remaining)]))
    return "\n".join(lines)


def generated_interest(session, loan, number):
    """Amount of the generated interest operation of an installment."""
    row = installment(session, loan, number)
    return next(t.amount for t in generated_ops(session, loan)
                if t.loan_installment_id == row.id and t.loan_part == "interest")


def test_update_of_a_computed_loan_recomputes_everything(session):
    loan = piscine(session)
    update_loan(session, loan.id, LoanUpdate(nominal_rate=D("3.0")), today=date(2026, 11, 20))
    assert installment(session, loan, 1).interest == D("35.00")
    assert generated_interest(session, loan, 1) == -35.00
    assert reload(session, Loan, loan.id).installment != D("312.64")
    assert len(generated_ops(session, loan)) == 2 * 25


def test_update_keeps_a_given_installment(session):
    loan = piscine(session)
    update_loan(session, loan.id, LoanUpdate(term_months=60, installment=D("318.00")))
    stored = reload(session, Loan, loan.id)
    assert stored.installment == D("318.00") and stored.term_months == 60


def test_update_descriptive_fields_go_to_the_account(session):
    loan = piscine(session)
    update_loan(session, loan.id, LoanUpdate(name="Piscine 2", institution="Banque X", notes="dossier 42",
                                             tracked_separately=True, share=D("0.5")))
    account = reload(session, Account, loan.account_id)
    assert (account.name, account.institution, account.notes, account.tracked_separately) == (
        "Piscine 2", "Banque X", "dossier 42", True)
    assert reload(session, Loan, loan.id).share == D("0.5")


def test_update_refuses_inconsistent_terms_and_writes_nothing(session):
    loan = piscine(session)
    before = [r.interest for r in installments(session, loan)]
    with pytest.raises(ValidationError):
        update_loan(session, loan.id, LoanUpdate(principal=D("-5")))
    assert [r.interest for r in installments(session, loan)] == before


def test_bank_schedule_replaces_the_computed_one_and_is_never_recomputed(session):
    loan = piscine(session)
    set_bank_schedule(session, loan.id, text=table_text())
    stored = reload(session, Loan, loan.id)
    assert stored.schedule_source == "banque" and stored.term_months == 48
    assert stored.installment == D("312.64") and stored.insurance_monthly == D("5.72")
    with pytest.raises(ValidationError, match="tableau"):
        update_loan(session, loan.id, LoanUpdate(nominal_rate=D("3.0")))
    update_loan(session, loan.id, LoanUpdate(notes="dossier 42", share=D("0.5")))
    assert reload(session, Loan, loan.id).notes == "dossier 42"


def test_bank_schedule_from_rows_sets_the_opening_balance(session):
    loan = piscine(session)
    rows = [InstallmentInput(due_date=date(2024, 11, 7), payment=D("300"), principal=D("260"),
                             interest=D("40"), insurance=D("5"), remaining=D("9740")),
            InstallmentInput(due_date=date(2024, 12, 7), payment=D("300"), principal=D("262"),
                             interest=D("38"), insurance=D("5"), remaining=D("9478"))]
    set_bank_schedule(session, loan.id, rows=rows, today=date(2024, 12, 20))
    stored = reload(session, Loan, loan.id)
    assert stored.principal == D("10000") and stored.term_months == 2
    assert reload(session, Account, loan.account_id).opening_balance == -10000.0
    assert [r.interest for r in installments(session, loan)] == [D("40"), D("38")]
    assert [t.amount for t in generated_ops(session, loan) if t.loan_part == "interest"] == [-40.0, -38.0]


def test_bank_schedule_needs_exactly_one_source(session):
    loan = piscine(session)
    with pytest.raises(ValidationError):
        set_bank_schedule(session, loan.id)
    with pytest.raises(ValidationError):
        set_bank_schedule(session, loan.id, rows=[], text=table_text())


def test_invalid_bank_table_is_refused_with_its_line(session):
    loan = piscine(session)
    lines = table_text().split("\n")
    lines[2] = lines[2].replace("/12/2024", "/13/2024")
    with pytest.raises(ValidationError, match="ligne 2"):
        set_bank_schedule(session, loan.id, text="\n".join(lines))
    assert reload(session, Loan, loan.id).schedule_source == "calcul"


def test_incoherent_bank_table_is_refused_with_its_line(session):
    loan = piscine(session)
    lines = table_text().split("\n")
    parts = lines[3].split("\t")
    parts[2] = "999,99"
    lines[3] = "\t".join(parts)
    with pytest.raises(ValidationError, match="ligne 3"):
        set_bank_schedule(session, loan.id, text="\n".join(lines))


def test_recalibrate_between_two_installments(session):
    pay_all_loan, courant = piscine_paid_from(session)
    pay_all(session, pay_all_loan, until=date(2026, 10, 7))
    result = recalibrate(session, pay_all_loan.id, date(2026, 10, 23), D("7240.75"), today=date(2026, 11, 20))
    assert balance_at(session, pay_all_loan.account_id, date(2026, 10, 23)) == pytest.approx(-7240.75)
    assert abs(result["difference"]) < D("0.20")
    assert installment(session, pay_all_loan, 25).interest == (
        D("7240.75") * D("3.445") / 1200).quantize(D("0.01"), ROUND_HALF_UP)
    assert result["installments_recomputed"] == 24


def test_recalibrate_writes_an_adjustment_operation(session):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, until=date(2026, 10, 7))
    result = recalibrate(session, loan.id, date(2026, 10, 23), D("7000"), today=TODAY)
    adjustment = session.get(Transaction, result["adjustment_id"])
    assert adjustment.loan_part == "adjustment" and adjustment.loan_installment_id is None
    assert adjustment.payee == "Recalage" and adjustment.date == date(2026, 10, 23)
    assert D(str(adjustment.amount)) == result["difference"]
    assert "capital restant dû selon la banque 7000" in adjustment.memo


def test_recalibrate_without_gap_writes_nothing(session):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, until=date(2026, 10, 7))
    due = installment(session, loan, 24).remaining
    result = recalibrate(session, loan.id, date(2026, 10, 23), due, today=TODAY)
    assert result["difference"] == 0 and result["adjustment_id"] is None


def test_recalibrate_a_bank_schedule_refuses_more_than_one_euro(session):
    loan, _ = piscine_paid_from(session)
    set_bank_schedule(session, loan.id, text=table_text(), today=TODAY)
    pay_all(session, loan, until=date(2026, 10, 7))
    expected = installment(session, loan, 24).remaining
    before = [r.interest for r in installments(session, loan)]
    result = recalibrate(session, loan.id, date(2026, 10, 23), expected + D("0.50"), today=TODAY)
    assert abs(result["difference"]) == D("0.50") and result["installments_recomputed"] == 0
    assert [r.interest for r in installments(session, loan)] == before
    count = len(session.exec(select(Transaction).where(Transaction.loan_part == "adjustment")).all())
    with pytest.raises(ValidationError):
        recalibrate(session, loan.id, date(2026, 10, 23), expected + D("3.00"), today=TODAY)
    assert len(session.exec(select(Transaction).where(Transaction.loan_part == "adjustment")).all()) == count


def test_early_repayment_shortens_the_loan(session):
    loan, courant = piscine_paid_from(session)
    pay_all(session, loan, until=date(2026, 10, 7))
    bank_op(session, loan.account_id, date(2026, 10, 15), 4000.0, "Remboursement anticipe")
    recalibrate(session, loan.id, date(2026, 10, 23), D("3000"), today=TODAY)
    stored = reload(session, Loan, loan.id)
    rows = installments(session, loan)
    # The term stays the contract's: the shorter length comes from the installments (I3).
    assert stored.term_months == 48 and len(rows) < 48
    assert stored.installment == D("312.64")
    assert rows[-1].remaining == 0 and rows[-1].payment <= D("312.64") + D("0.01")


def full_payload(session, loan) -> LoanUpdate:
    """A LoanUpdate resending every field with its stored value, like the edit form does."""
    account = session.get(Account, loan.account_id)
    return LoanUpdate(
        name=account.name, institution=account.institution, person_id=account.person_id,
        paying_account_id=loan.paying_account_id, kind=loan.kind, principal=loan.principal,
        nominal_rate=loan.nominal_rate, apr=loan.apr, first_due_date=loan.first_due_date,
        term_months=loan.term_months, installment=loan.installment, insurance_monthly=loan.insurance_monthly,
        share=loan.share, start_date=loan.start_date, start_balance=loan.start_balance,
        tracked_separately=account.tracked_separately, notes=account.notes)


def test_unchanged_full_payload_is_accepted_on_a_bank_loan(session):
    loan = piscine(session)
    set_bank_schedule(session, loan.id, text=table_text(), today=TODAY)
    payload = full_payload(session, loan)
    payload.notes = "Une note"
    updated = update_loan(session, loan.id, payload, today=TODAY)
    assert updated.schedule_source == "banque" and updated.notes == "Une note"


def test_unchanged_full_payload_leaves_a_computed_schedule_alone(session):
    loan = piscine(session)
    before = [t.id for t in generated_ops(session, loan)]
    rows = [(r.id, r.interest) for r in installments(session, loan)]
    update_loan(session, loan.id, full_payload(session, loan), today=TODAY)
    assert [t.id for t in generated_ops(session, loan)] == before
    assert [(r.id, r.interest) for r in installments(session, loan)] == rows


def test_recalibrate_refuses_a_future_date(session):
    loan, _ = piscine_paid_from(session)
    with pytest.raises(ValidationError, match="futur"):
        recalibrate(session, loan.id, date(2026, 12, 1), D("7000"), today=TODAY)


# ---- I2: the operations are brought up to date before they are read ----

def _stale_piscine(session):
    """The reference loan created on 20/06/2026 (operations up to installment 20 only), paid until 07/10/2026.

    The payments are made transfers directly, without the synchronisation link_payments runs,
    so the generated operations of installments 21 to 24 are still missing.
    """
    courant = add(session, Account(name="Boursorama", type="courant", opening_date=date(2024, 1, 1)))
    loan = create_loan(session, LoanCreate(
        name="Pret piscine", kind="consommation", principal=D("14000"), nominal_rate=D("3.445"),
        first_due_date=date(2024, 11, 7), term_months=48, insurance_monthly=D("5.72"),
        paying_account_id=courant.id), today=date(2026, 6, 20))
    for row in installments(session, loan):
        if row.due_date <= date(2026, 10, 7):
            debit = bank_op(session, courant, row.due_date, -float(row.payment + row.insurance), "PRET")
            transfer_matcher.assign_transfer(session, debit.id, loan.account_id, create_mirror=True)
    assert len(generated_ops(session, loan)) == 2 * 20
    return loan, courant


def test_recalibrate_syncs_the_operations_first(session):
    loan, _ = _stale_piscine(session)
    true_figure = installment(session, loan, 24).remaining
    result = recalibrate(session, loan.id, date(2026, 10, 23), true_figure, today=TODAY)
    assert result["difference"] == 0 and result["adjustment_id"] is None


def test_payment_candidates_syncs_the_operations_first(session):
    loan, _ = _stale_piscine(session)
    payment_candidates(session, loan.id, today=TODAY)
    assert len(generated_ops(session, loan)) == 2 * 25


# ---- I3: a recalibration survives a later edit of the terms ----

def _early_repayment(session):
    """The reference loan paid until 07/10/2026, 4000 repaid early, recalibrated on 3000, installment 25 paid."""
    loan, courant = piscine_paid_from(session)
    pay_all(session, loan, until=date(2026, 10, 7))
    bank_op(session, loan.account_id, date(2026, 10, 15), 4000.0, "Remboursement anticipe")
    recalibrate(session, loan.id, date(2026, 10, 23), D("3000"), today=TODAY)
    row = installment(session, loan, 25)
    debit = bank_op(session, courant, row.due_date, -float(row.payment + row.insurance), "PRET")
    link_payments(session, loan.id, [debit.id], backup=False)
    return loan


def _shape(session, loan):
    """The schedule as comparable tuples."""
    return [(r.number, r.due_date, r.payment, r.principal, r.interest, r.remaining)
            for r in installments(session, loan)]


def test_a_recalibration_survives_an_edit_of_the_insurance(session):
    loan = _early_repayment(session)
    before = _shape(session, loan)
    assert loan_checks(session, reload(session, Loan, loan.id), today=TODAY) == []
    assert reload(session, Loan, loan.id).term_months == 48

    update_loan(session, loan.id, LoanUpdate(insurance_monthly=D("6.00")), today=TODAY)
    rows = installments(session, loan)
    assert len(rows) == len(before) < 48
    assert rows[-1].payment <= D("312.64")  # the early repayment is kept: no lump at the end
    assert installment(session, loan, 25).remaining == before[24][5]
    assert reload(session, Loan, loan.id).term_months == 48

    update_loan(session, loan.id, LoanUpdate(insurance_monthly=D("5.72")), today=TODAY)
    assert _shape(session, loan) == before
    assert loan_checks(session, reload(session, Loan, loan.id), today=TODAY) == []


def test_installment_gap_stays_zero_after_a_recalibration(session):
    loan = _early_repayment(session)
    assert loan_status(session, reload(session, Loan, loan.id), today=TODAY)["installment_gap"] == 0


def test_a_bank_schedule_drops_the_stored_recalibration(session):
    loan = _early_repayment(session)
    stored = reload(session, Loan, loan.id)
    assert (stored.recalibrated_on, stored.recalibrated_capital) == (date(2026, 10, 23), D("3000"))
    set_bank_schedule(session, loan.id, text=table_text(), today=TODAY)
    stored = reload(session, Loan, loan.id)
    assert (stored.recalibrated_on, stored.recalibrated_capital) == (None, None)


def test_recalibrate_refuses_a_date_before_the_opening_of_the_credit_account(session):
    loan, _ = piscine_paid_from(session)
    with pytest.raises(ValidationError, match="ouverture"):
        recalibrate(session, loan.id, date(2024, 10, 6), D("14000"), today=TODAY)
    assert session.exec(select(Transaction).where(Transaction.loan_part == "adjustment")).first() is None


def test_a_bank_table_with_nothing_to_repay_is_refused(session):
    """M1: a first line whose capital plus remaining is 0 would make the principal 0 (division by zero)."""
    loan = piscine(session)
    rows = [InstallmentInput(due_date=date(2024, 11, 7), payment=D("0"), principal=D("0"),
                             interest=D("0"), insurance=D("0"), remaining=D("0"))]
    with pytest.raises(ValidationError, match="ligne 1"):
        set_bank_schedule(session, loan.id, rows=rows, today=TODAY)
    assert reload(session, Loan, loan.id).schedule_source == "calcul"


def test_status_survives_a_zero_principal(session):
    """M1: paid_ratio is guarded against a zero principal (no division by zero)."""
    loan = piscine(session)
    loan.principal = D("0")
    assert loan_status(session, loan, today=TODAY)["paid_ratio"] == 0


def test_paid_ratio_of_a_loan_started_midway_is_on_the_principal(session):
    """M4: the screen says "du capital": the share of the principal borrowed, not of the start balance."""
    loan = piscine(session, start_date=date(2026, 5, 7), start_balance=D("6000"))
    status = loan_status(session, loan, today=TODAY)
    expected = (1 - status["remaining"] / D("14000")).quantize(D("0.0001"), ROUND_HALF_UP)
    assert status["paid_ratio"] == expected


# ---- I-254: explicit links across schedule rebuilds ----

def test_explicit_links_survive_a_schedule_rebuild(session):
    loan, courant = piscine_paid_from(session)
    late = bank_op(session, courant, date(2026, 12, 8), -318.36, "PRET")
    link_payments(session, loan.id, [late.id], backup=False, installments={late.id: 25})
    mirror_id = reload(session, Transaction, late.id).linked_transaction_id
    update_loan(session, loan.id, LoanUpdate(insurance_monthly=D("6")), today=TODAY)
    assert reload(session, Transaction, mirror_id).loan_installment_id == installment(session, loan, 25).id
    recalibrate(session, loan.id, date(2026, 11, 10), D("6900"), today=TODAY)
    assert reload(session, Transaction, mirror_id).loan_installment_id == installment(session, loan, 25).id


def test_explicit_link_dropped_when_the_number_is_gone(session):
    loan, courant = piscine_paid_from(session)
    late = bank_op(session, courant, date(2026, 12, 8), -318.36, "PRET")
    link_payments(session, loan.id, [late.id], backup=False, installments={late.id: 25})
    mirror_id = reload(session, Transaction, late.id).linked_transaction_id
    rows = [InstallmentInput(due_date=r.due_date, payment=r.payment, principal=r.principal, interest=r.interest,
                             insurance=r.insurance, remaining=r.remaining) for r in installments(session, loan)[:20]]
    set_bank_schedule(session, loan.id, rows=rows, today=TODAY)
    assert reload(session, Transaction, mirror_id).loan_installment_id is None


# ---- The sheet after a recalibration ----

@pytest.mark.parametrize("figure", ["3000", "0"])
def test_recalibration_shows_the_banks_figure_until_the_next_installment(session, figure):
    """The sheet, its repaid share and the balance check follow the bank's figure at once.

    Zero is a total early repayment: no installment will ever follow, and the sheet must offer to
    close the account (it does so when the remaining capital is zero).
    """
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, until=date(2026, 11, 7))
    recalibrate(session, loan.id, date(2026, 11, 10), D(figure), today=TODAY)
    status = loan_status(session, loan, TODAY)
    assert status["remaining"] == D(figure)
    assert status["paid_ratio"] == (1 - D(figure) / D("14000")).quantize(D("0.0001"), ROUND_HALF_UP)
    assert [c for c in status["checks"] if c["kind"] == "balance"] == []


def test_the_next_installment_takes_over_from_the_recalibrated_figure(session):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, until=date(2026, 11, 7))
    recalibrate(session, loan.id, date(2026, 11, 10), D("3000"), today=TODAY)
    # 312.64 paid on 07/12 on 3000 at 3.445 %: 8.61 of interest, 304.03 of capital.
    assert loan_status(session, loan, date(2026, 12, 7))["remaining"] == D("2695.97")


@pytest.mark.parametrize("rebuild", ["midway", "recalibration"])
def test_a_due_day_at_the_end_of_the_month_survives_a_rebuild(session, rebuild):
    """A schedule resumed in February must go back to the 31st, not stay on the 28th."""
    terms = dict(name="x", kind="autre", principal=D("1200"), nominal_rate=D("0"),
                 first_due_date=date(2026, 1, 31), term_months=5)
    if rebuild == "midway":
        terms.update(start_date=date(2026, 1, 31), start_balance=D("960"))
    loan = create_loan(session, LoanCreate(**terms), today=TODAY)
    if rebuild == "recalibration":
        recalibrate(session, loan.id, date(2026, 2, 10), D("960"), today=TODAY)
    assert [row.due_date for row in installments(session, loan)] == [
        date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31)]


def test_update_refuses_an_unknown_person(session):
    loan = piscine(session)
    with pytest.raises(ValidationError, match="Person"):
        update_loan(session, loan.id, LoanUpdate(person_id=999), today=TODAY)
    assert session.get(Account, loan.account_id).person_id is None


# ---- Particular recalibrations (C-275) ----

def adjustments(session, loan):
    """The "Recalage" operations of a loan, by date."""
    return [op for op in generated_ops(session, loan) if op.loan_part == "adjustment"]


@pytest.mark.parametrize("source", ["calcul", "banque"])
def test_an_earlier_recalibration_replaces_the_later_one(session, source):
    """The later "Recalage" stayed, so the same gap was corrected twice."""
    loan, _ = piscine_paid_from(session)
    if source == "banque":
        set_bank_schedule(session, loan.id, text=table_text(), today=TODAY)
    pay_all(session, loan, until=date(2026, 11, 7))
    gap = D("500") if source == "calcul" else D("0.50")
    recalibrate(session, loan.id, date(2026, 11, 10), installment(session, loan, 25).remaining - gap, today=TODAY)
    figure = installment(session, loan, 24).remaining - gap
    recalibrate(session, loan.id, date(2026, 10, 23), figure, today=TODAY)

    assert [op.date for op in adjustments(session, loan)] == [date(2026, 10, 23)]
    assert balance_at(session, loan.account_id, date(2026, 10, 23)) == pytest.approx(-float(figure))
    assert [c for c in loan_checks(session, loan, TODAY) if c["kind"] == "balance"] == []


def test_a_refused_earlier_recalibration_keeps_the_later_one(session):
    loan, _ = piscine_paid_from(session)
    set_bank_schedule(session, loan.id, text=table_text(), today=TODAY)
    pay_all(session, loan, until=date(2026, 11, 7))
    recalibrate(session, loan.id, date(2026, 11, 10), installment(session, loan, 25).remaining - D("0.50"),
                today=TODAY)
    with pytest.raises(ValidationError):
        recalibrate(session, loan.id, date(2026, 10, 23), D("1"), today=TODAY)
    assert [op.date for op in adjustments(session, loan)] == [date(2026, 11, 10)]


def test_an_accepted_gap_on_a_bank_schedule_raises_no_balance_alert(session):
    loan, _ = piscine_paid_from(session)
    set_bank_schedule(session, loan.id, text=table_text(), today=TODAY)
    pay_all(session, loan, until=date(2026, 11, 7))
    recalibrate(session, loan.id, date(2026, 11, 10), installment(session, loan, 25).remaining + D("0.50"),
                today=TODAY)
    assert [c for c in loan_checks(session, loan, TODAY) if c["kind"] == "balance"] == []
    # A real gap, on top of the accepted cents, is still reported.
    bank_op(session, loan.account_id, date(2026, 11, 12), 20.0, "Ecart")
    assert [c["kind"] for c in loan_checks(session, loan, TODAY) if c["kind"] == "balance"] == ["balance"]


# ---- Linking several payments ----


def test_a_failure_while_linking_leaves_no_payment_linked(session, monkeypatch):
    """One commit for the list: before, the payments linked ahead of the failure stayed linked."""
    loan, payer = piscine_paid_from(session)
    first = bank_op(session, payer.id, date(2026, 10, 7), -300.0, "Pret")
    second = bank_op(session, payer.id, date(2026, 11, 7), -300.0, "Pret")
    real = transfer_matcher.assign_transfer

    def fail_on_the_second(session, transaction_id, *args, **kwargs):
        if transaction_id == second.id:
            raise RuntimeError("stop")
        return real(session, transaction_id, *args, **kwargs)

    monkeypatch.setattr(transfer_matcher, "assign_transfer", fail_on_the_second)
    with pytest.raises(RuntimeError, match="stop"):
        link_payments(session, loan.id, [first.id, second.id], backup=False)
    session.rollback()

    session.refresh(first)
    assert first.is_transfer is False and first.linked_transaction_id is None
