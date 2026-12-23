"""Loans service: create, generate interest and insurance, status, delete."""
import threading
from datetime import date

import pytest
from sqlmodel import Session, select

from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    Loan,
    LoanInstallment,
    Rule,
    Setting,
    Transaction,
    TransactionSplit,
    TransferDismissal,
)
from backend.schemas import LoanCreate, LoanUpdate
from backend.services import accounts_service, loans_service, transfer_matcher
from backend.services.errors import ConflictError, NotFoundError, ValidationError
from backend.services.loans_service import (
    create_loan, delete_loan, ensure_loan_categories, get_loan, list_loans_status, loan_detail,
    loan_status, sync_loan, sync_once_a_day, update_loan,
)
from tests.loan_helpers import (
    D, TODAY, add, generated_ops, generated_ops_count, installment, installments, open_session, piscine,
)


@pytest.fixture
def session(tmp_path):
    """Session on a throwaway database with the current schema."""
    with open_session(tmp_path) as db_session:
        yield db_session


def test_create_from_origin_opens_the_credit_account(session):
    loan = piscine(session)
    account = session.get(Account, loan.account_id)
    assert (account.type, account.availability) == ("credit", "debt")
    assert account.opening_balance == -14000.0 and account.opening_date == date(2024, 10, 7)
    assert loan.installment == D("312.64") and len(installments(session, loan)) == 48


def test_due_installments_generate_interest_and_insurance(session):
    loan = piscine(session)
    generated = generated_ops(session, loan)
    assert len(generated) == 25 * 2
    first = next(t for t in generated if t.loan_part == "interest")
    assert first.amount == -40.19 and first.date == date(2024, 11, 7)
    assert first.payee == "Échéance 1/48 - intérêts" and first.category_source == "loan"
    insurance = next(t for t in generated if t.loan_part == "insurance")
    assert insurance.amount == -5.72 and insurance.payee == "Échéance 1/48 - assurance"
    interest_id, insurance_id = ensure_loan_categories(session)
    assert (first.category_id, insurance.category_id) == (interest_id, insurance_id)


def test_categories_are_found_again_not_duplicated(session):
    first = ensure_loan_categories(session)
    assert ensure_loan_categories(session) == first
    names = {c.name for c in session.exec(select(Category)).all()}
    assert {"Crédits", "Intérêts d'emprunt", "Assurance emprunteur"} <= names


def test_renamed_and_moved_categories_keep_their_operations(session):
    """C-233: the categories are remembered by id, a rename or a move no longer recreates them."""
    loan = piscine(session)
    interest_id, insurance_id = ensure_loan_categories(session)
    family = add(session, Category(name="Maison", kind="depense"))
    interest = session.get(Category, interest_id)
    interest.name = "Intérêts des prêts"
    insurance = session.get(Category, insurance_id)
    insurance.name, insurance.parent_id = "Assurance des prêts", family.id
    parent = session.get(Category, interest.parent_id)
    parent.name = "Emprunts"
    session.add_all([interest, insurance, parent])
    session.commit()
    count = len(session.exec(select(Category)).all())

    sync_loan(session, loan, today=TODAY)

    assert ensure_loan_categories(session) == (interest_id, insurance_id)
    assert len(session.exec(select(Category)).all()) == count, "nothing recreated"
    parts = {(t.loan_part, t.category_id) for t in generated_ops(session, loan)}
    assert parts == {("interest", interest_id), ("insurance", insurance_id)}


def test_base_from_before_c233_takes_the_category_holding_the_operations(session):
    """No stored id yet: the category already holding the generated operations is kept, even renamed."""
    loan = piscine(session)
    interest_id, insurance_id = ensure_loan_categories(session)
    for key in ("loans_interest_category_id", "loans_insurance_category_id"):
        session.delete(session.get(Setting, key))
    renamed = session.get(Category, interest_id)
    renamed.name = "Intérêts (renommée avant C-233)"
    session.add(renamed)
    session.commit()

    assert ensure_loan_categories(session) == (interest_id, insurance_id)
    assert session.get(Setting, "loans_interest_category_id").value == str(interest_id)
    sync_loan(session, loan, today=TODAY)
    assert {t.category_id for t in generated_ops(session, loan) if t.loan_part == "interest"} == {interest_id}


