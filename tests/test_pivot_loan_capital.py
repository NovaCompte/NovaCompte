"""Capital repaid of loans in the pivot report (include_loan_principal, I-252)."""
from datetime import date

import pytest
from sqlmodel import select

from backend.models import Account, Category, Person, Setting, Transaction
from backend.schemas import PivotParams
from backend.services.loans_service import LOAN_CATEGORY_SETTINGS
from backend.services.pivot import pivot_cell, pivot_to_csv, run_pivot
from backend.services.sankey import run_sankey
from tests.loan_helpers import TODAY, add, bank_op, installment, open_session, pay_all, piscine, piscine_paid_from
from tests.pivot_helpers import section

NOV = {"period": "custom", "date_from": date(2026, 11, 1), "date_to": date(2026, 11, 30)}
INSTALLMENT = 318.36  # installment 25 of the reference loan, insurance included


@pytest.fixture
def session(tmp_path):
    """Session on a throwaway database with the current schema."""
    with open_session(tmp_path) as db_session:
        yield db_session


def params(**overrides) -> PivotParams:
    """November 2026, no columns, then the overrides."""
    return PivotParams(**{**NOV, "columns": "none", **overrides})


def expense_total(result: dict) -> float:
    """Expense section total in display sign, 0 when the section is absent."""
    try:
        return section(result, "expense")["total"]
    except KeyError:
        return 0.0


def rows_by_key(result: dict) -> dict:
    """Expense rows by key."""
    return {row["key"]: row for row in section(result, "expense")["rows"]}


def credits_parent(session) -> int:
    """Id of the parent of the interest category ("Crédits")."""
    interest_id = int(session.get(Setting, LOAN_CATEGORY_SETTINGS["interest"]).value)
    return session.get(Category, interest_id).parent_id


@pytest.fixture
def paid(session):
    """The reference loan paid from a checking account up to TODAY; returns (loan, courant)."""
    loan, courant = piscine_paid_from(session)
    pay_all(session, loan, TODAY)
    return loan, courant


def test_option_off_changes_nothing(session, paid):
    loan, _ = paid
    row = installment(session, loan, 25)
    off = run_pivot(session, params())
    assert off == run_pivot(session, params(include_loan_principal=False))
    assert not any(key.endswith(":capital") for key in rows_by_key(off))
    assert expense_total(off) == pytest.approx(float(row.interest + row.insurance))


def test_expense_total_is_the_whole_installment(session, paid):
    loan, _ = paid
    result = run_pivot(session, params(include_loan_principal=True))
    parent = credits_parent(session)
    rows = rows_by_key(result)
    assert expense_total(result) == pytest.approx(INSTALLMENT)
    assert rows[f"cat:{parent}:capital"]["total"] == pytest.approx(float(installment(session, loan, 25).principal))
    assert rows[f"cat:{parent}:capital"]["label"] == "Capital remboursé"
    assert rows[f"cat:{parent}"]["total"] == pytest.approx(INSTALLMENT)


def test_same_total_whether_credit_account_in_scope_or_not(session, paid):
    loan, courant = paid
    alone = run_pivot(session, params(include_loan_principal=True, account_ids=[courant.id]))
    both = run_pivot(session, params(include_loan_principal=True, account_ids=[courant.id, loan.account_id]))
    assert expense_total(alone) == pytest.approx(INSTALLMENT)
    assert expense_total(both) == pytest.approx(INSTALLMENT)


def test_payment_from_out_of_scope_account_counts_nothing(session):
    me = add(session, Person(name="Gaspard"))
    other = add(session, Person(name="Commun"))
    joint = add(session, Account(name="Joint", type="courant", opening_balance=0.0,
                                 opening_date=date(2024, 1, 1), person_id=other.id))
    loan = piscine(session, paying_account_id=joint.id, person_id=me.id)
    pay_all(session, loan, TODAY)
    off = run_pivot(session, params(person_ids=[me.id]))
    on = run_pivot(session, params(person_ids=[me.id], include_loan_principal=True))
    assert expense_total(off) > 0  # today: the interest follows the credit account
    assert expense_total(on) == 0


def test_whole_installment_dated_on_payment_day(session):
    loan, courant = piscine_paid_from(session)
    from backend.services.loans_service import link_payments
    early = bank_op(session, courant, date(2026, 10, 30), -INSTALLMENT, "PRET")
    link_payments(session, loan.id, [early.id], backup=False)
    result = run_pivot(session, PivotParams(
        period="custom", date_from=date(2026, 10, 1), date_to=date(2026, 11, 30), columns="month",
        include_loan_principal=True, account_ids=[courant.id]))
    values = section(result, "expense")["column_totals"]
    assert values["2026-10"] == pytest.approx(INSTALLMENT)
    assert values["2026-11"] == pytest.approx(0)


def test_excluding_the_credits_category_removes_capital(session, paid):
    result = run_pivot(session, params(include_loan_principal=True, exclude_category_ids=[credits_parent(session)]))
    assert expense_total(result) == 0


def test_rows_account_put_capital_on_the_credit_account(session, paid):
    loan, _ = paid
    result = run_pivot(session, params(include_loan_principal=True, rows="account"))
    assert rows_by_key(result)[f"acct:{loan.account_id}"]["total"] == pytest.approx(INSTALLMENT)


def test_cell_of_capital_lists_the_bank_operation(session, paid):
    loan, courant = paid
    key = f"cat:{credits_parent(session)}:capital"
    cell = pivot_cell(session, params(include_loan_principal=True), key, None, section="expense")
    assert len(cell["items"]) == 1
    item = cell["items"][0]
    bank = session.exec(select(Transaction).where(
        Transaction.account_id == courant.id, Transaction.date == date(2026, 11, 7))).one()
    assert item["transaction_id"] == bank.id
    assert item["category_path"] == "Crédits > Capital remboursé"
    assert item["loan_capital"] == {"loan_id": loan.id, "installment_number": 25, "unmatched": False}


def test_csv_and_compare_include_capital(session, paid):
    result = run_pivot(session, params(include_loan_principal=True, compare="previous_period"))
    assert "Capital remboursé" in pivot_to_csv(result)
    assert section(result, "expense")["compare_total"] == pytest.approx(INSTALLMENT)


def test_sankey_counts_capital(session, paid):
    result = run_sankey(session, params(include_loan_principal=True), direction="expense")
    hub = sum(link["value"] for link in result["links"] if link["source"] == "total")
    assert hub == pytest.approx(INSTALLMENT)


def test_option_ignored_when_transfers_kept(session, paid):
    kept = run_pivot(session, params(exclude_transfers=False))
    assert run_pivot(session, params(exclude_transfers=False, include_loan_principal=True)) == kept


def test_debit_before_loan_integration_counted_once(session, paid):
    _, courant = paid
    debts = add(session, Category(name="Mouvements de dettes", kind="depense"))
    old = bank_op(session, courant, date(2026, 11, 20), -500.0, "ANCIEN PRET")
    old.category_id = debts.id
    add(session, old)
    result = run_pivot(session, params(include_loan_principal=True))
    assert rows_by_key(result)[f"cat:{debts.id}"]["total"] == pytest.approx(500.0)
    assert expense_total(result) == pytest.approx(INSTALLMENT + 500.0)


def test_capital_option_skips_an_outside_installment(session):
    from backend.services.loans_service import declare_outside, sync_loan
    loan, courant = piscine_paid_from(session)
    declare_outside(session, loan, 25)
    session.commit()
    sync_loan(session, loan, TODAY)
    assert expense_total(run_pivot(session, params(include_loan_principal=True))) == 0
