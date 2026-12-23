"""MCP tools that correct transactions on the user's request.

update_transaction, update_transaction_amounts and delete_transactions.
"""

from datetime import date

import pytest
from sqlmodel import Session, select

import backend.database as db_module
from backend.models import Account, Category, CategorySuggestion, Transaction, TransactionSplit
from tests.test_mcp_tools_write import add, call, fails, make_account, make_category, ok, reload


@pytest.fixture
def db():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        yield session


def make_txn(session, account, amount=-10.0, payee="CARTE TEST", **kwargs) -> Transaction:
    kwargs.setdefault("date", date(2026, 11, 2))
    return add(
        session,
        Transaction(
            account_id=account.id,
            amount=amount,
            payee=payee,
            raw_payee=payee,
            normalized_payee=payee,
            **kwargs,
        ),
    )


# ---- update_transaction ----


def test_update_category_sets_manual_and_returns_path(db):
    account = make_account(db)
    parent = make_category(db, "Alimentation")
    restaurant = make_category(db, "Restaurant", parent_id=parent.id)
    txn = make_txn(db, account, memo="garde")

    result = ok("update_transaction", {"transaction_id": txn.id, "category_id": restaurant.id})

    assert result["category_id"] == restaurant.id
    assert result["category_path"] == "Alimentation > Restaurant"
    assert result["memo"] == "garde"
    saved = reload(db, Transaction, txn.id)
    assert saved.category_id == restaurant.id
    assert saved.category_source == "manual"
    assert saved.amount == -10.0 and saved.payee == "CARTE TEST"


def test_update_memo_only_keeps_category(db):
    account = make_account(db)
    category = make_category(db, "Divers")
    txn = make_txn(db, account, category_id=category.id)

    result = ok("update_transaction", {"transaction_id": txn.id, "memo": "OVH domaine"})

    assert result["memo"] == "OVH domaine"
    assert result["category_id"] == category.id


def test_update_empty_memo_clears_it(db):
    account = make_account(db)
    txn = make_txn(db, account, memo="ancien")

    ok("update_transaction", {"transaction_id": txn.id, "memo": ""})

    assert reload(db, Transaction, txn.id).memo is None


def test_clear_category(db):
    account = make_account(db)
    category = make_category(db, "Divers")
    txn = make_txn(db, account, category_id=category.id)

    result = ok("update_transaction", {"transaction_id": txn.id, "clear_category": True})

    assert result["category_id"] is None
    assert reload(db, Transaction, txn.id).category_source is None


def test_update_drops_pending_suggestion(db):
    account = make_account(db)
    category = make_category(db, "Divers")
    other = make_category(db, "Cadeaux")
    txn = make_txn(db, account)
    add(db, CategorySuggestion(transaction_id=txn.id, category_id=other.id, source="claude"))

    ok("update_transaction", {"transaction_id": txn.id, "category_id": category.id})

    db.expire_all()
    pending = db.exec(
        select(CategorySuggestion).where(
            CategorySuggestion.transaction_id == txn.id, CategorySuggestion.status == "pending"
        )
    ).all()
    assert pending == []


def test_update_refusals(db):
    account = make_account(db)
    archived = make_category(db, "Vieux", is_archived=True)
    txn = make_txn(db, account)

    assert "Rien à modifier" in fails("update_transaction", {"transaction_id": txn.id})
    assert "pas les deux" in fails(
        "update_transaction",
        {"transaction_id": txn.id, "category_id": archived.id, "clear_category": True},
    )
    assert "archivée" in fails(
        "update_transaction", {"transaction_id": txn.id, "category_id": archived.id}
    )
    assert "introuvable" in fails("update_transaction", {"transaction_id": txn.id, "category_id": 999})
    assert "introuvable" in fails("update_transaction", {"transaction_id": 999, "memo": "x"})


def test_update_refuses_category_of_split_transaction(db):
    account = make_account(db)
    category = make_category(db, "Divers")
    txn = make_txn(db, account, is_split=True)

    assert "ventilée" in fails(
        "update_transaction", {"transaction_id": txn.id, "category_id": category.id}
    )
    # The memo of a split transaction can still be corrected.
    assert ok("update_transaction", {"transaction_id": txn.id, "memo": "ok"})["memo"] == "ok"


