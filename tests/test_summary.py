import calendar
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Person, Transaction
from backend.services import summary
from backend.services.balances import compute_account_balance
from backend.services.month_status import month_status
from backend.services.savings import available_savings


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, name: str, opening_balance=0.0, person_id=None, is_closed=False) -> Account:
    account = Account(
        name=name, person_id=person_id, type="courant", opening_balance=opening_balance,
        opening_date=date(2024, 1, 1), is_closed=is_closed,
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def test_total_net_worth_sums_all_open_account_balances(session: Session):
    account_a = _account(session, "Compte A", opening_balance=100.0)
    account_b = _account(session, "Compte B", opening_balance=50.0)
    _account(session, "Compte ferme", opening_balance=999.0, is_closed=True)
    session.add(Transaction(account_id=account_a.id, date=date(2024, 6, 1), amount=-10.0, raw_payee="X", payee="X"))
    session.commit()

    result = summary.build_summary(session)

    assert result["total_net_worth"] == 140.0


def test_by_account_lists_every_open_account_with_its_balance(session: Session):
    _account(session, "Compte A", opening_balance=100.0)
    _account(session, "Compte ferme", opening_balance=999.0, is_closed=True)

    result = summary.build_summary(session)

    # account_type feeds the Type column and the sort of the "Par compte" block.
    assert result["by_account"] == [
        {"account_id": 1, "account_name": "Compte A", "account_type": "courant", "balance": 100.0}
    ]


def test_by_person_groups_balances_of_accounts_sharing_a_person(session: Session):
    person = Person(name="Gaspard")
    session.add(person)
    session.commit()
    session.refresh(person)
    _account(session, "Compte A", opening_balance=100.0, person_id=person.id)
    _account(session, "Compte B", opening_balance=50.0, person_id=person.id)
    _account(session, "Compte sans personne", opening_balance=20.0)

    result = summary.build_summary(session)

    by_person = {row["person_name"]: row["total_balance"] for row in result["by_person"]}
    assert by_person["Gaspard"] == 150.0
    assert by_person["(sans personne)"] == 20.0


def test_balance_history_has_twelve_monthly_points_ending_at_current_balance(session: Session):
    account = _account(session, "Compte", opening_balance=0.0)
    session.add(Transaction(account_id=account.id, date=date.today(), amount=42.0, raw_payee="X", payee="X"))
    session.commit()

    result = summary.build_summary(session)

    assert len(result["balance_history"]) == 12
    assert result["balance_history"][-1]["balance"] == 42.0


def test_top_categories_limited_to_five_current_month_entries(session: Session):
    account = _account(session, "Compte")
    for i in range(7):
        category = Category(name=f"Cat{i}", kind="depense")
        session.add(category)
        session.commit()
        session.refresh(category)
        session.add(
            Transaction(
                account_id=account.id, date=date.today(), amount=-(i + 1) * 10.0,
                raw_payee="X", payee="X", category_id=category.id,
            )
        )
    session.commit()

    result = summary.build_summary(session)

    assert len(result["top_categories"]) == 5


def test_top_categories_keep_only_expenses(session: Session):
    """A salary is the largest amount of the month but the block lists what was spent."""
    account = _account(session, "Compte")
    salary = Category(name="Salaires", kind="revenu")
    food = Category(name="Alimentation", kind="depense")
    session.add_all([salary, food])
    session.commit()
    session.add_all([
        Transaction(account_id=account.id, date=date.today(), amount=2500.0,
                    raw_payee="PAIE", payee="PAIE", category_id=salary.id),
        Transaction(account_id=account.id, date=date.today(), amount=-80.0,
                    raw_payee="SUPER", payee="SUPER", category_id=food.id),
    ])
    session.commit()

    result = summary.build_summary(session)

    assert [row["label"] for row in result["top_categories"]] == ["Alimentation"]


def test_uncategorized_count_excludes_split_transactions(session: Session):
    account = _account(session, "Compte")
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-1.0, raw_payee="A", payee="A", category_id=None))
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-2.0, raw_payee="B", payee="B", category_id=None, is_split=True))
    session.commit()

    result = summary.build_summary(session)

    assert result["uncategorized_count"] == 1


def test_transfer_suggestions_count_reflects_heuristic_matches(session: Session):
    account_a = _account(session, "Compte A")
    account_b = _account(session, "Compte B")
    session.add(
        Transaction(
            account_id=account_a.id, date=date.today(), amount=-100.0,
            raw_payee="VIR SEPA Vers B", payee="VIR SEPA Vers B", is_transfer=False,
        )
    )
    session.add(
        Transaction(
            account_id=account_b.id, date=date.today(), amount=100.0,
            raw_payee="VIR RECU", payee="VIR RECU", is_transfer=False,
        )
    )
    session.commit()

    result = summary.build_summary(session)

    assert result["transfer_suggestions_count"] == 1


def test_uncategorized_count_excludes_transfers(session: Session):
    account = _account(session, "Compte")
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-1.0, raw_payee="A", payee="A"))
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-2.0, raw_payee="B", payee="B", is_transfer=True))
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-3.0, raw_payee="C", payee="C", is_transfer=True, linked_transaction_id=1))
    session.commit()

    result = summary.build_summary(session)

    assert result["uncategorized_count"] == 1


def test_pending_transfers_count_counts_unlinked_transfers(session: Session):
    account = _account(session, "Compte")
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-1.0, raw_payee="A", payee="A"))
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-2.0, raw_payee="B", payee="B", is_transfer=True))
    session.add(Transaction(account_id=account.id, date=date.today(), amount=-3.0, raw_payee="C", payee="C", is_transfer=True, linked_transaction_id=1))
    session.commit()

    result = summary.build_summary(session)

    assert result["pending_transfers_count"] == 1


