"""Searching a loan's payments, past included (I-254): moving the start back, review, apply."""
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import select

from backend.models import Account, Category, Loan, Transaction
from backend.schemas import InstallmentInput, LoanUpdate
from backend.services.errors import ValidationError
from backend.services.loan_schedule import compute_schedule
from backend.services import loans_service
from backend.services.loan_payments import apply_review, move_start, review_payments, search_payment
from backend.services.loans_service import (
    link_payments, loan_checks, recalibrate, set_bank_schedule, sync_loan, update_loan,
)
from tests.loan_helpers import (
    D, TODAY, add, balance_at, bank_op, installment, installments, open_session, piscine, piscine_paid_from,
)

OLD_START = date(2026, 10, 7)  # due date of installment 24: tracking starts at 25
BANK_FIGURE = D("6950.00")


@pytest.fixture
def session(tmp_path):
    """Session on a throwaway database with the current schema."""
    with open_session(tmp_path) as db_session:
        yield db_session


def reload(session, model, row_id):
    """Fresh copy of a row, bypassing the session cache."""
    session.expire_all()
    return session.get(model, row_id)


def midway(session, **overrides):
    """Piscine tracked from installment 25, the bank giving 6 950,00 left at 07/10/2026."""
    return piscine_paid_from(session, start_date=OLD_START, start_balance=BANK_FIGURE, **overrides)


def pay(session, loan, courant, numbers, shift=0):
    """Debit each installment of ``numbers`` ``shift`` days after its due date and link it explicitly."""
    links = {}
    for row in installments(session, loan):
        if row.number in numbers:
            day = date.fromordinal(row.due_date.toordinal() + shift)
            links[bank_op(session, courant, day, -float(row.payment + row.insurance), "PRET").id] = row.number
    link_payments(session, loan.id, list(links), backup=False, installments=links)


def schedule(session, loan):
    """(number, due date, principal, interest, remaining) of every installment."""
    return [(r.number, r.due_date, r.principal, r.interest, r.remaining) for r in installments(session, loan)]


def test_move_start_to_installment_13(session):
    loan, courant = midway(session)
    before = schedule(session, loan)
    move_start(session, loan, 13)
    session.commit()
    loan = reload(session, Loan, loan.id)
    previous = installment(session, loan, 12)
    credit = session.get(Account, loan.account_id)
    assert (loan.start_date, loan.start_balance) == (previous.due_date, previous.remaining)
    assert (credit.opening_balance, credit.opening_date) == (-float(previous.remaining), previous.due_date)
    assert schedule(session, loan) == before
    assert (loan.recalibrated_on, loan.recalibrated_capital) == (OLD_START, BANK_FIGURE)
    pay(session, loan, courant, range(13, 26))
    assert balance_at(session, loan.account_id, OLD_START) == pytest.approx(-float(BANK_FIGURE))
    assert loan_checks(session, loan, today=TODAY) == []


def test_move_start_to_installment_1_tracks_from_the_origin(session):
    loan, courant = midway(session)
    move_start(session, loan, 1)
    session.commit()
    loan = reload(session, Loan, loan.id)
    credit = session.get(Account, loan.account_id)
    assert (loan.start_date, loan.start_balance) == (None, None)
    assert (credit.opening_balance, credit.opening_date) == (-14000.0, date(2024, 10, 7))
    pay(session, loan, courant, range(1, 26))
    assert loan_checks(session, loan, today=TODAY) == []


def test_a_later_recalibration_stays_the_stored_one(session):
    loan, courant = midway(session)
    recalibrate(session, loan.id, date(2026, 11, 10), D("6600"), today=TODAY)
    move_start(session, loan, 13)
    session.commit()
    stored = reload(session, Loan, loan.id)
    assert (stored.recalibrated_on, stored.recalibrated_capital) == (date(2026, 11, 10), D("6600"))


def test_move_start_must_go_back(session):
    loan, _ = midway(session)
    for number in (25, 30, 0):
        with pytest.raises(ValidationError):
            move_start(session, loan, number)


