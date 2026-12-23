"""Loan payments: candidates, linking as transfers, unlinking, checks."""
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import select

from backend.models import Account, Category, Transaction, TransactionSplit
from backend.services import loans_service, transfer_matcher
from backend.services.errors import NotFoundError, ValidationError
from backend.services.loans_service import (
    declare_outside, link_payments, loan_checks, loan_status, payment_candidates, sync_loan, unlink_payment,
)
from tests.loan_helpers import (
    D, TODAY, add, balance, bank_op, installments, open_session, pay_all, piscine, piscine_paid_from,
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


def mirrors(session, account_id):
    """Operations of an account that are transfers."""
    return list(session.exec(select(Transaction).where(
        Transaction.account_id == account_id, Transaction.is_transfer == True)).all())  # noqa: E712


def test_candidates_match_amount_and_date(session):
    loan, courant = piscine_paid_from(session)
    tx = bank_op(session, courant, date(2026, 11, 8), -318.36, "PRET PISCINE")
    bank_op(session, courant, date(2026, 11, 8), -318.36 * 1.05, "AUTRE")
    bank_op(session, courant, date(2026, 10, 25), -318.36, "TROP TOT")
    found = next(c for c in payment_candidates(session, loan.id, today=TODAY) if c["installment_number"] == 25)
    assert [c["transaction_id"] for c in found["candidates"]] == [tx.id]
    assert found["expected"] == D("318.36") and found["due_date"] == date(2026, 11, 7)
    assert set(found["candidates"][0]) >= {"transaction_id", "account_id", "date", "amount", "payee"}


def test_candidates_search_every_non_credit_account_without_paying_account(session):
    loan = piscine(session)
    other = add(session, Account(name="Autre", type="courant", opening_date=date(2024, 1, 1)))
    tx = bank_op(session, other, date(2026, 11, 7), -318.36, "PRET")
    found = next(c for c in payment_candidates(session, loan.id, today=TODAY) if c["installment_number"] == 25)
    assert [c["transaction_id"] for c in found["candidates"]] == [tx.id]


def test_link_turns_the_debit_into_a_transfer_and_lowers_the_debt(session):
    loan, courant = piscine_paid_from(session)
    tx = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET PISCINE")
    sync_loan(session, loan)  # linking syncs at the real date: start from the same state
    before = balance(session, loan.account_id)
    result = link_payments(session, loan.id, [tx.id], backup=False)
    assert result == {"linked": 1, "backup": None}
    assert reload(session, Transaction, tx.id).is_transfer
    assert balance(session, loan.account_id) == pytest.approx(before + 318.36)
    # a paid installment is no longer proposed
    assert all(c["installment_number"] != 25 for c in payment_candidates(session, loan.id, today=TODAY))


def test_link_refuses_transfer_split_credit_account_or_other_loan(session):
    loan, courant = piscine_paid_from(session)
    other = piscine(session, name="Autre pret")
    good = bank_op(session, courant, date(2026, 11, 7), -318.36, "OK")
    plain = bank_op(session, courant, date(2026, 10, 7), -318.36, "PLAIN")
    savings = add(session, Account(name="Livret", type="epargne", opening_date=date(2024, 1, 1)))
    transfer = bank_op(session, courant, date(2026, 9, 7), -318.36, "VIR")
    transfer_matcher.assign_transfer(session, transfer.id, savings.id, create_mirror=True)
    split = bank_op(session, courant, date(2026, 8, 7), -318.36, "SPLIT")
    split.is_split = True
    session.add(split)
    session.commit()
    on_credit = bank_op(session, loan.account_id, date(2026, 7, 7), -10.0, "SUR CREDIT")
    linked = bank_op(session, courant, date(2026, 6, 7), -318.36, "DEJA")
    link_payments(session, other.id, [linked.id], backup=False)
    before = [(t.id, t.is_transfer) for t in session.exec(select(Transaction).order_by(Transaction.id)).all()]
    for bad in (transfer.id, split.id, on_credit.id, linked.id):
        with pytest.raises(ValidationError):
            link_payments(session, loan.id, [good.id, plain.id, bad], backup=False)
    with pytest.raises(NotFoundError):
        link_payments(session, loan.id, [good.id, 99999], backup=False)
    after = [(t.id, t.is_transfer) for t in session.exec(select(Transaction).order_by(Transaction.id)).all()]
    assert before == after


def test_link_takes_a_named_backup_first(session, monkeypatch, tmp_path):
    loan, courant = piscine_paid_from(session)
    tx = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    db_file = tmp_path / "fake.db"
    db_file.write_bytes(b"x")
    monkeypatch.setattr(loans_service.database, "DB_PATH", db_file)
    monkeypatch.setattr(loans_service.database, "BACKUPS_DIR", tmp_path / "b")
    calls = []
    monkeypatch.setattr(loans_service.backup_service, "create_backup",
                        lambda db, d, label: calls.append(label) or Path("x.db"))
    result = link_payments(session, loan.id, [tx.id])
    assert calls == ["avant rattachement credit Pret piscine"] and result["backup"] == "x.db"


def test_a_refusal_takes_no_backup(session, monkeypatch, tmp_path):
    loan, courant = piscine_paid_from(session)
    db_file = tmp_path / "fake.db"
    db_file.write_bytes(b"x")
    monkeypatch.setattr(loans_service.database, "DB_PATH", db_file)
    calls = []
    monkeypatch.setattr(loans_service.backup_service, "create_backup",
                        lambda db, d, label: calls.append(label) or Path("x.db"))
    with pytest.raises(NotFoundError):
        link_payments(session, loan.id, [99999])
    assert calls == []


def test_unlink_deletes_the_mirror_and_frees_the_debit(session):
    loan, courant = piscine_paid_from(session)
    tx = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    link_payments(session, loan.id, [tx.id], backup=False)
    unlink_payment(session, loan.id, tx.id)
    assert not reload(session, Transaction, tx.id).is_transfer
    assert mirrors(session, loan.account_id) == []


def test_unlink_accepts_the_mirror_side(session):
    loan, courant = piscine_paid_from(session)
    tx = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    link_payments(session, loan.id, [tx.id], backup=False)
    mirror = mirrors(session, loan.account_id)[0]
    unlink_payment(session, loan.id, mirror.id)
    assert not reload(session, Transaction, tx.id).is_transfer and mirrors(session, loan.account_id) == []


def test_unlink_refuses_an_unrelated_operation(session):
    loan, courant = piscine_paid_from(session)
    tx = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    with pytest.raises(ValidationError):
        unlink_payment(session, loan.id, tx.id)
    with pytest.raises(NotFoundError):
        unlink_payment(session, loan.id, 99999)


def test_checks_missing_amount_date_and_balance(session):
    loan, courant = piscine_paid_from(session)
    ids = []
    for row in installments(session, loan):
        if row.due_date > TODAY or row.number == 4:
            continue
        amount = -330.00 if row.number == 5 else -float(row.payment + row.insurance)
        day = date(2025, 4, 20) if row.number == 6 else row.due_date
        ids.append(bank_op(session, courant, day, amount, "PRET").id)
    link_payments(session, loan.id, ids, backup=False)
    checks = loan_checks(session, loan, today=TODAY)
    kinds = {(c["kind"], c["installment_number"]) for c in checks}
    assert {("missing", 4), ("amount", 5), ("date", 6), ("balance", 25)} <= kinds
    assert len(kinds) == len(checks) == 4
    amount = next(c for c in checks if c["kind"] == "amount")
    assert (float(amount["expected"]), float(amount["actual"])) == (318.36, 330.0)
    assert amount["transaction_id"] in ids
    assert loan_status(session, loan, today=TODAY)["checks"] == checks


def test_no_check_when_everything_is_paid_on_time(session):
    loan, courant = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    assert loan_checks(session, loan, today=TODAY) == []


def test_payments_before_the_start_point_are_never_proposed(session):
    loan, courant = piscine_paid_from(
        session, start_date=date(2026, 5, 7), start_balance=D("6000"))
    bank_op(session, courant, date(2026, 5, 7), -318.36, "AVANT")
    bank_op(session, courant, date(2026, 4, 7), -318.36, "AVANT")
    numbers = [c["installment_number"] for c in payment_candidates(session, loan.id, today=TODAY)]
    assert numbers and min(numbers) == 20
    assert all(not c["candidates"] for c in payment_candidates(session, loan.id, today=TODAY)
               if c["installment_number"] < 20)
    pay_all(session, loan, TODAY)
    assert loan_checks(session, loan, today=TODAY) == []


# ---- C1: transfers to the credit account made outside the Credits tab ----

def _transfer_rule(session, loan, pattern="PRET PISCINE"):
    """An active rule that makes the matching debits transfers to the loan's credit account."""
    from backend.schemas import RuleCreate
    from backend.services import rules_service
    return rules_service.create_rule(session, RuleCreate(
        field="payee", match_type="contient", pattern=pattern, transfer_account_id=loan.account_id))


def test_a_transfer_rule_to_the_credit_account_pays_the_installment(session):
    from backend.services import rules_service
    loan, courant = piscine_paid_from(session)
    debit = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET PISCINE")
    sync_loan(session, loan)
    before = balance(session, loan.account_id)
    rule = _transfer_rule(session, loan)
    assert rules_service.apply_rule(session, rule.id) == {"updated": 1}
    stored = reload(session, Transaction, debit.id)
    assert stored.is_transfer and stored.linked_transaction_id is not None
    mirror = session.get(Transaction, stored.linked_transaction_id)
    assert mirror.account_id == loan.account_id and mirror.amount == 318.36
    assert balance(session, loan.account_id) == pytest.approx(before + 318.36)
    kinds = {(c["kind"], c["installment_number"]) for c in loan_checks(session, loan, today=TODAY)}
    assert ("missing", 25) not in kinds
    assert all(c["installment_number"] != 25 for c in payment_candidates(session, loan.id, today=TODAY))


def test_assign_transfer_to_a_credit_account_creates_the_mirror(session):
    loan, courant = piscine_paid_from(session)
    debit = bank_op(session, courant, date(2026, 11, 7), -318.36, "VIR PRET")
    result = transfer_matcher.assign_transfer(session, debit.id, loan.account_id)
    assert result["state"] == "mirror_created"
    assert reload(session, Transaction, result["linked_transaction_id"]).account_id == loan.account_id


def test_a_credit_to_the_credit_account_gets_no_mirror(session):
    loan, courant = piscine_paid_from(session)
    disbursement = bank_op(session, courant, date(2026, 11, 7), 14000.0, "PRET PISCINE")
    before = balance(session, loan.account_id)
    result = transfer_matcher.assign_transfer(session, disbursement.id, loan.account_id)
    assert result["state"] == "pending" and result["linked_transaction_id"] is None
    assert mirrors(session, loan.account_id) == []
    assert balance(session, loan.account_id) == pytest.approx(before)


def test_a_debit_before_the_credit_account_opening_gets_no_mirror(session):
    loan, courant = piscine_paid_from(session)
    opening = session.get(Account, loan.account_id).opening_date
    early = bank_op(session, courant, date(opening.year - 1, 1, 15), -318.36, "PRET PISCINE")
    before = balance(session, loan.account_id)
    result = transfer_matcher.assign_transfer(session, early.id, loan.account_id)
    assert result["state"] == "pending" and result["linked_transaction_id"] is None
    assert balance(session, loan.account_id) == pytest.approx(before)


def test_a_generated_operation_is_never_the_counterpart_of_a_payment(session):
    loan, courant = piscine_paid_from(session)
    adjustment = add(session, Transaction(
        account_id=loan.account_id, date=date(2026, 11, 7), amount=318.36, raw_payee="Recalage",
        payee="Recalage", loan_part="adjustment"))
    debit = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    link_payments(session, loan.id, [debit.id], backup=False)
    kept = reload(session, Transaction, adjustment.id)
    assert not kept.is_transfer and kept.linked_transaction_id is None
    assert reload(session, Transaction, debit.id).linked_transaction_id != adjustment.id
    # Unlinking deletes the created mirror, never the adjustment.
    unlink_payment(session, loan.id, debit.id)
    assert reload(session, Transaction, adjustment.id) is not None


def _stuck_pending(session, debit, loan):
    """Make ``debit`` a transfer waiting for the credit account, as rules did before C1."""
    debit.is_transfer = True
    debit.transfer_target_account_id = loan.account_id
    session.add(debit)
    session.commit()


def test_a_stuck_pending_transfer_to_the_credit_account_is_proposed_and_linked(session):
    loan, courant = piscine_paid_from(session)
    debit = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET PISCINE")
    _stuck_pending(session, debit, loan)
    sync_loan(session, loan)
    before = balance(session, loan.account_id)
    found = next(c for c in payment_candidates(session, loan.id, today=TODAY) if c["installment_number"] == 25)
    assert [c["transaction_id"] for c in found["candidates"]] == [debit.id]
    assert link_payments(session, loan.id, [debit.id], backup=False)["linked"] == 1
    stored = reload(session, Transaction, debit.id)
    assert stored.is_transfer and stored.linked_transaction_id is not None
    assert stored.transfer_target_account_id is None
    assert balance(session, loan.account_id) == pytest.approx(before + 318.36)


def test_a_pending_transfer_to_another_account_stays_refused(session):
    loan, courant = piscine_paid_from(session)
    savings = add(session, Account(name="Livret", type="epargne", opening_date=date(2024, 1, 1)))
    debit = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    transfer_matcher.assign_transfer(session, debit.id, savings.id)
    assert reload(session, Transaction, debit.id).transfer_target_account_id == savings.id
    found = next(c for c in payment_candidates(session, loan.id, today=TODAY) if c["installment_number"] == 25)
    assert found["candidates"] == []
    with pytest.raises(ValidationError, match="virement"):
        link_payments(session, loan.id, [debit.id], backup=False)


def test_a_generated_operation_is_never_suggested_as_a_transfer(session):
    loan, courant = piscine_paid_from(session)
    interest = next(t for t in session.exec(select(Transaction).where(
        Transaction.account_id == loan.account_id, Transaction.loan_part == "interest")).all())
    bank_op(session, courant, interest.date, -interest.amount, "VIR AMI")
    suggested = transfer_matcher.suggest_heuristic_transfers(session)
    ids = {side["id"] for pair in suggested for side in (pair["transaction_a"], pair["transaction_b"])}
    assert interest.id not in ids


def test_unlink_gives_back_the_category_it_had(session):
    loan, courant = piscine_paid_from(session)
    category = add(session, Category(name="Capital rembourse", kind="transfert"))
    tx = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    tx.category_id = category.id
    add(session, tx)
    link_payments(session, loan.id, [tx.id], backup=False)
    linked = reload(session, Transaction, tx.id)
    assert (linked.category_id, linked.category_before_link) == (None, category.id)
    unlink_payment(session, loan.id, tx.id)
    freed = reload(session, Transaction, tx.id)
    assert (freed.category_id, freed.category_source, freed.category_before_link) == (category.id, "manual", None)


def test_unlink_of_a_link_without_memory_leaves_no_category(session):
    loan, courant = piscine_paid_from(session)
    tx = bank_op(session, courant, date(2026, 11, 7), -318.36, "PRET")
    link_payments(session, loan.id, [tx.id], backup=False)
    unlink_payment(session, loan.id, tx.id)
    freed = reload(session, Transaction, tx.id)
    assert (freed.category_id, freed.category_before_link) == (None, None)


# ---- I-254: explicit installment of a payment ----

def pay_on_time(session, loan, courant, numbers):
    """Debit and link, by the date rule, the installments ``numbers`` at their due date."""
    ids = []
    for row in installments(session, loan):
        if row.number in numbers:
            ids.append(bank_op(session, courant, row.due_date, -float(row.payment + row.insurance), "PRET").id)
    link_payments(session, loan.id, ids, backup=False)


def mirror_of(session, transaction_id):
    """The counterpart on the credit account of a linked bank operation."""
    return reload(session, Transaction, reload(session, Transaction, transaction_id).linked_transaction_id)


def test_an_explicit_link_pairs_a_payment_thirty_days_off(session):
    loan, courant = piscine_paid_from(session)
    pay_on_time(session, loan, courant, range(1, 25))
    late = bank_op(session, courant, date(2026, 12, 8), -318.36, "PRET")
    link_payments(session, loan.id, [late.id], backup=False, installments={late.id: 25})
    assert mirror_of(session, late.id).loan_installment_id == installments(session, loan)[24].id
    kinds = {(c["kind"], c["installment_number"]) for c in loan_checks(session, loan, today=date(2026, 12, 10))}
    assert ("missing", 25) not in kinds and ("date", 25) not in kinds
    assert ("missing", 26) in kinds


def test_explicit_pairing_does_not_steal_an_existing_date_pairing(session):
    loan, courant = piscine_paid_from(session)
    pay_on_time(session, loan, courant, range(1, 25))
    early = bank_op(session, courant, date(2026, 10, 9), -318.36, "PRET")
    link_payments(session, loan.id, [early.id], backup=False, installments={early.id: 25})
    kinds = {(c["kind"], c["installment_number"]) for c in loan_checks(session, loan, today=TODAY)}
    assert not any(number in (24, 25) for _, number in kinds)


def test_a_date_check_remains_for_a_link_without_installment(session):
    loan, courant = piscine_paid_from(session)
    pay_on_time(session, loan, courant, range(1, 25))
    late = bank_op(session, courant, date(2026, 11, 19), -318.36, "PRET")
    link_payments(session, loan.id, [late.id], backup=False)
    assert ("date", 25) in {(c["kind"], c["installment_number"]) for c in loan_checks(session, loan, today=TODAY)}


def test_explicit_link_refuses_an_unknown_or_untracked_installment(session):
    loan, courant = piscine_paid_from(session, start_date=date(2026, 5, 7), start_balance=D("6000"))
    tx = bank_op(session, courant, date(2026, 4, 7), -318.36, "PRET")
    for number in (99, 18):
        with pytest.raises(ValidationError, match="échéance"):
            link_payments(session, loan.id, [tx.id], backup=False, installments={tx.id: number})
    assert not reload(session, Transaction, tx.id).is_transfer


# ---- I-254: installment paid outside the tracked accounts ----

def test_outside_installment_lowers_the_debt_and_counts_as_paid(session):
    loan, courant = piscine_paid_from(session)
    pay_on_time(session, loan, courant, range(1, 25))
    operation = declare_outside(session, loan, 25)
    session.commit()
    sync_loan(session, loan, TODAY)
    row = installments(session, loan)[24]
    stored = reload(session, Transaction, operation.id)
    assert (stored.loan_part, stored.loan_installment_id, stored.category_id) == ("outside", row.id, None)
    assert stored.amount == pytest.approx(float(row.payment + row.insurance)) and stored.date == row.due_date
    assert stored.payee == "Échéance 25/48 - payée ailleurs (compte absent de NovaCompte)"
    assert balance(session, loan.account_id) == pytest.approx(-float(row.remaining))
    assert loan_checks(session, loan, today=TODAY) == []


def test_outside_amount_follows_its_installment(session):
    from backend.schemas import LoanUpdate
    loan, _ = piscine_paid_from(session)
    operation = declare_outside(session, loan, 25)
    session.commit()
    loans_service.update_loan(session, loan.id, LoanUpdate(insurance_monthly=D("6")), today=TODAY)
    row = installments(session, loan)[24]
    assert reload(session, Transaction, operation.id).amount == pytest.approx(float(row.payment + D("6")))


def test_unlink_deletes_an_outside_installment(session):
    loan, _ = piscine_paid_from(session)
    operation = declare_outside(session, loan, 25)
    session.commit()
    unlink_payment(session, loan.id, operation.id)
    assert reload(session, Transaction, operation.id) is None


def test_outside_operation_is_not_uncategorized(session):
    from backend.services.checks import _uncategorized_by_account
    loan, _ = piscine_paid_from(session)
    declare_outside(session, loan, 25)
    session.commit()
    assert all(item.get("account_id") != loan.account_id for item in _uncategorized_by_account(session))


# ---- I-259: installment without statement, its payment still to be found ----

def test_unfound_installment_lowers_the_debt_but_is_not_called_paid(session):
    from backend.services.loans_service import declare_unfound, loan_status
    loan, courant = piscine_paid_from(session)
    pay_on_time(session, loan, courant, range(1, 24))
    declare_outside(session, loan, 24)
    operation = declare_unfound(session, loan, 25)
    session.commit()
    sync_loan(session, loan, TODAY)
    stored = reload(session, Transaction, operation.id)
    assert stored.loan_part == "unfound"
    assert stored.payee == "Échéance 25/48 - relevé manquant, prélèvement à retrouver"
    assert balance(session, loan.account_id) == pytest.approx(-float(installments(session, loan)[24].remaining))
    status = loan_status(session, loan, TODAY)
    assert (status["unfound"], status["elsewhere"], status["checks"]) == ([25], [24], [])


def test_unfound_operation_is_not_uncategorized_and_can_be_undone(session):
    from backend.services.checks import _uncategorized_by_account
    from backend.services.loans_service import declare_unfound
    loan, _ = piscine_paid_from(session)
    operation = declare_unfound(session, loan, 25)
    session.commit()
    assert all(item.get("account_id") != loan.account_id for item in _uncategorized_by_account(session))
    unlink_payment(session, loan.id, operation.id)
    assert reload(session, Transaction, operation.id) is None