def test_a_deleted_category_is_recreated_and_remembered(session):
    interest_id, _ = ensure_loan_categories(session)
    session.delete(session.get(Category, interest_id))
    session.commit()

    new_id, _ = ensure_loan_categories(session)

    assert new_id != interest_id and session.get(Category, new_id).name == "Intérêts d'emprunt"
    assert session.get(Setting, "loans_interest_category_id").value == str(new_id)


def test_sync_is_idempotent_and_repairs_hand_edits(session):
    loan = piscine(session)
    victim = generated_ops(session, loan)[0]
    session.delete(victim)
    edited = generated_ops(session, loan)[3]
    edited.amount = -1.0
    session.add(edited)
    session.commit()
    sync_loan(session, loan, today=TODAY)
    sync_loan(session, loan, today=TODAY)
    ops = generated_ops(session, loan)
    assert len(ops) == 50
    assert all(t.amount in (-5.72,) or t.amount < -1.0 for t in ops)


def test_sync_removes_operations_of_installments_not_yet_due(session):
    loan = piscine(session)
    sync_loan(session, loan, today=date(2025, 1, 1))
    assert len(generated_ops(session, loan)) == 2 * 2


def test_adjustments_are_left_alone(session):
    loan = piscine(session)
    add(session, Transaction(account_id=loan.account_id, date=TODAY, amount=-0.5, raw_payee="Ajustement",
                             payee="Ajustement", loan_part="adjustment"))
    sync_loan(session, loan, today=TODAY)
    assert len([t for t in generated_ops(session, loan) if t.loan_part == "adjustment"]) == 1


def test_start_midway_uses_the_known_balance(session):
    loan = piscine(session, start_date=date(2026, 10, 23), start_balance=D("7240.75"))
    account = session.get(Account, loan.account_id)
    assert account.opening_balance == -7240.75 and account.opening_date == date(2026, 10, 23)
    assert len(generated_ops(session, loan)) == 2
    assert installment(session, loan, 25).interest == D("20.79")
    assert installment(session, loan, 25).remaining == D("6948.90")
    assert len(installments(session, loan)) == 48


def test_status_without_payments(session):
    status = loan_status(session, piscine(session), today=TODAY)
    assert status["next_installment"]["due_date"] == date(2026, 12, 7)
    assert status["next_installment"]["amount"] == D("318.36")
    assert status["end_date"] == date(2028, 10, 7)
    assert {c["kind"] for c in status["checks"]} == {"missing", "balance"}
    assert status["installment_gap"] == D("0")
    assert status["remaining"] == installment(session, session.get(Loan, status["loan_id"]), 25).remaining
    assert status["interest_paid"] + status["interest_remaining"] <= status["total_cost"]


def test_installment_gap_is_reported(session):
    loan = piscine(session, installment=D("313.00"))
    assert loan_status(session, loan, today=TODAY)["installment_gap"] == D("0.36")


def test_tracked_separately_follows_the_paying_account(session):
    joint = add(session, Account(name="Commun", type="courant", tracked_separately=True,
                                 opening_date=date(2020, 1, 1)))
    loan = piscine(session, paying_account_id=joint.id)
    assert session.get(Account, loan.account_id).tracked_separately is True
    other = piscine(session, name="Autre", tracked_separately=False, paying_account_id=joint.id)
    assert session.get(Account, other.account_id).tracked_separately is False
    assert session.get(Account, piscine(session, name="Seul").account_id).tracked_separately is False