def origin_rows(loan, keep=lambda r: True):
    """The loan's schedule computed from its origin, as bank table rows."""
    rows = compute_schedule(loan.principal, loan.nominal_rate, loan.first_due_date, loan.term_months,
                            loan.installment, loan.insurance_monthly)
    return [InstallmentInput(due_date=r.due_date, payment=r.payment, principal=r.principal, interest=r.interest,
                             insurance=r.insurance, remaining=r.remaining) for r in rows if keep(r)]


def test_bank_schedule_gap_over_one_euro_is_refused(session):
    loan, _ = midway(session)
    set_bank_schedule(session, loan.id, rows=origin_rows(loan), today=TODAY)
    with pytest.raises(ValidationError, match="tableau"):
        move_start(session, loan, 13)


def test_bank_schedule_without_gap_moves_back(session):
    loan, courant = midway(session)
    set_bank_schedule(session, loan.id, rows=origin_rows(loan), today=TODAY)
    update = reload(session, Loan, loan.id)
    update.start_balance = installment(session, update, 24).remaining
    session.add(update)
    session.commit()
    move_start(session, update, 13)
    session.commit()
    pay(session, update, courant, range(13, 26))
    assert loan_checks(session, update, today=TODAY) == []


def test_nothing_before_a_bank_table_pasted_from_the_start(session):
    loan, _ = midway(session)
    set_bank_schedule(session, loan.id, rows=origin_rows(loan, lambda r: r.number >= 25), today=TODAY)
    with pytest.raises(ValidationError):
        move_start(session, reload(session, Loan, loan.id), 1)


def test_update_loan_after_move_keeps_the_tail(session):
    loan, _ = midway(session)
    before = [(r[0], r[2], r[4]) for r in schedule(session, loan)]
    move_start(session, loan, 13)
    session.commit()
    update_loan(session, loan.id, LoanUpdate(insurance_monthly=D("6")), today=TODAY)
    after = [(r[0], r[2], r[4]) for r in schedule(session, reload(session, Loan, loan.id))]
    assert after == before


# ---- review ----

def debit(session, account, loan, number, shift=0, factor=1.0, category=None):
    """A bank debit for installment ``number``, ``shift`` days after its due date, amount times ``factor``."""
    row = installment(session, loan, number)
    tx = bank_op(session, account, date.fromordinal(row.due_date.toordinal() + shift),
                 round(-float(row.payment + row.insurance) * factor, 2), "ECH PRET")
    if category is not None:
        tx.category_id = category.id
        add(session, tx)
    return tx


def item(review, number):
    """The review item of an installment, past or current."""
    return next(i for i in review["past"] + review["current"] if i["installment_number"] == number)


def lcl_account(session):
    """A second checking account, opened early."""
    return add(session, Account(name="LCL", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)))


def test_review_finds_past_payments_on_two_accounts(session):
    loan, courant = midway(session)
    lcl = lcl_account(session)
    capital = add(session, Category(name="Capital rembourse", kind="transfert"))
    ids = {n: debit(session, lcl if n < 19 else courant, loan, n, category=capital).id for n in range(1, 25)}
    review = review_payments(session, loan.id, today=TODAY)
    assert review["start_number"] == 25
    assert [i["installment_number"] for i in review["past"]] == list(range(1, 25))
    for number in range(1, 25):
        found = item(review, number)
        assert found["status"] == "found"
        assert [c["transaction_id"] for c in found["candidates"]] == [ids[number]]
    candidate = item(review, 13)["candidates"][0]
    assert candidate["account_id"] == lcl.id and candidate["category_path"] == "Capital rembourse"
    assert candidate["reasons"] == []


def test_doubtful_on_amount_and_on_date(session):
    loan, courant = midway(session)
    debit(session, courant, loan, 14, factor=1.037)
    debit(session, courant, loan, 15, shift=12)
    review = review_payments(session, loan.id, today=TODAY)
    assert (item(review, 14)["status"], item(review, 14)["candidates"][0]["reasons"]) == ("doubtful", ["amount"])
    assert (item(review, 15)["status"], item(review, 15)["candidates"][0]["reasons"]) == ("doubtful", ["date"])
    assert item(review, 16)["status"] == "missing"


