from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    PayeeMemory,
    Transaction,
)
from backend.schemas import (
    TransactionSplitCreate,
    TransactionSplitsUpdate,
    TransactionUpdate,
)
from backend.services import (
    categories_service,
    suggestions_service,
    transactions_service,
)
from backend.services.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'sugg.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _account(session: Session, name: str = "Courant") -> Account:
    account = Account(name=name, type="courant", opening_date=date(2026, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(
    session: Session, name: str, parent_id: int | None = None, archived: bool = False
) -> Category:
    category = Category(name=name, kind="depense", parent_id=parent_id, is_archived=archived)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _transaction(
    session: Session,
    account: Account,
    payee: str = "CARREFOUR MARKET",
    **overrides,
) -> Transaction:
    values = dict(
        account_id=account.id,
        date=date(2026, 3, 1),
        amount=-12.5,
        raw_payee=payee,
        payee=payee,
        normalized_payee=None,
    )
    values.update(overrides)
    transaction = Transaction(**values)
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _suggestions(session: Session, transaction_id: int | None = None) -> list[CategorySuggestion]:
    statement = select(CategorySuggestion).order_by(CategorySuggestion.id)
    if transaction_id is not None:
        statement = statement.where(CategorySuggestion.transaction_id == transaction_id)
    return list(session.exec(statement).all())


def _item(transaction_id: int, category_id: int, reason: str | None = "test") -> dict:
    return {"transaction_id": transaction_id, "category_id": category_id, "reason": reason}


def test_propose_replaces_existing_pending(session):
    account = _account(session)
    cat_a = _category(session, "Courses")
    cat_b = _category(session, "Restaurants")
    transaction = _transaction(session, account)

    first = suggestions_service.propose(session, [_item(transaction.id, cat_a.id)])
    second = suggestions_service.propose(session, [_item(transaction.id, cat_b.id)])

    assert len(first["accepted"]) == 1
    assert len(second["accepted"]) == 1
    rows = _suggestions(session, transaction.id)
    pending = [row for row in rows if row.status == "pending"]
    assert len(pending) == 1
    assert pending[0].category_id == cat_b.id
    assert pending[0].id == second["accepted"][0]["suggestion_id"]
    assert [row.status for row in rows if row.id == first["accepted"][0]["suggestion_id"]] == [
        "rejected"
    ]


def test_propose_never_touches_transaction_category(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account)

    suggestions_service.propose(session, [_item(transaction.id, category.id)])

    session.refresh(transaction)
    assert transaction.category_id is None


def test_propose_refuses_split_transfer_archived_per_line(session):
    account = _account(session)
    category = _category(session, "Courses")
    archived = _category(session, "Ancienne", archived=True)
    split = _transaction(session, account, is_split=True)
    transfer = _transaction(session, account, is_transfer=True)
    normal_archived = _transaction(session, account)
    normal_ok = _transaction(session, account)

    result = suggestions_service.propose(
        session,
        [
            _item(split.id, category.id),
            _item(transfer.id, category.id),
            _item(normal_archived.id, archived.id),
            _item(normal_ok.id, category.id),
        ],
    )

    assert [entry["transaction_id"] for entry in result["accepted"]] == [normal_ok.id]
    reasons = {entry["transaction_id"]: entry["reason"] for entry in result["refused"]}
    assert reasons == {
        split.id: "Transaction ventilée",
        transfer.id: "Transaction de transfert",
        normal_archived.id: "Catégorie archivée",
    }
    assert len(_suggestions(session)) == 1


def test_propose_unknown_ids_are_refused_not_raised(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account)

    result = suggestions_service.propose(
        session,
        [_item(9999, category.id), _item(transaction.id, 9999)],
    )

    assert result["accepted"] == []
    assert result["refused"] == [
        {"transaction_id": 9999, "reason": "Transaction introuvable"},
        {"transaction_id": transaction.id, "reason": "Catégorie introuvable"},
    ]
    assert _suggestions(session) == []


def test_propose_duplicate_transaction_in_batch_last_wins(session):
    account = _account(session)
    cat_a = _category(session, "Courses")
    cat_b = _category(session, "Restaurants")
    transaction = _transaction(session, account)

    result = suggestions_service.propose(
        session, [_item(transaction.id, cat_a.id), _item(transaction.id, cat_b.id)]
    )

    assert len(result["accepted"]) == 1
    pending = [row for row in _suggestions(session, transaction.id) if row.status == "pending"]
    assert len(pending) == 1
    assert pending[0].category_id == cat_b.id


def test_accept_writes_category_and_feeds_payee_memory(session):
    account = _account(session)
    category = _category(session, "Courses")
    first = _transaction(session, account, payee="CARREFOUR MARKET")
    second = _transaction(session, account, payee="CARREFOUR MARKET")
    ids = suggestions_service.propose(
        session, [_item(first.id, category.id), _item(second.id, category.id)]
    )["accepted"]

    result = suggestions_service.accept(session, ids[0]["suggestion_id"])

    session.refresh(first)
    assert first.category_id == category.id
    assert result["status"] == "accepted"
    assert result["decided_at"] is not None
    memory = session.exec(select(PayeeMemory)).all()
    assert len(memory) == 1
    assert memory[0].hit_count == 1

    suggestions_service.accept(session, ids[1]["suggestion_id"])

    session.refresh(second)
    assert second.category_id == category.id
    memory = session.exec(select(PayeeMemory)).all()
    assert len(memory) == 1
    assert memory[0].hit_count == 2


def test_accept_with_user_override_category(session):
    account = _account(session)
    proposed = _category(session, "Courses")
    chosen = _category(session, "Restaurants")
    transaction = _transaction(session, account)
    suggestion_id = suggestions_service.propose(
        session, [_item(transaction.id, proposed.id)]
    )["accepted"][0]["suggestion_id"]

    suggestions_service.accept(session, suggestion_id, category_id=chosen.id)

    session.refresh(transaction)
    assert transaction.category_id == chosen.id
    memory = session.exec(select(PayeeMemory)).all()
    assert [m.category_id for m in memory] == [chosen.id]


def test_accept_archived_category_raises_validation_error(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account)
    suggestion_id = suggestions_service.propose(
        session, [_item(transaction.id, category.id)]
    )["accepted"][0]["suggestion_id"]
    categories_service.archive_category(session, category.id, True)

    with pytest.raises(ValidationError):
        suggestions_service.accept(session, suggestion_id)

    session.refresh(transaction)
    assert transaction.category_id is None
    assert _suggestions(session)[0].status == "pending"


def test_accept_unknown_suggestion_raises_not_found(session):
    with pytest.raises(NotFoundError):
        suggestions_service.accept(session, 4242)
    with pytest.raises(NotFoundError):
        suggestions_service.reject(session, 4242)


def test_accept_twice_raises_conflict(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account)
    suggestion_id = suggestions_service.propose(
        session, [_item(transaction.id, category.id)]
    )["accepted"][0]["suggestion_id"]

    suggestions_service.accept(session, suggestion_id)

    with pytest.raises(ConflictError):
        suggestions_service.accept(session, suggestion_id)
    with pytest.raises(ConflictError):
        suggestions_service.reject(session, suggestion_id)


def test_accept_refuses_transaction_turned_split_or_transfer(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account)
    suggestion_id = suggestions_service.propose(
        session, [_item(transaction.id, category.id)]
    )["accepted"][0]["suggestion_id"]
    transaction.is_transfer = True
    session.add(transaction)
    session.commit()

    with pytest.raises(ValidationError):
        suggestions_service.accept(session, suggestion_id)


def test_reject_leaves_transaction_untouched(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account)
    suggestion_id = suggestions_service.propose(
        session, [_item(transaction.id, category.id)]
    )["accepted"][0]["suggestion_id"]

    result = suggestions_service.reject(session, suggestion_id)

    session.refresh(transaction)
    assert transaction.category_id is None
    assert result["status"] == "rejected"
    assert result["decided_at"] is not None
    assert session.exec(select(PayeeMemory)).all() == []


def test_accept_all_continues_after_failure(session):
    account = _account(session)
    ok_category = _category(session, "Courses")
    doomed_category = _category(session, "Doomed")
    first = _transaction(session, account, payee="A")
    second = _transaction(session, account, payee="B")
    third = _transaction(session, account, payee="C")
    suggestions_service.propose(session, [_item(first.id, ok_category.id)])
    doomed = suggestions_service.propose(session, [_item(second.id, doomed_category.id)])
    suggestions_service.propose(session, [_item(third.id, ok_category.id)])
    categories_service.archive_category(session, doomed_category.id, True)

    result = suggestions_service.accept_all(session)

    assert result["accepted"] == 2
    assert [failure["id"] for failure in result["failed"]] == [
        doomed["accepted"][0]["suggestion_id"]
    ]
    assert result["failed"][0]["message"]
    for transaction, expected in ((first, ok_category.id), (second, None), (third, ok_category.id)):
        session.refresh(transaction)
        assert transaction.category_id == expected


def test_list_pending_shape_and_category_path(session):
    account = _account(session, "Courant Gaspard")
    parent = _category(session, "Alimentation")
    child = _category(session, "Courses", parent_id=parent.id)
    transaction = _transaction(session, account, memo="note")
    suggestions_service.propose(session, [_item(transaction.id, child.id, "habitude")])

    rows = suggestions_service.list_pending(session)

    assert len(rows) == 1
    row = rows[0]
    assert set(row) == {
        "id",
        "transaction_id",
        "date",
        "account_id",
        "account_name",
        "payee",
        "memo",
        "amount",
        "category_id",
        "category_path",
        "reason",
        "source",
        "created_at",
    }
    assert row["category_path"] == "Alimentation > Courses"
    assert row["account_name"] == "Courant Gaspard"
    assert row["reason"] == "habitude"
    assert row["amount"] == -12.5


def test_manual_categorization_discards_pending(session):
    account = _account(session)
    cat_a = _category(session, "Courses")
    cat_b = _category(session, "Restaurants")
    transaction = _transaction(session, account)
    suggestions_service.propose(session, [_item(transaction.id, cat_a.id)])

    transactions_service.update_transaction(
        session,
        transaction.id,
        TransactionUpdate(
            date=transaction.date,
            amount=transaction.amount,
            payee=transaction.payee,
            category_id=cat_b.id,
        ),
    )

    assert suggestions_service.list_pending(session) == []
    assert [row.status for row in _suggestions(session, transaction.id)] == ["rejected"]


def test_update_without_category_keeps_pending(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account)
    suggestions_service.propose(session, [_item(transaction.id, category.id)])

    transactions_service.update_transaction(
        session,
        transaction.id,
        TransactionUpdate(
            date=transaction.date,
            amount=transaction.amount,
            payee=transaction.payee,
            category_id=None,
        ),
    )

    assert len(suggestions_service.list_pending(session)) == 1


def test_set_splits_discards_pending(session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _transaction(session, account, amount=-10.0)
    suggestions_service.propose(session, [_item(transaction.id, category.id)])

    transactions_service.set_splits(
        session,
        transaction.id,
        TransactionSplitsUpdate(
            splits=[
                TransactionSplitCreate(category_id=category.id, amount=-6.0),
                TransactionSplitCreate(category_id=category.id, amount=-4.0),
            ]
        ),
    )

    assert suggestions_service.list_pending(session) == []
    assert [row.status for row in _suggestions(session, transaction.id)] == ["rejected"]


def test_delete_transaction_and_category_remove_suggestions(session):
    account = _account(session)
    category_a = _category(session, "Courses")
    category_b = _category(session, "Restaurants")
    first = _transaction(session, account)
    second = _transaction(session, account)
    suggestions_service.propose(
        session, [_item(first.id, category_a.id), _item(second.id, category_b.id)]
    )
    assert len(_suggestions(session)) == 2

    transactions_service.delete_transaction(session, first.id)
    assert [row.transaction_id for row in _suggestions(session)] == [second.id]

    categories_service.delete_category(session, category_b.id)
    assert _suggestions(session) == []
    session.refresh(second)
    assert second.category_id is None