def test_account_with_a_loan_cannot_be_deleted_but_the_loan_can(session):
    loan = piscine(session)
    with pytest.raises(ConflictError) as error:
        accounts_service.delete_account(session, loan.account_id)
    assert "onglet Crédits" in str(error.value)
    delete_loan(session, loan.id)
    assert session.get(Account, loan.account_id) is None and generated_ops_count(session) == 0
    assert session.get(Loan, loan.id) is None
    assert session.exec(select(LoanInstallment)).first() is None


def test_delete_releases_linked_payments(session):
    bank = add(session, Account(name="Courant", type="courant", opening_date=date(2020, 1, 1)))
    loan = piscine(session, paying_account_id=bank.id)
    payment = add(session, Transaction(account_id=bank.id, date=date(2024, 11, 7), amount=-312.64,
                                       raw_payee="PRLV PRET", payee="PRLV PRET"))
    transfer_matcher.assign_transfer(session, payment.id, loan.account_id, create_mirror=True)
    pending = add(session, Transaction(account_id=bank.id, date=date(2024, 12, 7), amount=-312.64,
                                       raw_payee="PRLV PRET 2", payee="PRLV PRET 2"))
    transfer_matcher.assign_transfer(session, pending.id, loan.account_id)
    delete_loan(session, loan.id)
    session.expire_all()
    kept = session.get(Transaction, payment.id)
    assert kept.is_transfer is False and kept.linked_transaction_id is None
    assert session.get(Transaction, pending.id).transfer_target_account_id is None
    assert session.get(Account, loan.account_id) is None
    assert len(session.exec(select(Transaction)).all()) == 2


def test_read_sync_runs_once_a_day(session):
    loan = piscine(session)
    victim = generated_ops(session, loan)[0]
    session.delete(victim)
    session.commit()
    rows = list_loans_status(session, today=TODAY)
    assert len(rows) == 1 and len(generated_ops(session, loan)) == 50
    assert session.get(Setting, "loans_synced_on").value == "2026-11-20"
    session.delete(generated_ops(session, loan)[0])
    session.commit()
    list_loans_status(session, today=TODAY)
    assert len(generated_ops(session, loan)) == 49
    detail = loan_detail(session, loan.id, today=date(2026, 11, 21))
    assert len(generated_ops(session, loan)) == 50
    assert set(detail) == {"loan", "status", "installments"} and len(detail["installments"]) == 48


def test_get_loan_unknown(session):
    with pytest.raises(NotFoundError):
        get_loan(session, 999)


@pytest.mark.parametrize("overrides", [
    {"principal": D("0")}, {"principal": D("-5")}, {"nominal_rate": D("-1")}, {"term_months": 0},
    {"share": D("0")}, {"share": D("1.5")}, {"start_date": date(2026, 10, 23)},
    {"start_balance": D("7000")}, {"paying_account_id": 999}, {"insurance_monthly": D("-1")},
    {"start_date": date(2026, 10, 23), "start_balance": D("0")}, {"term_months": 601},
])
def test_validation(session, overrides):
    with pytest.raises(ValidationError):
        piscine(session, **overrides)
    assert session.exec(select(Account)).first() is None


def test_zero_rate_and_insufficient_installment(session):
    loan = piscine(session, nominal_rate=D("0"), term_months=10, principal=D("1000"), insurance_monthly=D("0"))
    assert loan.installment == D("100.00")
    assert all(t.loan_part != "interest" for t in generated_ops(session, loan))
    with pytest.raises(ValidationError):
        piscine(session, installment=D("10"))


def test_delete_is_refused_without_any_write_when_a_rule_targets_the_account(session):
    loan = piscine(session)
    add(session, Rule(field="payee", match_type="contient", pattern="PRET", transfer_account_id=loan.account_id))
    before = (len(generated_ops(session, loan)), len(installments(session, loan)))
    with pytest.raises(ConflictError) as error:
        delete_loan(session, loan.id)
    assert "règle" in str(error.value)
    session.expire_all()
    assert session.get(Loan, loan.id) is not None and session.get(Account, loan.account_id) is not None
    assert (len(generated_ops(session, loan)), len(installments(session, loan))) == before


