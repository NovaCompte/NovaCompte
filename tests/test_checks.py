from datetime import date, datetime
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    ImportBatch,
    Transaction,
    TransactionSplit,
)
from backend.services.checks import check_data


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'checks.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _account(
    session: Session,
    name: str = "Courant",
    availability: str | None = "daily",
    is_closed: bool = False,
) -> Account:
    account = Account(
        name=name,
        type="courant",
        opening_date=date(2026, 1, 1),
        availability=availability,
        is_closed=is_closed,
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(session: Session, name: str = "Courses") -> Category:
    category = Category(name=name, kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _tx(
    session: Session,
    account: Account,
    amount: float = -10.0,
    payee: str = "Shop",
    on: date = date(2026, 3, 1),
    category_id: int | None = None,
    is_split: bool = False,
    is_transfer: bool = False,
) -> Transaction:
    transaction = Transaction(
        account_id=account.id,
        date=on,
        amount=amount,
        raw_payee=payee,
        payee=payee,
        category_id=category_id,
        is_split=is_split,
        is_transfer=is_transfer,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _split(session: Session, transaction: Transaction, amount: float, category_id: int) -> None:
    session.add(
        TransactionSplit(transaction_id=transaction.id, category_id=category_id, amount=amount)
    )
    session.commit()


def test_uncategorized_counts_ignore_split_and_transfer(session):
    account = _account(session)
    category = _category(session)
    _tx(session, account)
    _tx(session, account)
    _tx(session, account, category_id=category.id)
    _tx(session, account, is_split=True)
    _tx(session, account, is_transfer=True)

    result = check_data(session)

    assert result["uncategorized_by_account"] == [
        {"account_id": account.id, "account_name": "Courant", "count": 2}
    ]


def test_uncategorized_sorted_by_count_desc_and_leaves_closed_out(session):
    """Closed accounts leave the totals (user decision of 2026-11-18), like flagged ones."""
    few = _account(session, "Peu")
    many = _account(session, "Beaucoup")
    closed = _account(session, "Clos", is_closed=True)
    empty = _account(session, "Vide")
    _tx(session, few)
    _tx(session, many)
    _tx(session, many)
    _tx(session, many)
    _tx(session, closed)

    result = check_data(session)

    assert result["uncategorized_by_account"] == [
        {"account_id": many.id, "account_name": "Beaucoup", "count": 3},
        {"account_id": few.id, "account_name": "Peu", "count": 1},
    ]
    assert empty.id not in {e["account_id"] for e in result["uncategorized_by_account"]}


def test_pending_suggestions_counts_only_pending(session):
    account = _account(session)
    category = _category(session)
    t1 = _tx(session, account)
    t2 = _tx(session, account)
    t3 = _tx(session, account)
    session.add(CategorySuggestion(transaction_id=t1.id, category_id=category.id))
    session.add(CategorySuggestion(transaction_id=t2.id, category_id=category.id))
    session.add(
        CategorySuggestion(transaction_id=t3.id, category_id=category.id, status="accepted")
    )
    session.commit()

    assert check_data(session)["pending_suggestions"] == 2


def test_probable_transfers_listed(session):
    a = _account(session, "Courant")
    b = _account(session, "Livret")
    _tx(session, a, amount=-100.0, payee="VIR vers livret")
    _tx(session, b, amount=100.0, payee="Depot", on=date(2026, 3, 2))

    result = check_data(session)

    assert result["probable_transfers"]["count"] == 1
    items = result["probable_transfers"]["items"]
    assert len(items) == 1
    assert items[0]["date_diff_days"] == 1


def test_probable_transfers_items_capped_at_20(session):
    a = _account(session, "Courant")
    b = _account(session, "Livret")
    for index in range(25):
        amount = 100.0 + index
        _tx(session, a, amount=-amount, payee="VIR test")
        _tx(session, b, amount=amount, payee="Depot")

    result = check_data(session)

    assert result["probable_transfers"]["count"] == 25
    assert len(result["probable_transfers"]["items"]) == 20


def test_accounts_without_availability_open_only(session):
    missing = _account(session, "Sans dispo", availability=None)
    _account(session, "Avec dispo", availability="daily")
    _account(session, "Ferme", availability=None, is_closed=True)

    result = check_data(session)

    assert result["accounts_without_availability"] == [{"id": missing.id, "name": "Sans dispo"}]


def test_split_mismatch_detected(session):
    account = _account(session)
    category = _category(session)
    bad = _tx(session, account, amount=-100.0, is_split=True)
    _split(session, bad, -60.0, category.id)
    _split(session, bad, -39.99, category.id)
    good = _tx(session, account, amount=-50.0, is_split=True)
    _split(session, good, -30.0, category.id)
    _split(session, good, -20.0, category.id)

    result = check_data(session)

    assert result["split_mismatches"] == [
        {"transaction_id": bad.id, "amount": -100.0, "splits_sum": -99.99}
    ]


def test_split_within_rounding_not_a_mismatch(session):
    account = _account(session)
    category = _category(session)
    transaction = _tx(session, account, amount=-100.0, is_split=True)
    _split(session, transaction, -60.004, category.id)
    _split(session, transaction, -40.0, category.id)

    assert check_data(session)["split_mismatches"] == []


def test_split_transaction_without_parts_is_mismatch(session):
    account = _account(session)
    transaction = _tx(session, account, amount=-42.0, is_split=True)

    result = check_data(session)

    assert result["split_mismatches"] == [
        {"transaction_id": transaction.id, "amount": -42.0, "splits_sum": 0.0}
    ]


def test_last_import_by_account(session):
    imported = _account(session, "Importe")
    session.add(
        ImportBatch(
            account_id=imported.id,
            filename="a.qif",
            format="QIF",
            imported_at=datetime(2026, 2, 1, 10, 0, 0),
        )
    )
    session.add(
        ImportBatch(
            account_id=imported.id,
            filename="b.qif",
            format="QIF",
            imported_at=datetime(2026, 3, 5, 8, 30, 0),
        )
    )
    session.commit()

    result = check_data(session)

    entry = next(e for e in result["last_import_by_account"] if e["account_id"] == imported.id)
    assert entry == {
        "account_id": imported.id,
        "account_name": "Importe",
        "last_import_at": "2026-03-05T08:30:00",
    }


def test_last_import_none_for_account_without_batch(session):
    account = _account(session, "Jamais")
    _account(session, "Ferme", is_closed=True)

    result = check_data(session)

    assert result["last_import_by_account"] == [
        {"account_id": account.id, "account_name": "Jamais", "last_import_at": None}
    ]
