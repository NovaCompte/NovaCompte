from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, CategorySuggestion, Transaction, TransactionSplit
from backend.services.errors import NotFoundError
from backend.services.transactions_service import delete_transaction


@pytest.fixture
def session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'cleanup.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def _account(session: Session, name: str) -> Account:
    account = Account(name=name, type="courant", opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _transaction(session: Session, account_id: int, amount: float = -10.0, **extra) -> Transaction:
    transaction = Transaction(
        account_id=account_id,
        date=date(2024, 2, 1),
        amount=amount,
        raw_payee="X",
        payee="X",
        **extra,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_delete_transaction_removes_splits(session: Session):
    account = _account(session, "A")
    category = Category(name="Cat", kind="depense")
    session.add(category)
    session.commit()
    transaction = _transaction(session, account.id, -10.0, is_split=True)
    session.add(TransactionSplit(transaction_id=transaction.id, category_id=category.id, amount=-6.0))
    session.add(TransactionSplit(transaction_id=transaction.id, category_id=category.id, amount=-4.0))
    session.add(CategorySuggestion(transaction_id=transaction.id, category_id=category.id))
    session.commit()

    delete_transaction(session, transaction.id)

    assert session.exec(select(Transaction)).all() == []
    assert session.exec(select(TransactionSplit)).all() == []
    assert session.exec(select(CategorySuggestion)).all() == []


def test_delete_transaction_leaves_other_leg_pending_towards_the_deleted_account(session: Session):
    account_a = _account(session, "A")
    account_b = _account(session, "B")
    leg_a = _transaction(session, account_a.id, -50.0, is_transfer=True)
    leg_b = _transaction(
        session, account_b.id, 50.0, is_transfer=True, linked_transaction_id=leg_a.id
    )
    leg_a.linked_transaction_id = leg_b.id
    session.add(leg_a)
    session.commit()

    delete_transaction(session, leg_a.id)

    session.expire_all()
    remaining = session.get(Transaction, leg_b.id)
    assert remaining is not None
    assert remaining.is_transfer is True, "still a transfer, waiting for its other side"
    assert remaining.linked_transaction_id is None
    assert remaining.transfer_target_account_id == account_a.id
    assert session.get(Transaction, leg_a.id) is None


def test_reimporting_the_deleted_side_links_the_pending_leg_again(session: Session):
    from backend.services.transfer_matcher import link_bracket_transfers

    account_a = _account(session, "A")
    account_b = _account(session, "B")
    leg_a = _transaction(session, account_a.id, -50.0, is_transfer=True)
    leg_b = _transaction(session, account_b.id, 50.0, is_transfer=True, linked_transaction_id=leg_a.id)
    leg_a.linked_transaction_id = leg_b.id
    session.add(leg_a)
    session.commit()
    delete_transaction(session, leg_a.id)
    again = _transaction(session, account_a.id, -50.0)

    assert link_bracket_transfers(session) == 1
    session.expire_all()
    assert session.get(Transaction, leg_b.id).linked_transaction_id == again.id


def test_delete_unknown_transaction_404(session: Session):
    with pytest.raises(NotFoundError):
        delete_transaction(session, 9999)