def test_a_purchase_of_about_the_amount_is_not_proposed(session):
    """The real case: a shop purchase 0.5 % above the installment, among payments with the loan's label."""
    loan, courant = midway(session)
    for number in range(15, 25):
        debit(session, courant, loan, number)
    row = installment(session, loan, 12)
    bank_op(session, courant, row.due_date, round(-float(row.payment + row.insurance) * 1.005, 2), "LEROY MERLIN CARTE 30904145 PAIE")
    review = review_payments(session, loan.id, today=TODAY)
    assert (item(review, 12)["status"], item(review, 12)["candidates"]) == ("missing", [])
    assert item(review, 15)["status"] == "found"


def test_found_asks_for_the_amount_to_the_cent(session):
    loan, courant = midway(session)
    for number in range(15, 25):
        debit(session, courant, loan, number)
    debit(session, courant, loan, 14, factor=1.005)
    review = review_payments(session, loan.id, today=TODAY)
    assert (item(review, 14)["status"], item(review, 14)["candidates"][0]["reasons"]) == ("doubtful", ["amount"])


def test_exact_amount_with_another_label_is_doubtful(session):
    loan, courant = midway(session)
    for number in range(15, 25):
        debit(session, courant, loan, number)
    row = installment(session, loan, 14)
    bank_op(session, courant, row.due_date, -float(row.payment + row.insurance), "CHEQUE 2602959")
    review = review_payments(session, loan.id, today=TODAY)
    assert (item(review, 14)["status"], item(review, 14)["candidates"][0]["reasons"]) == ("doubtful", ["payee"])


def test_the_label_is_learned_from_the_linked_payments(session):
    """One linked payment is enough to know the loan's label, its changing numbers left out."""
    loan, courant = midway(session)
    row = installment(session, loan, 25)
    paid = bank_op(session, courant, row.due_date, -float(row.payment + row.insurance), "ECH PRET:80455000602553330711")
    link_payments(session, loan.id, [paid.id], backup=False)
    for number, payee in ((24, "ECH PRET:80455000602553330710"), (23, "AMAZON EU SARL")):
        due = installment(session, loan, number)
        bank_op(session, courant, due.due_date, -float(due.payment + due.insurance), payee)
    review = review_payments(session, loan.id, today=TODAY)
    assert item(review, 24)["status"] == "found"
    assert (item(review, 23)["status"], item(review, 23)["candidates"][0]["reasons"]) == ("doubtful", ["payee"])


def test_both_labels_are_known_after_a_change_of_bank(session):
    loan, courant = midway(session)
    lcl = lcl_account(session)
    for number in range(10, 25):
        row = installment(session, loan, number)
        bank_op(session, lcl if number < 17 else courant, row.due_date, -float(row.payment + row.insurance),
                "PRLV LCL FINANCEMENT" if number < 17 else "ECH PRET 123")
    review = review_payments(session, loan.id, today=TODAY)
    assert {item(review, n)["status"] for n in range(10, 25)} == {"found"}


def test_a_found_payment_stands_alone(session):
    """A doubtful operation around a found payment is not offered beside it (the choice was left open for it)."""
    loan, courant = midway(session)
    tx = debit(session, courant, loan, 14)
    debit(session, courant, loan, 14, shift=3, factor=1.04)
    review = review_payments(session, loan.id, today=TODAY)
    assert item(review, 14)["status"] == "found"
    assert [c["transaction_id"] for c in item(review, 14)["candidates"]] == [tx.id]


def test_an_operation_is_proposed_for_one_installment_only(session):
    loan, courant = midway(session)
    tx = debit(session, courant, loan, 14, shift=15)  # 15 days after 14, 16 days before 15
    review = review_payments(session, loan.id, today=TODAY)
    holders = [i["installment_number"] for i in review["past"] if any(c["transaction_id"] == tx.id for c in i["candidates"])]
    assert holders == [14]


def test_an_operation_linked_to_another_loan_is_never_proposed(session):
    loan, courant = midway(session)
    other = piscine(session, name="Autre pret", paying_account_id=courant.id)
    tx = debit(session, courant, loan, 20)
    link_payments(session, other.id, [tx.id], backup=False)
    review = review_payments(session, loan.id, today=TODAY)
    assert item(review, 20)["status"] == "missing"


