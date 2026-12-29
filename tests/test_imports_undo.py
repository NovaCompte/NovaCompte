from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend import database
from backend.database import get_db_session
from backend.main import app
from backend.models import (
    Account,
    Category,
    ImportBatch,
    PayeeMemory,
    Transaction,
    TransactionSplit,
)
from backend.services import imports_service
from backend.services.errors import NotFoundError


@pytest.fixture
def engine(tmp_path):
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'undo.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def live_db(tmp_path, monkeypatch):
    db_file = tmp_path / "live.db"
    db_file.write_bytes(b"sqlite stand-in")
    backups_dir = tmp_path / "undo_backups"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    monkeypatch.setattr(database, "BACKUPS_DIR", backups_dir)
    return backups_dir


def _account(session: Session, name: str = "A") -> Account:
    account = Account(name=name, type="courant", opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _batch(session: Session, account_id: int, filename: str = "f.qif", **extra) -> ImportBatch:
    batch = ImportBatch(account_id=account_id, filename=filename, format="QIF", **extra)
    session.add(batch)
    session.commit()
    session.refresh(batch)
    return batch


def _transaction(session: Session, account_id: int, batch_id: int | None, **extra) -> Transaction:
    transaction = Transaction(
        account_id=account_id,
        date=date(2024, 2, 1),
        amount=-10.0,
        raw_payee="X",
        payee="X",
        import_batch_id=batch_id,
        **extra,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_list_batches_remaining_count(session: Session):
    account_a = _account(session, "A")
    account_b = _account(session, "B")
    older = _batch(session, account_a.id, "old.qif", count_total=3, count_new=2, count_duplicates=1)
    older.imported_at = older.imported_at.replace(year=2023)
    session.add(older)
    newer = _batch(session, account_b.id, "new.qif", count_total=1, count_new=1)
    session.commit()
    _transaction(session, account_a.id, older.id)
    _transaction(session, account_a.id, older.id)
    _transaction(session, account_b.id, newer.id)
    deleted = _transaction(session, account_a.id, older.id)
    session.delete(deleted)
    session.commit()

    everything = imports_service.list_batches(session)
    assert [b["filename"] for b in everything] == ["new.qif", "old.qif"]
    by_name = {b["filename"]: b for b in everything}
    assert by_name["old.qif"]["remaining"] == 2
    assert by_name["old.qif"]["account_name"] == "A"
    assert by_name["old.qif"]["count_total"] == 3
    assert by_name["old.qif"]["count_duplicates"] == 1
    assert by_name["new.qif"]["remaining"] == 1
    assert set(everything[0]) == {
        "id",
        "account_id",
        "account_name",
        "filename",
        "format",
        "imported_at",
        "count_total",
        "count_new",
        "count_duplicates",
        "count_uncategorized",
        "remaining",
    }

    only_b = imports_service.list_batches(session, account_id=account_b.id)
    assert [b["filename"] for b in only_b] == ["new.qif"]


def test_undo_preview_counts(session: Session):
    account_a = _account(session, "A")
    account_b = _account(session, "B")
    category = Category(name="Cat", kind="depense")
    session.add(category)
    session.commit()
    batch = _batch(session, account_a.id)

    _transaction(session, account_a.id, batch.id, category_source="rule")  # not counted
    _transaction(session, account_a.id, batch.id, category_source="import")  # not counted
    _transaction(session, account_a.id, batch.id, category_source="manual")
    _transaction(session, account_a.id, batch.id, category_source="suggestion")
    _transaction(session, account_a.id, batch.id, cleared_status="reconciled")
    _transaction(session, account_a.id, batch.id, cleared_status="cleared")
    split_tx = _transaction(session, account_a.id, batch.id, is_split=True)
    session.add(TransactionSplit(transaction_id=split_tx.id, category_id=category.id, amount=-6.0))
    session.add(TransactionSplit(transaction_id=split_tx.id, category_id=category.id, amount=-4.0))
    outside = _transaction(session, account_b.id, None, is_transfer=True)
    linked = _transaction(
        session, account_a.id, batch.id, is_transfer=True, linked_transaction_id=outside.id
    )
    outside.linked_transaction_id = linked.id
    session.add(outside)
    # transfer flagged but without a link
    _transaction(session, account_a.id, batch.id, is_transfer=True)
    session.commit()

    preview = imports_service.undo_preview(session, batch.id)

    assert preview == {
        "batch_id": batch.id,
        "transactions": 9,
        "modified_since_import": 2,
        "reconciled": 1,
        "linked_transfers_outside": 1,
        "splits": 2,
        "suggestions": 0,
    }


def test_undo_preview_import_created_split_and_transfer_not_modified(session: Session):
    account_a = _account(session, "A")
    account_b = _account(session, "B")
    category = Category(name="Cat", kind="depense")
    session.add(category)
    session.commit()
    batch = _batch(session, account_a.id)

    split_tx = _transaction(session, account_a.id, batch.id, is_split=True, category_source="import")
    session.add(TransactionSplit(transaction_id=split_tx.id, category_id=category.id, amount=-10.0))
    leg_b = _transaction(session, account_b.id, batch.id, is_transfer=True, category_source="import")
    leg_a = _transaction(
        session,
        account_a.id,
        batch.id,
        is_transfer=True,
        category_source="import",
        linked_transaction_id=leg_b.id,
    )
    leg_b.linked_transaction_id = leg_a.id
    session.add(leg_b)
    session.commit()

    preview = imports_service.undo_preview(session, batch.id)

    assert preview["transactions"] == 3
    assert preview["modified_since_import"] == 0
    assert preview["reconciled"] == 0


def test_undo_preview_unknown_batch_404(session: Session):
    with pytest.raises(NotFoundError):
        imports_service.undo_preview(session, 9999)


def test_undo_removes_batch_and_transactions(session: Session, live_db: Path):
    account = _account(session)
    category = Category(name="Cat", kind="depense")
    session.add(category)
    session.commit()
    session.add(PayeeMemory(normalized_payee="x", category_id=category.id, hit_count=1))
    batch = _batch(session, account.id)
    kept = _transaction(session, account.id, None)
    split_tx = _transaction(session, account.id, batch.id, is_split=True)
    session.add(TransactionSplit(transaction_id=split_tx.id, category_id=category.id, amount=-10.0))
    _transaction(session, account.id, batch.id)
    session.commit()
    batch_id = batch.id
    kept_id = kept.id

    result = imports_service.undo_import(session, batch_id)

    assert result["deleted"] == 2
    assert result["splits"] == 1
    assert result["unlinked_transfers"] == 0
    assert result["suggestions"] == 0
    session.expire_all()
    assert session.get(ImportBatch, batch_id) is None
    assert [t.id for t in session.exec(select(Transaction)).all()] == [kept_id]
    assert session.exec(select(TransactionSplit)).all() == []
    assert len(session.exec(select(PayeeMemory)).all()) == 1


def test_undo_unlinks_transfer_leg_in_other_batch(session: Session, live_db: Path):
    account_a = _account(session, "A")
    account_b = _account(session, "B")
    batch_a = _batch(session, account_a.id, "a.qif")
    batch_b = _batch(session, account_b.id, "b.qif")
    leg_a = _transaction(session, account_a.id, batch_a.id, is_transfer=True)
    leg_b = _transaction(
        session, account_b.id, batch_b.id, is_transfer=True, linked_transaction_id=leg_a.id
    )
    leg_a.linked_transaction_id = leg_b.id
    session.add(leg_a)
    session.commit()
    leg_b_id = leg_b.id
    batch_a_id = batch_a.id
    batch_b_id = batch_b.id

    result = imports_service.undo_import(session, batch_a_id)

    assert result["deleted"] == 1
    assert result["unlinked_transfers"] == 1
    session.expire_all()
    remaining = session.get(Transaction, leg_b_id)
    assert remaining is not None
    assert remaining.is_transfer is True, "pending towards account A until its file is imported again"
    assert remaining.transfer_target_account_id == account_a.id
    assert remaining.linked_transaction_id is None
    assert session.get(ImportBatch, batch_b_id) is not None


def test_undo_transfer_pair_in_same_batch_deletes_both(session: Session, live_db: Path):
    account_a = _account(session, "A")
    account_b = _account(session, "B")
    batch = _batch(session, account_a.id)
    leg_a = _transaction(session, account_a.id, batch.id, is_transfer=True)
    leg_b = _transaction(
        session, account_b.id, batch.id, is_transfer=True, linked_transaction_id=leg_a.id
    )
    leg_a.linked_transaction_id = leg_b.id
    session.add(leg_a)
    session.commit()

    result = imports_service.undo_import(session, batch.id)

    assert result["deleted"] == 2
    assert result["unlinked_transfers"] == 0
    assert session.exec(select(Transaction)).all() == []


def test_undo_creates_backup_first(session: Session, live_db: Path):
    account = _account(session)
    batch = _batch(session, account.id)
    _transaction(session, account.id, batch.id)

    result = imports_service.undo_import(session, batch.id)

    backups = list(live_db.glob("newmoney_*.db"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == b"sqlite stand-in"
    assert result["backup"] == backups[0].name


def test_undo_unknown_batch_404_no_backup(client: TestClient, session: Session, live_db: Path):
    response = client.delete("/imports/9999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Import batch not found", "detail_fr": "Lot d'import introuvable"}
    assert not live_db.exists()
    with pytest.raises(NotFoundError):
        imports_service.undo_import(session, 9999)
    assert not live_db.exists()


def test_undo_twice_404(client: TestClient, session: Session, live_db: Path):
    account = _account(session)
    batch = _batch(session, account.id)
    _transaction(session, account.id, batch.id)

    first = client.delete(f"/imports/{batch.id}")
    second = client.delete(f"/imports/{batch.id}")

    assert first.status_code == 200
    assert first.json()["deleted"] == 1
    assert first.json()["backup"].startswith("newmoney_")
    assert second.status_code == 404


def test_imports_routes(client: TestClient, session: Session):
    account = _account(session)
    batch = _batch(session, account.id)
    _transaction(session, account.id, batch.id, category_source="manual")

    listing = client.get("/imports", params={"account_id": account.id})
    assert listing.status_code == 200
    assert listing.json()[0]["id"] == batch.id
    assert listing.json()[0]["remaining"] == 1

    preview = client.get(f"/imports/{batch.id}/undo-preview")
    assert preview.status_code == 200
    assert preview.json()["modified_since_import"] == 1

    assert client.get("/imports/9999/undo-preview").status_code == 404


def test_account_transactions_filter_on_import_batch(client: TestClient, session: Session):
    """GET /accounts/{id}/transactions?import_batch_id= lists only the lines of that import."""
    account = _account(session)
    first = _batch(session, account.id, "first.qif")
    second = _batch(session, account.id, "second.qif")
    kept = [_transaction(session, account.id, second.id).id for _ in range(2)]
    _transaction(session, account.id, first.id)
    _transaction(session, account.id, None)

    response = client.get(f"/accounts/{account.id}/transactions", params={"import_batch_id": second.id})

    assert response.status_code == 200
    assert sorted(row["id"] for row in response.json()) == sorted(kept)
    assert response.headers["X-Total-Count"] == "2"


def test_undo_preview_counts_a_split_edited_after_the_import(session: Session):
    """C-005: a user's split is lost by the undo, so it counts as modified."""
    from backend.schemas import TransactionSplitCreate, TransactionSplitsUpdate
    from backend.services.transactions_service import set_splits

    account = _account(session)
    category = Category(name="Courses", kind="depense")
    session.add(category)
    session.commit()
    batch = _batch(session, account.id)

    def parts(*amounts):
        return TransactionSplitsUpdate(
            splits=[TransactionSplitCreate(category_id=category.id, amount=amount) for amount in amounts])

    new_split = _transaction(session, account.id, batch.id, category_source="import")
    imported = _transaction(session, account.id, batch.id, is_split=True, category_source="import")
    session.add(TransactionSplit(transaction_id=imported.id, category_id=category.id, amount=-6.0))
    session.add(TransactionSplit(transaction_id=imported.id, category_id=category.id, amount=-4.0))
    session.commit()

    set_splits(session, imported.id, parts(-4.0, -6.0))  # saved without any change
    assert imports_service.undo_preview(session, batch.id)["modified_since_import"] == 0

    set_splits(session, imported.id, parts(-7.0, -3.0))
    set_splits(session, new_split.id, parts(-5.0, -5.0))
    assert imports_service.undo_preview(session, batch.id)["modified_since_import"] == 2

    set_splits(session, new_split.id, parts())  # removing a split is a change too
    assert imports_service.undo_preview(session, batch.id)["modified_since_import"] == 2
