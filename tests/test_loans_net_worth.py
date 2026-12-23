"""Loan share (quotite) in net-worth figures, and debt accounts kept out of savings."""
from datetime import date, timedelta

import pytest

from backend.models import Account
from backend.services.loans_service import share_by_account
from backend.services.net_worth import net_worth_series
from backend.services.savings import available_savings
from backend.services.summary import build_summary
from tests.loan_helpers import D, add, open_session, piscine


@pytest.fixture
def session(tmp_path):
    """A throwaway database."""
    with open_session(tmp_path) as db:
        yield db


def _loan(session, **overrides):
    """A 8000 loan whose first installment is still ahead (no operation generated)."""
    fields = dict(name="Pret test", principal=D("8000"), first_due_date=date.today() + timedelta(days=10),
                  term_months=12, nominal_rate=D("0"), insurance_monthly=D("0"))
    fields.update(overrides)
    return piscine(session, **fields)


def _courant(session):
    """A checking account holding 10000."""
    return add(session, Account(name="Courant", type="courant", opening_balance=10000.0,
                                opening_date=date(2020, 1, 1)))


def test_half_share_counts_half_the_debt_in_net_worth(session):
    _courant(session)
    loan = _loan(session, share=D("0.5"))
    summary = build_summary(session)
    assert summary["total_net_worth"] == pytest.approx(6000.0)
    by_account = {a["account_name"]: a["balance"] for a in summary["by_account"]}
    assert by_account[session.get(Account, loan.account_id).name] == pytest.approx(-8000.0)
    assert sum(p["total_balance"] for p in summary["by_person"]) == pytest.approx(6000.0)
    assert summary["balance_history"][-1]["balance"] == pytest.approx(6000.0)


def test_share_by_account_only_lists_shares_other_than_one(session):
    _courant(session)
    full = _loan(session, name="Entier")
    half = _loan(session, name="Moitie", share=D("0.5"))
    assert share_by_account(session) == {half.account_id: 0.5}
    assert full.account_id not in share_by_account(session)


def test_net_worth_series_applies_the_share(session):
    _courant(session)
    loan = _loan(session, share=D("0.5"))
    today = date.today()
    start = date(today.year, today.month, 1)
    for group_by in ("total", "account"):
        result = net_worth_series(session, start, today, group_by)
        assert result["points"][-1]["total"] == pytest.approx(6000.0)
    by_account = net_worth_series(session, start, today, "account")["points"][-1]["values"]
    assert by_account[f"acct:{loan.account_id}"] == pytest.approx(-4000.0)


def test_tracked_separately_loan_is_out_of_net_worth(session):
    _courant(session)
    _loan(session, tracked_separately=True)
    assert build_summary(session)["total_net_worth"] == pytest.approx(10000.0)


def test_debt_accounts_are_not_savings_nor_unspecified(session):
    _courant(session)
    loan = _loan(session)
    result = available_savings(session)
    assert all(e["id"] != loan.account_id for e in result["unspecified_accounts"])
    for group in ("daily", "immediate", "locked", "invested"):
        assert all(e["id"] != loan.account_id for e in result[group]["accounts"])


# ---- I4: the readers of balances bring the generated operations up to date ----

def _loan_left_since_creation(session):
    """A loan created 200 days ago and never read since: its due installments have no operation yet.

    Returns (loan, expected balance of its credit account once the operations are generated).
    """
    from backend.schemas import LoanCreate
    from backend.services.loans_service import create_loan
    from tests.loan_helpers import installments
    first_due = date.today() - timedelta(days=200)
    loan = create_loan(session, LoanCreate(
        name="Pret ancien", kind="autre", principal=D("12000"), nominal_rate=D("6"), first_due_date=first_due,
        term_months=24, insurance_monthly=D("10")), today=first_due - timedelta(days=1))
    due = [row for row in installments(session, loan) if row.due_date <= date.today()]
    assert len(due) >= 6
    expected = -12000.0 - float(sum(row.interest + row.insurance for row in due))
    return loan, expected


def _summary_balance(session, account_id):
    """Balance of an account in the Summary payload."""
    return next(a["balance"] for a in build_summary(session)["by_account"] if a["account_id"] == account_id)


def _net_worth_balance(session, account_id):
    """Balance of an account at the last point of the Etats net worth series."""
    today = date.today()
    points = net_worth_series(session, date(today.year, today.month, 1), today, "account")["points"]
    return points[-1]["values"][f"acct:{account_id}"]


def _balances_balance(session, account_id):
    """Balance of an account in GET /accounts/balances (accounts_service.list_balances)."""
    from backend.services import accounts_service
    return accounts_service.list_balances(session)[account_id]


def _account_balance(session, account_id):
    """Balance of one account (GET /accounts/{id}/balance, MCP list_accounts)."""
    from backend.services import accounts_service
    return accounts_service.get_account_balance(session, account_id)


@pytest.mark.parametrize("reader", [_summary_balance, _net_worth_balance, _balances_balance, _account_balance])
def test_due_installments_show_without_opening_the_credits_tab(session, reader):
    loan, expected = _loan_left_since_creation(session)
    assert reader(session, loan.account_id) == pytest.approx(expected)