def test_before_history_installments(session):
    loan, courant = midway(session)
    debit(session, courant, loan, 8)
    review = review_payments(session, loan.id, today=TODAY)
    assert review["history_start"] == installment(session, loan, 8).due_date
    assert {item(review, n)["status"] for n in range(1, 8)} == {"before_history"}
    assert item(review, 8)["status"] == "found"


def test_regular_shift_grouped(session):
    loan, courant = midway(session)
    ids = [debit(session, courant, loan, n, shift=8).id for n in range(15, 25)]
    review = review_payments(session, loan.id, today=TODAY)
    assert review["shifts"] == [{"from_number": 15, "to_number": 24, "days": 8, "transaction_ids": ids}]


def test_postponed_hint(session):
    loan, courant = midway(session)
    for number in (17, 19):
        debit(session, courant, loan, number)
    review = review_payments(session, loan.id, today=TODAY)
    assert item(review, 18)["status"] == "missing" and item(review, 18)["postponed_hint"]
    assert not item(review, 16)["postponed_hint"]


def test_current_part_lists_linked_outside_and_missing(session):
    from backend.services.loans_service import declare_outside
    loan, courant = piscine_paid_from(session)
    pay(session, loan, courant, range(1, 24))
    declare_outside(session, loan, 24)
    session.commit()
    review = review_payments(session, loan.id, today=TODAY)
    assert review["past"] == [] and review["start_number"] == 1
    assert item(review, 1)["status"] == "linked" and item(review, 1)["linked"]["account_id"] == courant.id
    assert item(review, 24)["status"] == "outside"
    assert item(review, 25)["status"] == "missing"


def test_search_payment_window_and_filters(session):
    loan, courant = midway(session)
    near = bank_op(session, courant, date(2026, 3, 20), -12.0, "BOULANGERIE")
    bank_op(session, courant, date(2026, 6, 1), -50.0, "TROP LOIN")
    bank_op(session, courant, date(2026, 3, 9), 100.0, "CREDIT")
    found = search_payment(session, loan.id, 17, days=45)  # 17 is due 07/03/2026
    assert [c["transaction_id"] for c in found] == [near.id]


# ---- apply ----

def test_apply_links_declares_and_moves_the_start(session):
    loan, courant = midway(session)
    links = [(debit(session, courant, loan, n, shift=(30 if n == 20 else 0)).id, n) for n in range(13, 24)]
    links.append((debit(session, courant, loan, 25).id, 25))
    result = apply_review(session, loan.id, links, [24], 13, backup=False, today=TODAY)
    stored = reload(session, Loan, loan.id)
    assert result == {"linked": 12, "outside": 1, "unfound": 0, "start_date": installment(session, stored, 12).due_date,
                      "backup": None}
    assert stored.start_date == installment(session, stored, 12).due_date
    assert loan_checks(session, stored, today=TODAY) == []
    review = review_payments(session, loan.id, today=TODAY)
    assert review["start_number"] == 13
    assert {item(review, n)["status"] for n in range(13, 26)} == {"linked", "outside"}


def test_apply_without_start_links_current_installments(session):
    loan, courant = midway(session)
    tx = debit(session, courant, loan, 25)
    result = apply_review(session, loan.id, [(tx.id, 25)], [], None, backup=False, today=TODAY)
    assert (result["linked"], result["start_date"]) == (1, OLD_START)


def unfound_at_20(session):
    """Payments 13 to 25 linked, but installment 20 whose statement is missing."""
    loan, courant = midway(session)
    links = [(debit(session, courant, loan, n).id, n) for n in range(13, 26) if n != 20]
    result = apply_review(session, loan.id, links, [], 13, backup=False, today=TODAY, unfound=[20])
    assert (result["linked"], result["unfound"]) == (12, 1)
    return loan, courant


def test_a_missing_statement_does_not_cut_the_chain(session):
    loan, _ = unfound_at_20(session)
    review = review_payments(session, loan.id, today=TODAY)
    assert review["start_number"] == 13
    entry = item(review, 20)
    assert (entry["status"], entry["candidates"]) == ("unfound", [])
    assert entry["linked"]["transaction_id"]
    assert loan_checks(session, loan, today=TODAY) == []


