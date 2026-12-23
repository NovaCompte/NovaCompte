"""Merging a category into another: every use follows, the merged one is deleted."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend import database
from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Category, PayeeMemory, Rule, SavedReport, Transaction, TransactionSplit
from backend.schemas import PivotParams
from backend.services import saved_reports_service


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(database, "BACKUPS_DIR", tmp_path / "backups")
    monkeypatch.setattr(database, "DATA_DIR", tmp_path)
    return engine


@pytest.fixture
def client(engine):
    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def _seed(engine) -> dict:
    with Session(engine) as session:
        old_parent = Category(name="Abonnement/factures", kind="depense")
        new_parent = Category(name="Factures", kind="depense")
        income = Category(name="Salaire", kind="revenu")
        session.add_all([old_parent, new_parent, income])
        session.commit()
        old = Category(name="TV/cable", kind="depense", parent_id=old_parent.id)
        new = Category(name="Abonnement TV/cable", kind="depense", parent_id=new_parent.id)
        session.add_all([old, new])
        account = Account(name="A", type="courant", currency="EUR", opening_balance=0.0, opening_date=date(2026, 1, 1))
        session.add(account)
        session.commit()
        tx = Transaction(account_id=account.id, date=date(2026, 2, 1), amount=-30.0, raw_payee="CANAL", payee="CANAL", category_id=old.id)
        split_tx = Transaction(account_id=account.id, date=date(2026, 2, 2), amount=-50.0, raw_payee="BOX", payee="BOX", is_split=True)
        session.add_all([tx, split_tx])
        session.commit()
        session.add(TransactionSplit(transaction_id=split_tx.id, category_id=old.id, amount=-50.0))
        session.add(Rule(field="payee", match_type="contient", pattern="CANAL", category_id=old.id))
        session.add(PayeeMemory(normalized_payee="canal", category_id=old.id, hit_count=3))
        session.add(PayeeMemory(normalized_payee="canal", category_id=new.id, hit_count=2))
        session.commit()
        return {"old": old.id, "new": new.id, "old_parent": old_parent.id, "income": income.id, "tx": tx.id}


def test_merge_moves_every_use_and_deletes_the_source(client, engine):
    ids = _seed(engine)
    assert client.get(f"/categories/{ids['old']}/usage").json() == {
        "transactions": 1, "splits": 1, "rules": 1, "memories": 1, "suggestions": 0,
    }

    response = client.post(f"/categories/{ids['old']}/merge", json={"target_id": ids["new"]})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["transactions_moved"], body["splits_moved"], body["rules_moved"]) == (1, 1, 1)
    assert body["backup"] and "avant fusion de categories" in body["backup"]
    with Session(engine) as session:
        assert session.get(Category, ids["old"]) is None
        assert session.get(Transaction, ids["tx"]).category_id == ids["new"]
        assert session.exec(select(TransactionSplit)).one().category_id == ids["new"]
        assert session.exec(select(Rule)).one().category_id == ids["new"]
        memories = session.exec(select(PayeeMemory)).all()
        assert [(m.category_id, m.hit_count) for m in memories] == [(ids["new"], 5)], "hit counts added up"


@pytest.mark.parametrize(
    "source, target, message",
    [
        ("old", "old", "autre catégorie"),
        ("old_parent", "new", "sous-catégories"),
        ("old", "income", "même sens"),
    ],
)
def test_merge_refusals_change_nothing(client, engine, source, target, message):
    ids = _seed(engine)
    response = client.post(f"/categories/{ids[source]}/merge", json={"target_id": ids[target]})
    assert response.status_code == 422
    assert message in response.json()["detail"]
    with Session(engine) as session:
        assert session.get(Category, ids[source]) is not None


def test_merge_into_an_archived_category_is_refused(client, engine):
    ids = _seed(engine)
    client.patch(f"/categories/{ids['new']}/archive", json={"is_archived": True})
    response = client.post(f"/categories/{ids['old']}/merge", json={"target_id": ids["new"]})
    assert response.status_code == 422 and "archivée" in response.json()["detail"]


def _make_loan_category(engine, ids: dict) -> int:
    """Turn "TV/cable"'s sibling into a category holding an operation of the Credits module."""
    with Session(engine) as session:
        loan_category = Category(name="Intérêts d'emprunt", kind="depense", parent_id=ids["old_parent"])
        session.add(loan_category)
        session.commit()
        account_id = session.exec(select(Account)).first().id
        session.add(Transaction(
            account_id=account_id, date=date(2026, 3, 1), amount=-12.0, raw_payee="Échéance 1/240 - intérêts",
            payee="Échéance 1/240 - intérêts", category_id=loan_category.id, category_source="loan", loan_part="interest",
        ))
        session.commit()
        return loan_category.id


