"""Nothing may keep pointing at a deleted row.

SQLite foreign keys are not enforced and an integer primary key is reused once the highest row
is deleted, so a dangling id is silently inherited by the next row created.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend import database
from backend.models import (
    Account,
    BankAccountLink,
    BankSession,
    Category,
    Loan,
    Person,
    Reconciliation,
    Transaction,
    TransactionSplit,
)
from backend.schemas import TransactionCreate, TransactionUpdate
from backend.services import (
    accounts_service,
    categories_service,
    categories_transfer,
    persons_service,
    transactions_service,
)
from backend.services.errors import ConflictError, ValidationError


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(database, "BACKUPS_DIR", tmp_path / "backups")
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def _add(session: Session, row):
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _account(session: Session, name: str, **fields) -> Account:
    return _add(session, Account(name=name, type="courant", opening_date=date(2026, 1, 1), **fields))


def _category(session: Session, name: str, **fields) -> Category:
    return _add(session, Category(name=name, kind="depense", **fields))


def _transaction(session: Session, account: Account, **fields) -> Transaction:
    values = {"date": date(2026, 3, 1), "amount": -10.0, "raw_payee": "X", "payee": "X", **fields}
    return _add(session, Transaction(account_id=account.id, **values))


def test_merging_a_category_moves_the_category_kept_for_an_unlinking(session):
    """A loan payment remembers its category to give it back: it must follow the merge."""
    account = _account(session, "Courant")
    old, new = _category(session, "Ancienne"), _category(session, "Nouvelle")
    payment = _transaction(session, account, category_before_link=old.id)

    categories_service.merge_category(session, old.id, new.id)

    session.refresh(payment)
    assert payment.category_before_link == new.id


def test_deleting_a_category_forgets_the_category_kept_for_an_unlinking(session):
    account = _account(session, "Courant")
    old = _category(session, "Ancienne")
    payment = _transaction(session, account, category_before_link=old.id)

    categories_service.delete_category(session, old.id)

    session.refresh(payment)
    assert payment.category_before_link is None


def test_import_keeps_a_matched_child_attached_when_its_parent_is_a_lost_namesake(session):
    """"Epicerie" and "Épicerie" may coexist; the import keys ignore accents and keep only one."""
    first = _category(session, "Epicerie")
    second = _category(session, "Épicerie")
    child = _category(session, "Bio", parent_id=second.id)

    entries = categories_transfer.parse_file("c.csv", "Type;Catégorie;Sous-catégorie\nDÉPENSES;Epicerie;Bio\n".encode())
    categories_transfer.apply_import(session, entries, {})

    session.refresh(child)
    assert session.get(Category, second.id) is None
    assert child.parent_id == first.id


def test_deleting_an_account_leaves_no_bank_link_nor_reconciliation_behind(session):
    """A new account reuses the freed id: it must not receive the old account's bank lines."""
    account = _account(session, "Ancien")
    connection = _add(session, BankSession(bank_name="B", country="FR", status="authorized"))
    link = _add(session, BankAccountLink(
        bank_session_id=connection.id, identification_hash="h", name="CC", account_type="CACC",
        account_id=account.id,
    ))
    _add(session, Reconciliation(account_id=account.id, statement_date=date(2026, 2, 1), statement_balance=0))

    accounts_service.delete_account(session, account.id)

    session.refresh(link)
    assert link.account_id is None
    assert session.exec(select(Reconciliation)).all() == []


def test_the_paying_account_of_a_loan_cannot_be_deleted(session):
    paying = _account(session, "Courant")
    credit = _account(session, "Prêt")
    _add(session, Loan(
        account_id=credit.id, paying_account_id=paying.id, kind="autre", principal=Decimal("1000"),
        nominal_rate=Decimal("0"), first_due_date=date(2026, 2, 1), term_months=10,
        installment=Decimal("100"), schedule_source="calcul",
    ))

    with pytest.raises(ConflictError) as refusal:
        accounts_service.delete_account(session, paying.id)

    assert "crédit prélevé sur ce compte" in refusal.value.message


def test_deleting_a_person_frees_their_accounts(session):
    person = _add(session, Person(name="Alex"))
    account = _account(session, "Courant", person_id=person.id)

    persons_service.delete_person(session, person.id)

    session.refresh(account)
    assert account.person_id is None


def test_a_hand_typed_operation_cannot_take_a_category_that_no_longer_exists(session):
    """A screen left open while Claude merged categories still offers the deleted one."""
    account = _account(session, "Courant")
    with pytest.raises(ValidationError):
        transactions_service.create_transaction(session, TransactionCreate(
            account_id=account.id, date=date(2026, 3, 1), amount=-5, payee="X", category_id=999,
        ))
    assert session.exec(select(Transaction)).all() == []


def test_an_edit_cannot_move_an_operation_to_a_category_that_no_longer_exists(session):
    account = _account(session, "Courant")
    operation = _transaction(session, account)

    def edit(category_id, memo=None):
        return transactions_service.update_transaction(session, operation.id, TransactionUpdate(
            date=operation.date, amount=operation.amount, payee=operation.payee, memo=memo,
            category_id=category_id,
        ))

    with pytest.raises(ValidationError):
        edit(999)
    session.rollback()
    assert session.get(Transaction, operation.id).category_id is None

    # An id already dangling in the database is resent by the screen: the edit still works.
    operation.category_id = 999
    _add(session, operation)
    assert edit(999, memo="note").memo == "note"


def test_split_refusals_are_in_french(session):
    """C-123: the split editor shows the REST message as it is."""
    account = _account(session, "Courant")
    operation = _transaction(session, account)
    from backend.schemas import TransactionSplitsUpdate

    with pytest.raises(ValidationError) as refusal:
        transactions_service.set_splits(session, operation.id, TransactionSplitsUpdate(
            splits=[{"category_id": 999, "amount": -10}],
        ))
    assert refusal.value.message.startswith("Catégorie inconnue")
    assert session.exec(select(TransactionSplit)).all() == []