def test_the_payment_found_later_replaces_the_missing_statement(session):
    loan, courant = unfound_at_20(session)
    held = item(review_payments(session, loan.id, today=TODAY), 20)["linked"]["transaction_id"]
    real = debit(session, courant, loan, 20)
    entry = item(review_payments(session, loan.id, today=TODAY), 20)
    assert (entry["status"], [c["transaction_id"] for c in entry["candidates"]]) == ("found", [real.id])
    apply_review(session, loan.id, [(real.id, 20)], [], None, backup=False, today=TODAY)
    assert reload(session, Transaction, held) is None
    assert item(review_payments(session, loan.id, today=TODAY), 20)["status"] == "linked"
    assert loan_checks(session, loan, today=TODAY) == []


def test_a_missing_statement_may_turn_out_to_be_paid_elsewhere(session):
    loan, _ = unfound_at_20(session)
    with pytest.raises(ValidationError):
        apply_review(session, loan.id, [], [], None, backup=False, today=TODAY, unfound=[20])
    apply_review(session, loan.id, [], [20], None, backup=False, today=TODAY)
    assert item(review_payments(session, loan.id, today=TODAY), 20)["status"] == "outside"
    assert loan_checks(session, loan, today=TODAY) == []


@pytest.mark.parametrize("case", ["same_operation", "two_for_one", "not_due", "gap", "untracked", "already_paid"])
def test_apply_refuses_without_writing(session, case):
    loan, courant = midway(session)
    a, b = debit(session, courant, loan, 13), debit(session, courant, loan, 14)
    paid = debit(session, courant, loan, 25)
    link_payments(session, loan.id, [paid.id], backup=False, installments={paid.id: 25})
    args = {
        "same_operation": ([(a.id, 13), (a.id, 14)], [], 13),
        "two_for_one": ([(a.id, 13), (b.id, 13)], [], 13),
        "not_due": ([(a.id, 26)], [], None),
        "gap": ([(a.id, 13)], [], 13),  # 14 to 24 left unresolved
        "untracked": ([(a.id, 13)], [], None),
        "already_paid": ([(a.id, 25)], [], None),
    }[case]
    before = (reload(session, Loan, loan.id).start_date, len(session.exec(select(Transaction)).all()))
    with pytest.raises(ValidationError):
        apply_review(session, loan.id, *args, backup=False, today=TODAY)
    after = (reload(session, Loan, loan.id).start_date, len(session.exec(select(Transaction)).all()))
    assert after == before and not reload(session, Transaction, a.id).is_transfer


def test_apply_takes_one_backup(session, monkeypatch, tmp_path):
    loan, courant = midway(session)
    db_file = tmp_path / "fake.db"
    db_file.write_bytes(b"x")
    monkeypatch.setattr(loans_service.database, "DB_PATH", db_file)
    monkeypatch.setattr(loans_service.database, "BACKUPS_DIR", tmp_path / "b")
    calls = []
    monkeypatch.setattr(loans_service.backup_service, "create_backup",
                        lambda db, d, label: calls.append(label) or Path("x.db"))
    links = [(debit(session, courant, loan, n).id, n) for n in range(20, 26)]
    result = apply_review(session, loan.id, links, [], 20, today=TODAY)
    assert calls == ["avant rattachement credit Pret piscine"] and result["backup"] == "x.db"


def test_capital_option_after_apply(session):
    from backend.schemas import PivotParams
    from backend.services.pivot import run_pivot
    from tests.pivot_helpers import section
    loan, courant = midway(session)
    links = [(debit(session, courant, loan, n).id, n) for n in range(15, 26)]
    apply_review(session, loan.id, links, [], 15, backup=False, today=TODAY)
    result = run_pivot(session, PivotParams(period="custom", date_from=date(2026, 1, 1), date_to=date(2026, 1, 31),
                                            columns="none", include_loan_principal=True))
    assert section(result, "expense")["total"] == pytest.approx(float(installment(session, loan, 15).payment
                                                                        + installment(session, loan, 15).insurance))