def _months_ago(count: int) -> date:
    """The 10th of the month `count` months before the current one."""
    today = date.today()
    index = today.year * 12 + today.month - 1 - count
    return date(index // 12, index % 12 + 1, 10)


def _tx(session: Session, account: Account, amount: float, day: date, **fields) -> None:
    """Record one operation."""
    session.add(Transaction(account_id=account.id, date=day, amount=amount, raw_payee="X", payee="X", **fields))
    session.commit()


def _history(session: Session) -> list[float]:
    """Balances of the 12 points of the Summary curve, oldest first."""
    return [row["balance"] for row in summary.build_summary(session)["balance_history"]]


def test_balance_history_keeps_the_past_of_a_closed_account(session: Session):
    """Moving money out of an account closed since is not a gain (C-261)."""
    closed = _account(session, "Ferme", opening_balance=1000.0, is_closed=True)
    current = _account(session, "Courant")
    moved = _months_ago(3)
    _tx(session, closed, -1000.0, moved, is_transfer=True)
    _tx(session, current, 1000.0, moved, is_transfer=True)
    assert _history(session) == [1000.0] * 12


def test_balance_history_drops_a_closed_account_after_its_last_operation(session: Session):
    closed = _account(session, "Ferme", opening_balance=55.0, is_closed=True)
    _tx(session, closed, -5.0, _months_ago(3))
    assert _history(session) == [55.0] * 8 + [50.0] + [0.0] * 3


def test_balance_history_ignores_an_account_before_its_opening_date(session: Session):
    account = _account(session, "Nouveau", opening_balance=500.0)
    account.opening_date = _months_ago(2)
    session.add(account)
    session.commit()
    assert _history(session) == [0.0] * 9 + [500.0] * 3


def test_balance_history_matches_the_etats_net_worth(session: Session):
    """One rule for both curves: same points, closed account and opening date included."""
    from backend.services.net_worth import net_worth_series

    closed = _account(session, "Ferme", opening_balance=300.0, is_closed=True)
    current = _account(session, "Courant", opening_balance=20.0)
    _tx(session, closed, -100.0, _months_ago(5))
    _tx(session, current, 12.5, _months_ago(1))
    series = net_worth_series(session, _months_ago(11).replace(day=1), date.today(), "total")
    assert _history(session) == [point["total"] for point in series["points"]]


def test_top_categories_count_expense_lines_only_as_the_reports_do(session: Session):
    """An uncategorized salary must not cancel the uncategorized spending, and a negative
    correction of an income category is no expense: the block disagreed with the Etats tab
    and with the expenses of month_status on both."""
    account = _account(session, "Compte")
    salary = Category(name="Salaires", kind="revenu")
    session.add(salary)
    session.commit()
    session.add_all([
        Transaction(account_id=account.id, date=date.today(), amount=3000.0, raw_payee="P", payee="P"),
        Transaction(account_id=account.id, date=date.today(), amount=-500.0, raw_payee="Q", payee="Q"),
        Transaction(account_id=account.id, date=date.today(), amount=-21.0, raw_payee="R", payee="R",
                    category_id=salary.id),
    ])
    session.commit()

    result = summary.build_summary(session)

    assert [(row["label"], row["total"]) for row in result["top_categories"]] == [("(non catégorisé)", -500.0)]
    status = month_status(session)
    assert status["top_expense_categories"] == [{"label": "(non catégorisé)", "total": -500.0}]


def test_operations_dated_in_the_future_do_not_weigh_today(session: Session):
    today = date.today()
    account = _account(session, "Courant", opening_balance=100.0)
    account.availability = "daily"
    session.add(account)
    later_this_month = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    future = [today + timedelta(days=45)]
    if later_this_month > today:
        future.append(later_this_month)
    for day in future:
        session.add(Transaction(account_id=account.id, date=day, amount=-30.0, raw_payee="X", payee="X"))
    session.add(Transaction(account_id=account.id, date=today, amount=5.0, raw_payee="X", payee="X"))
    session.commit()

    result = summary.build_summary(session)

    assert result["total_net_worth"] == 105.0
    assert result["balance_history"][-1]["balance"] == 105.0
    assert [row["balance"] for row in result["by_account"]] == [105.0]
    assert [row["total_balance"] for row in result["by_person"]] == [105.0]
    assert available_savings(session)["daily"]["total"] == 105.0
    # The account itself keeps every operation it holds (Comptes page).
    assert compute_account_balance(session, account) == 105.0 - 30.0 * len(future)


def test_amounts_in_another_currency_are_never_added_to_the_euros(session: Session):
    euros = _account(session, "Courant", opening_balance=100.0)
    dollars = _account(session, "Broker", opening_balance=50.0)
    dollars.currency = "usd"
    dollars.availability = euros.availability = "daily"
    food = Category(name="Courses", kind="depense")
    session.add_all([euros, dollars, food])
    session.commit()
    session.add(Transaction(account_id=dollars.id, date=date.today(), amount=-20.0, raw_payee="X", payee="X",
                            category_id=food.id))
    session.commit()

    result = summary.build_summary(session)

    assert result["total_net_worth"] == 100.0
    assert result["other_currency_totals"] == [{"currency": "USD", "total": 30.0}]
    assert result["balance_history"][-1]["balance"] == 100.0
    assert result["top_categories"] == []
    assert result["by_person"] == [
        {"person_name": "(sans personne)", "total_balance": 100.0},
        {"person_name": "(sans personne)", "total_balance": 30.0, "currency": "USD"},
    ]
    assert [row.get("currency") for row in result["by_account"]] == [None, "usd".upper()]
    daily = available_savings(session)["daily"]
    assert (daily["total"], daily["other_totals"]) == (100.0, {"USD": 30.0})