def test_a_category_of_the_credits_module_is_neither_merged_nor_deleted(client, engine):
    """The loans module puts its operations back every day: merging or deleting would be undone."""
    ids = _seed(engine)
    loan_category = _make_loan_category(engine, ids)

    merged = client.post(f"/categories/{loan_category}/merge", json={"target_id": ids["new"]})
    deleted = client.delete(f"/categories/{loan_category}")

    assert merged.status_code == 422 and "module Crédits" in merged.json()["detail"]
    assert deleted.status_code == 409
    with Session(engine) as session:
        assert session.get(Category, loan_category) is not None
    # Merging into it stays allowed: the sync only touches its own operations.
    assert client.post(f"/categories/{ids['old']}/merge", json={"target_id": loan_category}).status_code == 200


def test_unknown_category_is_404(client, engine):
    _seed(engine)
    assert client.get("/categories/999/usage").status_code == 404
    assert client.post("/categories/999/merge", json={"target_id": 1}).status_code == 404


def test_categories_tab_offers_the_merge_button():
    client = TestClient(app)
    source = client.get("/static/js/categories.js").text
    assert 'window.ui.iconButton("merge"' in source and "function mergeCategoryWithDialog" in source
    page = client.get("/").text
    assert 'id="category-merge-dialog"' in page and 'id="category-merge-target"' in page
    assert 'symbol id="merge"' in client.get("/static/assets/icons.svg").text


def _saved_filter(engine, **filters) -> int:
    with Session(engine) as session:
        return saved_reports_service.create_saved_pivot(session, "Filtre", PivotParams(period="all", **filters)).id


def _saved_params(engine, report_id: int) -> PivotParams:
    with Session(engine) as session:
        return saved_reports_service.pivot_params_of(session.get(SavedReport, report_id))


@pytest.mark.parametrize("removal", ["delete", "merge"])
def test_saved_reports_never_filter_on_the_category_that_reuses_a_removed_id(client, engine, removal):
    """SQLite gives the highest deleted id to the next category: the favorite would then show
    an unrelated one. A filter left on a deleted category must keep matching nothing, and must
    not become empty, which would mean "every category". A merged category is followed: the
    filter moves to the target, where its operations went."""
    ids = _seed(engine)
    with Session(engine) as session:
        last = Category(name="Dernière", kind="depense")
        session.add(last)
        session.commit()
        last_id = last.id
    included = _saved_filter(engine, category_ids=[last_id])
    excluded = _saved_filter(engine, exclude_category_ids=[last_id])

    if removal == "delete":
        assert client.delete(f"/categories/{last_id}").status_code == 204
    else:
        assert client.post(f"/categories/{last_id}/merge", json={"target_id": ids["new"]}).status_code == 200

    kept = saved_reports_service.DELETED_CATEGORY_ID if removal == "delete" else ids["new"]
    assert _saved_params(engine, included).category_ids == [kept]
    assert _saved_params(engine, excluded).exclude_category_ids == (None if removal == "delete" else [ids["new"]])


def test_a_merge_never_excludes_a_target_the_filter_asks_for(client, engine):
    """Excluding the source and including the target must not end up showing nothing."""
    ids = _seed(engine)
    report = _saved_filter(engine, category_ids=[ids["new"], ids["old"]], exclude_category_ids=[ids["old"]])

    assert client.post(f"/categories/{ids['old']}/merge", json={"target_id": ids["new"]}).status_code == 200

    params = _saved_params(engine, report)
    assert (params.category_ids, params.exclude_category_ids) == ([ids["new"]], None)
