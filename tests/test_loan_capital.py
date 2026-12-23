"""Loan capital lines read from the bank side of each payment (include_loan_principal, I-252)."""
from datetime import date

import pytest

from backend.models import Transaction
from backend.services.loan_capital import load_loan_flows
from backend.services.loans_service import link_payments, recalibrate, sync_loan
from tests.loan_helpers import (
    D, TODAY, add, bank_op, generated_ops, installment, open_session, pay_all, piscine_paid_from,
)

NOV = (date(2026, 11, 1), date(2026, 11, 30))


@pytest.fixture
def session(tmp_path):
    """Session on a throwaway database with the current schema."""
    with open_session(tmp_path) as db_session:
        yield db_session


def capital_lines(flows):
    """The capital lines of a LoanFlows."""
    return [line for line in flows.lines if line.loan_capital is not None]


def test_capital_is_payment_minus_interest_and_insurance(session):
    loan, courant = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    flows = load_loan_flows(session, *NOV, None)
    row = installment(session, loan, 25)
    capital = capital_lines(flows)
    assert len(capital) == 1
    assert capital[0].amount == pytest.approx(-float(row.principal))
    assert capital[0].account_id == loan.account_id
    assert capital[0].date == date(2026, 11, 7)
    assert capital[0].loan_capital.installment_number == 25
    assert not capital[0].loan_capital.unmatched
    assert sum(line.amount for line in flows.lines) == pytest.approx(-318.36)
    interest = [line for line in flows.lines if line.loan_capital is None and line.amount == pytest.approx(-float(row.interest))]
    assert len(interest) == 1
    generated = {op.id for op in generated_ops(session, loan) if op.loan_installment_id == row.id}
    assert interest[0].transaction_id in generated


def test_generated_ids_cover_the_period_only(session):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    flows = load_loan_flows(session, *NOV, None)
    expected = {op.id for op in generated_ops(session, loan)
                if op.loan_part in ("interest", "insurance") and NOV[0] <= op.date <= NOV[1]}
    assert flows.generated_ids == expected and len(expected) == 2


def test_payment_from_out_of_scope_account_counts_nothing(session):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    flows = load_loan_flows(session, *NOV, [loan.account_id])
    assert flows.lines == []
    assert len(flows.generated_ids) == 2


def test_pending_transfer_is_a_payment(session):
    loan, courant = piscine_paid_from(session)
    sync_loan(session, loan, TODAY)
    pending = add(session, Transaction(
        account_id=courant.id, date=date(2026, 11, 7), amount=-318.36, raw_payee="PRET", payee="PRET",
        normalized_payee="pret", is_transfer=True, transfer_target_account_id=loan.account_id))
    capital = capital_lines(load_loan_flows(session, *NOV, [courant.id]))
    assert [line.loan_capital.bank_transaction_id for line in capital] == [pending.id]
    assert capital[0].amount == pytest.approx(-float(installment(session, loan, 25).principal))


def test_unmatched_payment_counts_whole_as_capital(session):
    loan, courant = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    extra = bank_op(session, courant, date(2026, 11, 15), -1000.0, "REMBOURSEMENT ANTICIPE")
    link_payments(session, loan.id, [extra.id], backup=False)
    flows = load_loan_flows(session, *NOV, None)
    unmatched = [line for line in capital_lines(flows) if line.loan_capital.unmatched]
    assert len(unmatched) == 1
    assert unmatched[0].amount == pytest.approx(-1000.0)
    assert unmatched[0].loan_capital.installment_number is None
    assert sum(line.amount for line in flows.lines) == pytest.approx(-1318.36)


def test_pairing_does_not_depend_on_period(session):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    november = load_loan_flows(session, *NOV, None).lines
    whole_year = load_loan_flows(session, date(2026, 1, 1), date(2026, 12, 31), None).lines
    assert sorted(november, key=repr) == sorted(
        [line for line in whole_year if NOV[0] <= line.date <= NOV[1]], key=repr)


def test_share_is_ignored(session, tmp_path):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    full = [(line.date, line.amount) for line in load_loan_flows(session, *NOV, None).lines]
    with open_session_half(tmp_path) as other:
        half_loan, _ = piscine_paid_from(other, share=D("0.5"))
        pay_all(other, half_loan, TODAY)
        half = [(line.date, line.amount) for line in load_loan_flows(other, *NOV, None).lines]
    assert sorted(half) == sorted(full)


def open_session_half(tmp_path):
    """A second throwaway database next to the first one."""
    folder = tmp_path / "half"
    folder.mkdir()
    return open_session(folder)


def test_adjustment_is_never_touched(session):
    loan, _ = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    remaining = installment(session, loan, 25).remaining - D("50")
    result = recalibrate(session, loan.id, date(2026, 11, 8), remaining, today=TODAY)
    assert result["adjustment_id"] is not None
    flows = load_loan_flows(session, *NOV, None)
    assert result["adjustment_id"] not in flows.generated_ids
    assert all(line.transaction_id != result["adjustment_id"] for line in flows.lines)


def test_capital_pairs_the_explicit_payment(session):
    loan, courant = piscine_paid_from(session)
    late = bank_op(session, courant, date(2026, 12, 8), -318.36, "PRET")
    link_payments(session, loan.id, [late.id], backup=False, installments={late.id: 25})
    capital = capital_lines(load_loan_flows(session, date(2026, 12, 1), date(2026, 12, 31), None))
    assert [line.loan_capital.installment_number for line in capital] == [25]
    assert capital[0].amount == pytest.approx(-float(installment(session, loan, 25).principal))
