from datetime import date
from pathlib import Path
from typing import Optional

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Transaction, TransactionSplit
from backend.services.report_lines import ReportLine, line_direction, load_lines

START = date(2024, 3, 1)
END = date(2024, 3, 31)


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, name: str = "Compte") -> Account:
    account = Account(name=name, type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(session: Session, name: str, kind: str = "depense") -> Category:
    category = Category(name=name, kind=kind)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _txn(
    session: Session,
    account_id: int,
    on: date,
    amount: float,
    *,
    category_id: Optional[int] = None,
    memo: Optional[str] = None,
    is_split: bool = False,
    is_transfer: bool = False,
) -> Transaction:
    transaction = Transaction(
        account_id=account_id, date=on, amount=amount, raw_payee="RAW", payee="Payee",
        category_id=category_id, memo=memo, is_split=is_split, is_transfer=is_transfer,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _part(
    session: Session, transaction_id: int, category_id: Optional[int], amount: float,
    memo: Optional[str] = None,
) -> TransactionSplit:
    split = TransactionSplit(
        transaction_id=transaction_id, category_id=category_id, amount=amount, memo=memo
    )
    session.add(split)
    session.commit()
    session.refresh(split)
    return split


def test_load_lines_bounds_inclusive(session: Session):
    account = _account(session)
    _txn(session, account.id, date(2024, 2, 29), -1.0)
    _txn(session, account.id, START, -2.0)
    _txn(session, account.id, END, -3.0)
    _txn(session, account.id, date(2024, 4, 1), -4.0)

    lines = load_lines(session, START, END)

    assert sorted(line.amount for line in lines) == [-3.0, -2.0]


def test_load_lines_explodes_split_parts(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    home = _category(session, "Maison")
    transaction = _txn(session, account.id, date(2024, 3, 10), -100.0, is_split=True)
    part_food = _part(session, transaction.id, food.id, -60.0)
    part_home = _part(session, transaction.id, home.id, -40.0)

    lines = load_lines(session, START, END)

    assert len(lines) == 2
    assert {line.split_id for line in lines} == {part_food.id, part_home.id}
    assert {line.category_id for line in lines} == {food.id, home.id}
    assert all(line.transaction_id == transaction.id for line in lines)
    assert sum(line.amount for line in lines) == pytest.approx(-100.0)


def test_split_part_memo_falls_back_to_transaction_memo(session: Session):
    account = _account(session)
    transaction = _txn(session, account.id, date(2024, 3, 10), -100.0, memo="Courses", is_split=True)
    _part(session, transaction.id, None, -60.0, memo="Part A")
    _part(session, transaction.id, None, -40.0)

    lines = load_lines(session, START, END)

    assert sorted(line.memo for line in lines) == ["Courses", "Part A"]


def test_split_without_parts_kept_whole(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    transaction = _txn(
        session, account.id, date(2024, 3, 10), -25.0, category_id=food.id, is_split=True
    )

    lines = load_lines(session, START, END)

    assert len(lines) == 1
    assert lines[0].split_id is None
    assert lines[0].transaction_id == transaction.id
    assert lines[0].category_id == food.id
    assert lines[0].amount == -25.0


def test_explode_false_one_line_per_transaction(session: Session):
    account = _account(session)
    food = _category(session, "Alimentation")
    home = _category(session, "Maison")
    transaction = _txn(session, account.id, date(2024, 3, 10), -100.0, is_split=True)
    _part(session, transaction.id, food.id, -60.0)
    _part(session, transaction.id, home.id, -40.0)

    lines = load_lines(session, START, END, explode_splits=False)

    assert len(lines) == 1
    assert lines[0].split_id is None
    assert lines[0].amount == -100.0
    assert lines[0].payee == "Payee"
    assert lines[0].account_id == account.id


def test_exclude_transfers(session: Session):
    account = _account(session)
    _txn(session, account.id, date(2024, 3, 5), -50.0, is_transfer=True)
    _txn(session, account.id, date(2024, 3, 6), -10.0)

    without = load_lines(session, START, END)
    with_transfers = load_lines(session, START, END, exclude_transfers=False)

    assert [line.amount for line in without] == [-10.0]
    assert sorted(line.amount for line in with_transfers) == [-50.0, -10.0]
    assert any(line.is_transfer for line in with_transfers)


def test_account_ids_filter(session: Session):
    first = _account(session, "A")
    second = _account(session, "B")
    _txn(session, first.id, date(2024, 3, 5), -1.0)
    _txn(session, second.id, date(2024, 3, 5), -2.0)

    lines = load_lines(session, START, END, account_ids=[second.id])

    assert [line.amount for line in lines] == [-2.0]


def test_empty_account_ids_returns_nothing(session: Session):
    account = _account(session)
    _txn(session, account.id, date(2024, 3, 5), -1.0)

    assert load_lines(session, START, END, account_ids=[]) == []


def test_line_direction_by_kind_then_sign(session: Session):
    account = _account(session)
    spending = _category(session, "Courses", "depense")
    salary = _category(session, "Salaire", "revenu")
    kinds = {spending.id: "depense", salary.id: "revenu"}

    def line(category_id: Optional[int], amount: float) -> ReportLine:
        return ReportLine(
            transaction_id=1, split_id=None, date=START, account_id=account.id,
            category_id=category_id, amount=amount, payee="P", memo=None, is_transfer=False,
        )

    assert line_direction(line(spending.id, 20.0), kinds) == "expense"
    assert line_direction(line(salary.id, -5.0), kinds) == "income"
    assert line_direction(line(None, 5.0), kinds) == "income"
    assert line_direction(line(None, -5.0), kinds) == "expense"
    assert line_direction(line(999, -5.0), kinds) == "expense"


def test_exclude_transfers_drops_transfer_kind_category(session: Session):
    """A loan received, filed in a "transfert" category, is neither income nor expense."""
    account = _account(session)
    borrowed = _category(session, "Capital emprunté", "transfert")
    salary = _category(session, "Salaire", "revenu")
    _txn(session, account.id, date(2024, 3, 5), 14000.0, category_id=borrowed.id)
    _txn(session, account.id, date(2024, 3, 6), 3899.0, category_id=salary.id)

    without = load_lines(session, START, END)
    with_transfers = load_lines(session, START, END, exclude_transfers=False)

    assert [line.amount for line in without] == [3899.0]
    assert sorted(line.amount for line in with_transfers) == [3899.0, 14000.0]


def test_exclude_transfers_drops_transfer_kind_split_part(session: Session):
    """A loan payment split into interest (expense) and capital (transfer) keeps the interest."""
    account = _account(session)
    interest = _category(session, "Intérêts", "depense")
    repaid = _category(session, "Capital remboursé", "transfert")
    transaction = _txn(session, account.id, date(2024, 3, 10), -500.0, is_split=True)
    _part(session, transaction.id, interest.id, -40.0)
    _part(session, transaction.id, repaid.id, -460.0)

    exploded = load_lines(session, START, END)
    whole = load_lines(session, START, END, explode_splits=False)

    assert [(line.category_id, line.amount) for line in exploded] == [(interest.id, -40.0)]
    assert [line.amount for line in whole] == [-40.0]


def test_exclude_transfers_drops_split_made_only_of_transfer_parts(session: Session):
    account = _account(session)
    repaid = _category(session, "Capital remboursé", "transfert")
    transaction = _txn(session, account.id, date(2024, 3, 10), -460.0, is_split=True)
    _part(session, transaction.id, repaid.id, -460.0)

    assert load_lines(session, START, END) == []
    assert load_lines(session, START, END, explode_splits=False) == []


def test_transfer_kind_subcategory_is_dropped(session: Session):
    """The kind is stored on each category, so a sub-category of a transfer family is dropped too."""
    account = _account(session)
    family = _category(session, "Mouvements de dettes", "transfert")
    child = Category(name="Capital emprunté", kind="transfert", parent_id=family.id)
    session.add(child)
    session.commit()
    session.refresh(child)
    _txn(session, account.id, date(2024, 3, 5), 14000.0, category_id=child.id)

    assert load_lines(session, START, END) == []


@pytest.mark.parametrize("part", ["outside", "unfound"])
def test_outside_loan_payment_is_in_no_report(session, part):
    account = _account(session, "Credit")
    session.add(Transaction(account_id=account.id, date=date(2024, 3, 7), amount=318.36, payee="Echeance", raw_payee="Echeance",
                            loan_part=part))
    session.commit()
    assert load_lines(session, START, END) == []
    assert load_lines(session, START, END, exclude_transfers=False) == []