def test_an_absurd_number_is_a_french_refusal_not_a_decimal_error(session):
    from backend.services.loans_service import recalibrate
    with pytest.raises(ValidationError) as refused:
        create_loan(session, LoanCreate(name="Absurde", kind="consommation", principal=D("1e30"),
                                        nominal_rate=D("3"), first_due_date=date(2024, 11, 7), term_months=12),
                    today=TODAY)
    assert "illisible ou trop grand" in refused.value.message_fr
    loan = piscine(session)
    with pytest.raises(ValidationError):
        recalibrate(session, loan.id, date(2025, 1, 1), D("1e30"), today=TODAY)


def test_a_term_over_fifty_years_is_refused_in_french(session):
    """M2: the term is capped at 600 months."""
    with pytest.raises(ValidationError, match="600"):
        piscine(session, term_months=601)


def test_the_type_and_availability_of_a_loan_account_cannot_change(session):
    """M8: a credit account carrying a loan keeps type credit and availability debt (REST, MCP, screen)."""
    loan = piscine(session)
    with pytest.raises(ValidationError, match="crédit"):
        accounts_service.patch_account(session, loan.account_id, type="courant")
    with pytest.raises(ValidationError, match="crédit"):
        accounts_service.patch_account(session, loan.account_id, availability="daily")
    session.expire_all()
    account = session.get(Account, loan.account_id)
    assert (account.type, account.availability) == ("credit", "debt")
    # The other fields still change.
    accounts_service.patch_account(session, loan.account_id, name="Piscine", is_closed=True)
    assert session.get(Account, loan.account_id).name == "Piscine"


def test_two_reads_at_the_same_time_write_the_due_operations_once(tmp_path, monkeypatch):
    """C-216: the Summary and the balances open together and both synchronise the loans."""
    with open_session(tmp_path) as db_session:
        piscine(db_session)
        for operation in db_session.exec(select(Transaction)).all():
            db_session.delete(operation)
        db_session.commit()
        engine = db_session.get_bind()
    # Holds each sync between its read and its write, long enough for the other one to read too.
    both_read = threading.Barrier(2, timeout=1)
    wanted_operations = loans_service._wanted_operations

    def wanted_after_the_other_read(*args):
        try:
            both_read.wait()
        except threading.BrokenBarrierError:
            pass
        return wanted_operations(*args)

    monkeypatch.setattr(loans_service, "_wanted_operations", wanted_after_the_other_read)
    errors = []

    def read():
        try:
            with Session(engine) as other:
                sync_once_a_day(other, TODAY)
        except Exception as error:  # reported below: an exception in a thread fails nothing by itself
            errors.append(error)

    threads = [threading.Thread(target=read) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    with Session(engine) as check:
        assert generated_ops_count(check) == 25 * 2


def test_delete_leaves_nothing_pointing_at_a_deleted_operation(session):
    """A line typed by hand on the credit account takes its parts and proposals with it."""
    bank = add(session, Account(name="Courant", type="courant", opening_date=date(2020, 1, 1)))
    loan = piscine(session, paying_account_id=bank.id)
    category = Category(name="Frais", kind="depense")
    session.add(category)
    session.commit()
    typed = Transaction(account_id=loan.account_id, date=date(2026, 2, 1), amount=-12.0, raw_payee="Frais",
                        payee="Frais", is_split=True)
    other = Transaction(account_id=bank.id, date=date(2026, 2, 1), amount=12.0, raw_payee="Autre", payee="Autre")
    session.add_all([typed, other])
    session.commit()
    session.add_all([
        TransactionSplit(transaction_id=typed.id, category_id=category.id, amount=-12.0),
        CategorySuggestion(transaction_id=typed.id, category_id=category.id),
        TransferDismissal(first_id=min(typed.id, other.id), second_id=max(typed.id, other.id)),
    ])
    session.commit()

    delete_loan(session, loan.id)

    for model in (TransactionSplit, CategorySuggestion, TransferDismissal):
        assert session.exec(select(model)).all() == [], model.__name__