def test_category_on_transfer_unlinks_both_sides(db):
    courant = make_account(db)
    livret = make_account(db, name="Livret", type="epargne")
    category = make_category(db, "Divers")
    out = make_txn(db, courant, amount=-50.0, is_transfer=True)
    back = make_txn(db, livret, amount=50.0, is_transfer=True, linked_transaction_id=out.id)
    out.linked_transaction_id = back.id
    add(db, out)

    result = ok("update_transaction", {"transaction_id": out.id, "category_id": category.id})

    assert result["is_transfer"] is False
    assert reload(db, Transaction, back.id).is_transfer is False


# ---- update_transaction_amounts ----


def _ensure_db_file():
    """Create the database file if missing so the tool takes a real backup."""
    db_module.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not db_module.DB_PATH.exists():
        db_module.DB_PATH.write_bytes(b"")


def _backups() -> set:
    """Backup files present now."""
    if not db_module.BACKUPS_DIR.exists():
        return set()
    return set(db_module.BACKUPS_DIR.glob("newmoney_*.db"))


def amounts(corrections, reason="centimes perdus a l'import"):
    """Arguments of update_transaction_amounts for (transaction_id, amount) pairs."""
    return {
        "corrections": [{"transaction_id": tid, "amount": amount} for tid, amount in corrections],
        "reason": reason,
    }


def test_amount_corrections_take_one_backup_and_keep_other_fields(db):
    _ensure_db_file()
    before = _backups()
    account = make_account(db)
    category = make_category(db, "Courses")
    first = make_txn(db, account, amount=-42.0, memo="garde", category_id=category.id)
    second = make_txn(db, account, amount=-7.0)
    third = make_txn(db, account, amount=0.0)

    result = ok(
        "update_transaction_amounts",
        amounts([(first.id, -42.374), (second.id, -7.5), (third.id, -0.03)]),
    )

    assert result["corrected"] == 3
    lines = {line["id"]: line for line in result["corrections"]}
    assert lines[first.id]["previous_amount"] == -42.0
    assert lines[first.id]["amount"] == -42.37
    assert lines[first.id]["linked_transaction_id"] is None
    assert lines[third.id]["amount"] == -0.03
    assert result["backup"].startswith("newmoney_")
    assert len(_backups() - before) == 1
    saved = reload(db, Transaction, first.id)
    assert saved.amount == -42.37
    assert saved.memo == "garde" and saved.category_id == category.id
    assert saved.payee == "CARTE TEST" and saved.date == date(2026, 11, 2)
    assert reload(db, Transaction, second.id).amount == -7.5


def test_amount_correction_mirrors_linked_transfer(db):
    courant = make_account(db)
    livret = make_account(db, name="Livret", type="epargne")
    out = make_txn(db, courant, amount=-50.0, is_transfer=True)
    back = make_txn(db, livret, amount=50.0, is_transfer=True, linked_transaction_id=out.id)
    out.linked_transaction_id = back.id
    add(db, out)

    result = ok("update_transaction_amounts", amounts([(out.id, -50.5)], reason="x"))

    assert result["corrections"][0]["linked_transaction_id"] == back.id
    assert reload(db, Transaction, back.id).amount == 50.5
    assert reload(db, Transaction, out.id).is_transfer is True


def test_amount_corrections_all_or_nothing_list_every_refusal(db):
    _ensure_db_file()
    before = _backups()
    account = make_account(db)
    good = make_txn(db, account, amount=-5.0)
    txn = make_txn(db, account, amount=-10.0)
    split = make_txn(db, account, amount=-20.0, is_split=True)

    message = fails(
        "update_transaction_amounts",
        amounts(
            [
                (good.id, -5.5),
                (txn.id, 0),
                (split.id, -25.0),
                (999, -1.0),
                (good.id, -5.6),
            ]
        ),
    )

    assert "Rien n'a été corrigé" in message
    assert f"{txn.id} (un montant nul" in message
    assert f"{split.id} (opération ventilée" in message
    assert "999 (introuvable)" in message
    assert f"{good.id} (en double" in message
    assert reload(db, Transaction, good.id).amount == -5.0
    assert reload(db, Transaction, split.id).amount == -20.0
    assert _backups() == before


def test_amount_corrections_refuse_both_legs_of_a_transfer(db):
    courant = make_account(db)
    livret = make_account(db, name="Livret", type="epargne")
    out = make_txn(db, courant, amount=-50.0, is_transfer=True)
    back = make_txn(db, livret, amount=50.0, is_transfer=True, linked_transaction_id=out.id)
    out.linked_transaction_id = back.id
    add(db, out)

    message = fails("update_transaction_amounts", amounts([(out.id, -51.0), (back.id, 52.0)]))

    assert "autre côté du virement" in message
    assert reload(db, Transaction, out.id).amount == -50.0


