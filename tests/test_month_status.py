from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Transaction, TransactionSplit
from backend.services.errors import ValidationError
from backend.services.month_status import month_status

TODAY = date(2026, 11, 13)


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'month_status.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _account(session: Session, name: str = "Courant", availability: str | None = "daily") -> Account:
    account = Account(
        name=name, type="courant", opening_date=date(2025, 1, 1), availability=availability
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(session: Session, name: str, kind: str) -> Category:
    category = Category(name=name, kind=kind)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _tx(
    session: Session,
    account: Account,
    day: date,
    amount: float,
    category: Category | None = None,
    payee: str = "X",
    is_transfer: bool = False,
    is_split: bool = False,
) -> Transaction:
    transaction = Transaction(
        account_id=account.id,
        date=day,
        amount=amount,
        raw_payee=payee,
        payee=payee,
        category_id=category.id if category else None,
        is_transfer=is_transfer,
        is_split=is_split,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_saved_is_sum_of_non_transfer_operations(session):
    account = _account(session)
    salary = _category(session, "Salaire", "revenu")
    food = _category(session, "Courses", "depense")
    _tx(session, account, date(2026, 11, 2), 2000.0, salary)
    _tx(session, account, date(2026, 11, 5), -300.25, food)
    _tx(session, account, date(2026, 11, 9), -99.75, food)

    result = month_status(session, "2026-11", today=TODAY)

    assert result["month"] == "2026-11"
    assert result["income"] == 2000.0
    assert result["expenses"] == 400.0
    assert result["saved"] == 1600.0
    assert result["savings_rate"] == 0.8
    assert result["top_expense_categories"] == [{"label": "Courses", "total": -400.0}]


def test_linked_transfer_excluded_from_saved_and_counted_in_transfers_to_savings(session):
    checking = _account(session, "Courant", "daily")
    livret = _account(session, "Livret A", "immediate")
    salary = _category(session, "Salaire", "revenu")
    _tx(session, checking, date(2026, 11, 2), 1000.0, salary)
    out = _tx(session, checking, date(2026, 11, 10), -200.0, is_transfer=True)
    into = _tx(session, livret, date(2026, 11, 10), 200.0, is_transfer=True)
    out.linked_transaction_id = into.id
    into.linked_transaction_id = out.id
    session.add(out)
    session.add(into)
    session.commit()

    result = month_status(session, "2026-11", today=TODAY)

    assert result["saved"] == 1000.0
    assert result["expenses"] == 0.0
    assert result["transfers_to_savings"] == {"immediate": 200.0, "locked": 0.0, "invested": 0.0}


def test_unlinked_transfer_counts_as_expense_and_raises_warning(session):
    checking = _account(session, "Courant", "daily")
    livret = _account(session, "Livret A", "immediate")
    salary = _category(session, "Salaire", "revenu")
    _tx(session, checking, date(2026, 11, 2), 1000.0, salary)
    _tx(session, checking, date(2026, 11, 10), -200.0, payee="VIR Livret A")
    _tx(session, livret, date(2026, 11, 11), 200.0, payee="Depot")

    result = month_status(session, "2026-11", today=TODAY)

    assert result["warnings"]["unlinked_transfer_suspects"] == 1
    assert any("virements probables non liés" in m for m in result["warnings"]["messages"])
    assert result["transfers_to_savings"]["immediate"] == 0.0


def test_unlinked_transfer_suspect_outside_month_is_not_counted(session):
    checking = _account(session, "Courant", "daily")
    livret = _account(session, "Livret A", "immediate")
    _tx(session, checking, date(2026, 10, 10), -200.0, payee="VIR Livret A")
    _tx(session, livret, date(2026, 10, 11), 200.0, payee="Depot")

    result = month_status(session, "2026-11", today=TODAY)

    assert result["warnings"]["unlinked_transfer_suspects"] == 0
    assert result["warnings"]["messages"] == []


def test_expense_category_with_positive_refund_stays_expense_kind(session):
    account = _account(session)
    food = _category(session, "Courses", "depense")
    _tx(session, account, date(2026, 11, 5), -50.0, food)
    _tx(session, account, date(2026, 11, 6), 10.0, food)

    result = month_status(session, "2026-11", today=TODAY)

    assert result["expenses"] == 40.0
    assert result["income"] == 0.0
    assert result["saved"] == -40.0
    assert result["savings_rate"] is None


def test_uncategorized_classified_by_sign_and_warned(session):
    account = _account(session)
    _tx(session, account, date(2026, 11, 5), 100.0)
    _tx(session, account, date(2026, 11, 6), -30.0)

    result = month_status(session, "2026-11", today=TODAY)

    assert result["income"] == 100.0
    assert result["expenses"] == 30.0
    assert result["warnings"]["uncategorized_count"] == 2
    assert any("2 transactions non catégorisées" in m for m in result["warnings"]["messages"])


def test_split_transaction_counted_per_part_kind(session):
    account = _account(session)
    food = _category(session, "Courses", "depense")
    salary = _category(session, "Salaire", "revenu")
    parent = _tx(session, account, date(2026, 11, 5), 70.0, is_split=True)
    session.add(TransactionSplit(transaction_id=parent.id, category_id=salary.id, amount=100.0))
    session.add(TransactionSplit(transaction_id=parent.id, category_id=food.id, amount=-30.0))
    session.add(TransactionSplit(transaction_id=parent.id, category_id=None, amount=0.0))
    session.commit()

    result = month_status(session, "2026-11", today=TODAY)

    assert result["income"] == 100.0
    assert result["expenses"] == 30.0
    assert result["saved"] == 70.0
    assert result["warnings"]["uncategorized_count"] == 1
    assert result["top_expense_categories"] == [{"label": "Courses", "total": -30.0}]


def test_split_transaction_without_rows_is_classified_as_whole(session):
    account = _account(session)
    food = _category(session, "Courses", "depense")
    _tx(session, account, date(2026, 11, 5), -20.0, food, is_split=True)

    result = month_status(session, "2026-11", today=TODAY)

    assert result["expenses"] == 20.0
    assert result["warnings"]["uncategorized_count"] == 0


def test_previous_month_in_january_is_december_of_previous_year(session):
    account = _account(session)
    salary = _category(session, "Salaire", "revenu")
    food = _category(session, "Courses", "depense")
    _tx(session, account, date(2025, 12, 31), 500.0, salary)
    _tx(session, account, date(2025, 12, 1), -120.0, food)
    _tx(session, account, date(2026, 1, 3), 10.0, salary)

    result = month_status(session, "2026-01", today=TODAY)

    assert result["previous"] == {
        "month": "2025-12",
        "income": 500.0,
        "expenses": 120.0,
        "saved": 380.0,
    }
    assert result["income"] == 10.0


def test_month_defaults_to_month_of_today(session):
    result = month_status(session, today=date(2026, 3, 15))

    assert result["month"] == "2026-03"
    assert result["previous"]["month"] == "2026-02"


def test_empty_month_has_zeros_and_none_rate(session):
    result = month_status(session, "2026-11", today=TODAY)

    assert result["income"] == 0.0
    assert result["expenses"] == 0.0
    assert result["saved"] == 0.0
    assert result["savings_rate"] is None
    assert result["transfers_to_savings"] == {"immediate": 0.0, "locked": 0.0, "invested": 0.0}
    assert result["top_expense_categories"] == []
    assert result["warnings"] == {
        "uncategorized_count": 0,
        "unlinked_transfer_suspects": 0,
        "messages": [],
    }


def test_top_expense_categories_limited_to_five_sorted_by_total(session):
    account = _account(session)
    for index in range(7):
        category = _category(session, f"Cat{index}", "depense")
        _tx(session, account, date(2026, 11, 5), -(10.0 * (index + 1)), category)

    result = month_status(session, "2026-11", today=TODAY)

    assert [row["label"] for row in result["top_expense_categories"]] == [
        "Cat6", "Cat5", "Cat4", "Cat3", "Cat2",
    ]
    assert result["top_expense_categories"][0]["total"] == -70.0


@pytest.mark.parametrize("bad", ["2026-13", "2026-00", "abc", "2026-1", "2026/11", ""])
def test_invalid_month_raises_validation_error(session, bad):
    with pytest.raises(ValidationError, match="Mois invalide"):
        month_status(session, bad, today=TODAY)


def test_transfer_kind_category_is_neither_income_nor_expense(session):
    """A loan received in a "transfert" category stays out of income, saved and the top 5."""
    account = _account(session)
    salary = _category(session, "Salaire", "revenu")
    borrowed = _category(session, "Capital emprunté", "transfert")
    repaid = _category(session, "Capital remboursé", "transfert")
    _tx(session, account, date(2026, 11, 2), 2000.0, salary)
    _tx(session, account, date(2026, 11, 3), 14000.0, borrowed)
    _tx(session, account, date(2026, 11, 4), -460.0, repaid)

    result = month_status(session, "2026-11", today=TODAY)

    assert result["income"] == 2000.0
    assert result["expenses"] == 0.0
    assert result["saved"] == 2000.0
    assert result["top_expense_categories"] == []


def test_a_transfer_between_two_savings_accounts_is_not_new_savings(session):
    checking = _account(session, "Courant")
    livret = _account(session, "Livret", availability="immediate")
    pea = _account(session, "PEA", availability="invested")
    # Linked pair livret -> PEA, then a pending one seen from the LDD side.
    out = _tx(session, livret, date(2026, 11, 3), -500.0, is_transfer=True)
    into = _tx(session, pea, date(2026, 11, 3), 500.0, is_transfer=True)
    out.linked_transaction_id, into.linked_transaction_id = into.id, out.id
    pending = _tx(session, pea, date(2026, 11, 4), 70.0, is_transfer=True)
    pending.transfer_target_account_id = livret.id
    # Real new savings: checking -> livret.
    left = _tx(session, checking, date(2026, 11, 5), -200.0, is_transfer=True)
    right = _tx(session, livret, date(2026, 11, 5), 200.0, is_transfer=True)
    left.linked_transaction_id, right.linked_transaction_id = right.id, left.id
    session.add_all([out, into, pending, left, right])
    session.commit()

    result = month_status(session, "2026-11", today=TODAY)

    assert result["transfers_to_savings"] == {"immediate": 200.0, "locked": 0.0, "invested": 0.0}