def test_amount_corrections_argument_checks(db):
    account = make_account(db)
    txn = make_txn(db, account, amount=-10.0)

    assert "rien à modifier" in fails("update_transaction_amounts", amounts([(txn.id, -10.001)]))
    assert "raison" in fails("update_transaction_amounts", amounts([(txn.id, -11.0)], reason=" "))
    assert "Aucune correction" in fails("update_transaction_amounts", amounts([]))
    too_many = [(txn.id, -1.0 - i) for i in range(101)]
    assert "100 au maximum" in fails("update_transaction_amounts", amounts(too_many))
    assert call(
        "update_transaction_amounts", {"corrections": [{"transaction_id": txn.id, "amount": -11.0}]}
    ).is_error
    assert reload(db, Transaction, txn.id).amount == -10.0


# ---- delete_transactions ----


def test_delete_transactions_removes_rows_and_takes_backup(db):
    db_module.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not db_module.DB_PATH.exists():
        db_module.DB_PATH.write_bytes(b"")
    before = set(db_module.BACKUPS_DIR.glob("newmoney_*.db")) if db_module.BACKUPS_DIR.exists() else set()
    account = make_account(db)
    keep = make_txn(db, account, payee="GARDE")
    first = make_txn(db, account)
    second = make_txn(db, account)
    add(db, TransactionSplit(transaction_id=second.id, category_id=None, amount=-10.0))

    result = ok(
        "delete_transactions",
        {"transaction_ids": [first.id, second.id, first.id], "reason": "doublons d'import"},
    )

    assert result["deleted"] == 2
    assert result["deleted_ids"] == sorted([first.id, second.id])
    assert result["backup"].startswith("newmoney_")
    assert set(db_module.BACKUPS_DIR.glob("newmoney_*.db")) - before
    db.expire_all()
    remaining = {txn.id for txn in db.exec(select(Transaction)).all()}
    assert remaining == {keep.id}
    assert db.exec(select(TransactionSplit)).all() == []


def test_delete_unlinks_other_side_of_transfer(db):
    courant = make_account(db)
    livret = make_account(db, name="Livret", type="epargne")
    out = make_txn(db, courant, amount=-50.0, is_transfer=True)
    back = make_txn(db, livret, amount=50.0, is_transfer=True, linked_transaction_id=out.id)
    out.linked_transaction_id = back.id
    add(db, out)

    result = ok("delete_transactions", {"transaction_ids": [out.id], "reason": "doublon"})

    assert result["unlinked_transfers"] == 1
    other = reload(db, Transaction, back.id)
    assert other.is_transfer is True and other.transfer_target_account_id == courant.id
    assert other.linked_transaction_id is None


def test_delete_is_all_or_nothing_on_unknown_id(db):
    account = make_account(db)
    txn = make_txn(db, account)

    message = fails("delete_transactions", {"transaction_ids": [txn.id, 999], "reason": "x"})

    assert "999" in message and "rien n'a été supprimé" in message
    assert reload(db, Transaction, txn.id) is not None


def test_delete_refusals(db):
    account = make_account(db)
    txn = make_txn(db, account)

    assert "Aucune opération" in fails("delete_transactions", {"transaction_ids": [], "reason": "x"})
    assert "raison" in fails("delete_transactions", {"transaction_ids": [txn.id], "reason": "  "})
    too_many = list(range(1, 102))
    assert "100 au maximum" in fails(
        "delete_transactions", {"transaction_ids": too_many, "reason": "x"}
    )
    assert call("delete_transactions", {"transaction_ids": [txn.id]}).is_error


# ---- get_transaction_splits / update_transaction_splits ----


def _split_txn(db, account, electricity, advance):
    """A split purchase of -1877.08: 900 in electricity, 977.08 in advance."""
    txn = make_txn(db, account, amount=-1877.08, payee="ALLO SOLAR", is_split=True)
    add(db, TransactionSplit(transaction_id=txn.id, category_id=electricity.id, amount=-900.0))
    add(db, TransactionSplit(transaction_id=txn.id, category_id=advance.id, amount=-977.08, memo="acompte"))
    return txn


def splits_args(txn_id, parts, reason="panneaux solaires = travaux"):
    """Arguments of update_transaction_splits for (category_id, amount, memo) parts."""
    return {
        "transaction_id": txn_id,
        "splits": [{"category_id": c, "amount": a, "memo": m} for c, a, m in parts],
        "reason": reason,
    }


def test_get_transaction_splits_lists_parts_with_paths(db):
    account = make_account(db)
    bills = make_category(db, "Factures")
    electricity = make_category(db, "Électricité", parent_id=bills.id)
    advance = make_category(db, "Avance")
    txn = _split_txn(db, account, electricity, advance)
    plain = make_txn(db, account)

    out = ok("get_transaction_splits", {"transaction_id": txn.id})

    assert out["is_split"] is True and out["amount"] == -1877.08
    parts = {part["category_path"]: part for part in out["splits"]}
    assert parts["Factures > Électricité"]["amount"] == -900.0
    assert parts["Avance"]["memo"] == "acompte"
    assert ok("get_transaction_splits", {"transaction_id": plain.id})["splits"] == []
    assert "introuvable" in fails("get_transaction_splits", {"transaction_id": 999}).lower()


def test_update_splits_changes_one_category_after_a_backup(db):
    _ensure_db_file()
    before = _backups()
    account = make_account(db)
    electricity = make_category(db, "Électricité")
    advance = make_category(db, "Avance")
    works = make_category(db, "Travaux")
    txn = _split_txn(db, account, electricity, advance)

    out = ok("update_transaction_splits", splits_args(
        txn.id, [(works.id, -900.0, None), (advance.id, -977.08, "acompte")]
    ))

    assert {p["category_id"] for p in out["previous_splits"]} == {electricity.id, advance.id}
    assert sorted((p["category_id"], p["amount"]) for p in out["splits"]) == sorted(
        [(works.id, -900.0), (advance.id, -977.08)]
    )
    assert out["backup"].startswith("newmoney_") and len(_backups() - before) == 1
    stored = db.exec(select(TransactionSplit).where(TransactionSplit.transaction_id == txn.id)).all()
    assert {s.category_id for s in stored} == {works.id, advance.id}
    assert [s.memo for s in stored if s.category_id == advance.id] == ["acompte"]
    saved = reload(db, Transaction, txn.id)
    assert saved.amount == -1877.08 and saved.is_split is True


def test_update_splits_can_split_a_plain_operation(db):
    account = make_account(db)
    food = make_category(db, "Courses")
    home = make_category(db, "Maison")
    txn = make_txn(db, account, amount=-60.0, category_id=food.id)

    out = ok("update_transaction_splits", splits_args(txn.id, [(food.id, -40.0, None), (home.id, -20.0, "ampoules")]))

    assert out["is_split"] is True and len(out["splits"]) == 2
    assert out["previous_splits"] == []


def test_update_splits_refusals_write_nothing(db):
    _ensure_db_file()
    account = make_account(db)
    electricity = make_category(db, "Électricité")
    advance = make_category(db, "Avance")
    archived = make_category(db, "Ancienne", is_archived=True)
    txn = _split_txn(db, account, electricity, advance)
    transfer = make_txn(db, account, amount=-50.0, is_transfer=True)
    before = _backups()

    assert "somme des parts" in fails("update_transaction_splits", splits_args(
        txn.id, [(electricity.id, -900.0, None), (advance.id, -977.0, None)]
    ))
    assert "deux parts" in fails("update_transaction_splits", splits_args(txn.id, [(advance.id, -1877.08, None)]))
    assert "nulle" in fails("update_transaction_splits", splits_args(
        txn.id, [(electricity.id, 0.0, None), (advance.id, -1877.08, None)]
    ))
    assert "archivée" in fails("update_transaction_splits", splits_args(
        txn.id, [(archived.id, -900.0, None), (advance.id, -977.08, None)]
    ))
    assert "introuvable" in fails("update_transaction_splits", splits_args(
        txn.id, [(999, -900.0, None), (advance.id, -977.08, None)]
    ))
    assert "virement" in fails("update_transaction_splits", splits_args(
        transfer.id, [(electricity.id, -25.0, None), (advance.id, -25.0, None)]
    ))
    assert "raison" in fails("update_transaction_splits", splits_args(
        txn.id, [(advance.id, -900.0, None), (electricity.id, -977.08, None)], reason=" "
    ))

    assert _backups() == before
    stored = db.exec(select(TransactionSplit).where(TransactionSplit.transaction_id == txn.id)).all()
    assert {(s.category_id, s.amount) for s in stored} == {(electricity.id, -900.0), (advance.id, -977.08)}
