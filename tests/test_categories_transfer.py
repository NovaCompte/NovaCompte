"""Export and import of the category tree (backend/services/categories_transfer.py, /categories routes)."""

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import get_db_session
from backend.main import app
from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    PayeeMemory,
    Rule,
    Transaction,
    TransactionSplit,
)
from backend.services import categories_transfer as ct
from backend.services.errors import ValidationError

TARGET_CSV = (
    "Type;Catégorie;Sous-catégorie\nDÉPENSES;Alimentation;Courses\nDÉPENSES;Alimentation;Restaurant\n"
    "DÉPENSES;Sorties;Cinéma\nREVENUS;Salaire\n"
)


@pytest.fixture
def engine(tmp_path: Path):
    """A file database with every table."""
    engine = create_engine(f"sqlite:///{tmp_path / 'cat.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return engine


@pytest.fixture
def client(engine):
    """A test client whose routes use the engine above."""

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def _tree(session: Session) -> dict:
    """Build Alimentation (Courses, Restaurant archived), Loisirs (Cinema), Salaire (revenu) and one account."""
    alim = Category(name="Alimentation", kind="depense", report_group="Vie courante", color="#112233")
    loisirs = Category(name="Loisirs", kind="depense")
    salaire = Category(name="Salaire", kind="revenu")
    session.add_all([alim, loisirs, salaire])
    session.flush()
    session.add_all(
        [
            Category(name="Courses", kind="depense", parent_id=alim.id),
            Category(name="Restaurant", kind="depense", parent_id=alim.id, is_archived=True),
            Category(name="Cinema", kind="depense", parent_id=loisirs.id),
        ]
    )
    account = Account(name="Compte", type="courant", opening_date=date(2026, 1, 1))
    session.add(account)
    session.commit()
    tree = {c.name: c for c in session.exec(select(Category)).all()}
    tree["_account"] = account
    return tree


def _txn(session: Session, account: Account, category: Category, payee: str = "X") -> Transaction:
    """Add one categorized transaction."""
    transaction = Transaction(
        account_id=account.id, date=date(2026, 1, 2), amount=-10, raw_payee=payee, payee=payee,
        category_id=category.id, category_source="manual",
    )
    session.add(transaction)
    session.commit()
    return transaction


def test_fold_ignores_case_and_accents():
    assert ct.fold("  Épicerie ") == ct.fold("EPICERIE")


def test_export_csv_lists_parents_before_children_with_counts(engine):
    with Session(engine) as session:
        tree = _tree(session)
        _txn(session, tree["_account"], tree["Courses"])
        text = ct.export_csv(session)
    assert text.startswith("﻿")
    lines = text.lstrip("﻿").splitlines()
    assert lines[0] == ";".join(ct.CSV_HEADER)
    assert lines[1] == "DÉPENSES;Alimentation;;Vie courante;#112233;;0"
    assert lines[2] == "DÉPENSES;Alimentation;Courses;;;;1"
    assert lines[3] == "DÉPENSES;Alimentation;Restaurant;;;oui;0"
    assert lines[-1].startswith("REVENUS;Salaire;;")


def test_csv_round_trip_changes_nothing(engine):
    with Session(engine) as session:
        _tree(session)
        entries = ct.parse_file("c.csv", ct.export_csv(session).encode("utf-8"))
        report = ct.analyze_import(session, entries)
    assert report["created"] == [] and report["updated"] == [] and report["lost"] == []
    assert report["unchanged"] == 6


def test_json_round_trip_changes_nothing(engine):
    with Session(engine) as session:
        _tree(session)
        text = ct.export_json(session)
        assert json.loads(text)["format"] == ct.JSON_FORMAT
        report = ct.analyze_import(session, ct.parse_file("c.json", text.encode("utf-8")))
    assert report["created"] == [] and report["updated"] == [] and report["lost"] == []


def test_parse_seed_csv_with_four_columns_and_implicit_parent():
    text = "Type;Catégorie;Sous-catégorie;Groupe de catégories\nDÉPENSES;Auto;Essence;Transport\nREVENUS;Paie;;\n"
    entries = ct.parse_csv(text)
    assert sorted(e["path"] for e in entries) == ["Auto", "Auto:Essence", "Paie"]
    assert next(e for e in entries if e["name"] == "Essence")["report_group"] == "Transport"


def test_parse_csv_reads_the_2026_11_17_export_columns():
    text = "﻿Type;Catégorie;Sous-catégorie;Groupe de catégories;Archivée;Nb opérations\nDÉPENSES;A;B;;oui;3\n"
    assert next(e for e in ct.parse_csv(text) if e["name"] == "B")["is_archived"] is True


def test_parse_file_reads_a_cp1252_csv():
    """A CSV saved by Excel in the Windows encoding still reads."""
    content = "Type;Catégorie\nDÉPENSES;Épargne\n".encode("cp1252")
    assert ct.parse_file("c.csv", content)[0]["name"] == "Épargne"


@pytest.mark.parametrize(
    "text, message",
    [
        ("Type;Catégorie\nAUTRE;X\n", "type inconnu"),
        ("Nom;Truc\nX;Y\n", "En-tete CSV"),
        ("Type;Catégorie;Couleur\nDÉPENSES;X;rouge\n", "couleur invalide"),
        ("Type;Catégorie\nDÉPENSES;Divers\nREVENUS;Divers\n", "deux types"),
    ],
)
def test_parse_csv_errors(text, message):
    with pytest.raises(ValidationError, match=message):
        ct.parse_csv(text)


def test_parse_json_rejects_three_levels_and_kind_mismatch():
    three = {"categories": [
        {"id": 1, "name": "A", "kind": "depense"},
        {"id": 2, "parent_id": 1, "name": "B", "kind": "depense"},
        {"id": 3, "parent_id": 2, "name": "C", "kind": "depense"},
    ]}
    with pytest.raises(ValidationError, match="trois niveaux"):
        ct.parse_json(json.dumps(three))
    mismatch = {"categories": [
        {"id": 1, "name": "A", "kind": "depense"},
        {"id": 2, "parent_id": 1, "name": "B", "kind": "revenu"},
    ]}
    with pytest.raises(ValidationError, match="type"):
        ct.parse_json(json.dumps(mismatch))


def test_analyze_reports_created_updated_and_lost_with_usage(engine):
    with Session(engine) as session:
        tree = _tree(session)
        _txn(session, tree["_account"], tree["Cinema"])
        session.add(Rule(field="payee", match_type="contient", pattern="UGC", category_id=tree["Cinema"].id))
        session.commit()
        text = (
            "Type;Catégorie;Sous-catégorie;Groupe de catégories;Couleur\n"
            "DÉPENSES;ALIMENTATION;;Vie courante;#445566\n"
            "DÉPENSES;Alimentation;Courses\n"
            "DÉPENSES;Alimentation;Restaurant\n"
            "DÉPENSES;Sorties;Cinéma\n"
            "REVENUS;Salaire\n"
        )
        report = ct.analyze_import(session, ct.parse_csv(text))
    assert {c["path"] for c in report["created"]} == {"Sorties", "Sorties:Cinéma"}
    updated = {u["path"]: u["changes"] for u in report["updated"]}
    assert set(updated["ALIMENTATION"]) == {"nom", "couleur"}
    assert updated["Alimentation:Restaurant"] == ["archivage"]
    lost = {item["path"]: item for item in report["lost"]}
    assert set(lost) == {"Loisirs", "Loisirs:Cinema"}
    assert lost["Loisirs:Cinema"]["transactions"] == 1 and lost["Loisirs:Cinema"]["rules"] == 1
    assert any(t["path"] == "Sorties:Cinéma" for t in report["targets"])


def test_apply_moves_uses_to_the_replacement_and_deletes_lost(engine):
    with Session(engine) as session:
        tree = _tree(session)
        account = tree["_account"]
        moved = _txn(session, account, tree["Cinema"], payee="UGC")
        split_owner = _txn(session, account, tree["Courses"])
        session.add(TransactionSplit(transaction_id=split_owner.id, category_id=tree["Cinema"].id, amount=-5))
        session.add(Rule(field="payee", match_type="contient", pattern="UGC", category_id=tree["Cinema"].id))
        session.add(PayeeMemory(normalized_payee="ugc", category_id=tree["Cinema"].id, hit_count=2))
        session.add(CategorySuggestion(transaction_id=moved.id, category_id=tree["Loisirs"].id))
        session.commit()
        cinema_id, loisirs_id = tree["Cinema"].id, tree["Loisirs"].id
        target = ct.entry_key("depense", "Sorties", "Cinéma")

        result = ct.apply_import(session, ct.parse_csv(TARGET_CSV), {str(cinema_id): target, str(loisirs_id): None})

        new_cinema = session.exec(select(Category).where(Category.name == "Cinéma")).one()
        assert result["created"] == 2 and result["deleted"] == 2
        assert result["transactions_moved"] == 1 and result["splits_moved"] == 1 and result["rules_moved"] == 1
        assert session.get(Transaction, moved.id).category_id == new_cinema.id
        assert session.exec(select(TransactionSplit)).one().category_id == new_cinema.id
        assert session.exec(select(Rule)).one().category_id == new_cinema.id
        assert session.exec(select(PayeeMemory)).one().category_id == new_cinema.id
        assert session.exec(select(CategorySuggestion)).all() == []
        assert session.get(Category, cinema_id) is None and session.get(Category, loisirs_id) is None
        assert session.exec(select(Category).where(Category.name == "Restaurant")).one().is_archived is False


def test_apply_without_replacement_clears_and_deletes_rules(engine):
    with Session(engine) as session:
        tree = _tree(session)
        transaction = _txn(session, tree["_account"], tree["Cinema"])
        session.add(Rule(field="payee", match_type="contient", pattern="UGC", category_id=tree["Cinema"].id))
        session.commit()
        result = ct.apply_import(session, ct.parse_csv("Type;Catégorie;Sous-catégorie\nDÉPENSES;Alimentation;Courses\n"), {})
        assert result["rules_deleted"] == 1
        cleared = session.get(Transaction, transaction.id)
        assert cleared.category_id is None and cleared.category_source is None
        assert sorted(c.name for c in session.exec(select(Category)).all()) == ["Alimentation", "Courses"]


def test_apply_merges_payee_memory_twins(engine):
    with Session(engine) as session:
        tree = _tree(session)
        session.add(PayeeMemory(normalized_payee="ugc", category_id=tree["Cinema"].id, hit_count=2))
        session.add(PayeeMemory(normalized_payee="ugc", category_id=tree["Courses"].id, hit_count=3))
        session.commit()
        entries = ct.parse_csv("Type;Catégorie;Sous-catégorie\nDÉPENSES;Alimentation;Courses\n")
        ct.apply_import(session, entries, {str(tree["Cinema"].id): ct.entry_key("depense", "Alimentation", "Courses")})
        assert session.exec(select(PayeeMemory)).one().hit_count == 5


def test_apply_keeps_icons_on_a_csv_import(engine):
    """A CSV has no icon column: the database icons stay."""
    with Session(engine) as session:
        tree = _tree(session)
        tree["Salaire"].icon = "wallet"
        session.add(tree["Salaire"])
        session.commit()
        ct.apply_import(session, ct.parse_csv("Type;Catégorie\nREVENUS;Salaire\n"), {})
        assert session.exec(select(Category).where(Category.name == "Salaire")).one().icon == "wallet"


def test_apply_rejects_an_unknown_target(engine):
    with Session(engine) as session:
        _tree(session)
        entries = ct.parse_csv("Type;Catégorie\nDÉPENSES;Alimentation\n")
        with pytest.raises(ValidationError, match="inconnue"):
            ct.apply_import(session, entries, {"1": "depense||nope"})


def test_routes_export_analyze_apply(client, engine):
    with Session(engine) as session:
        _tree(session)
    exported = client.get("/categories/export?format=csv")
    assert exported.status_code == 200
    assert "attachment" in exported.headers["content-disposition"]
    assert client.get("/categories/export?format=json").json()["format"] == ct.JSON_FORMAT
    assert client.get("/categories/export?format=xml").status_code == 422

    csv_text = "Type;Catégorie\nDÉPENSES;Alimentation\nDÉPENSES;Voyages\n"
    analyzed = client.post("/categories/import/analyze", files={"file": ("c.csv", csv_text.encode("utf-8"), "text/csv")})
    assert analyzed.status_code == 200
    report = analyzed.json()
    assert [c["path"] for c in report["created"]] == ["Voyages"]

    applied = client.post("/categories/import/apply", json={"entries": report["entries"], "replacements": {}})
    assert applied.status_code == 200, applied.text
    assert sorted(c["name"] for c in client.get("/categories").json()) == ["Alimentation", "Voyages"]


def test_route_analyze_returns_422_on_a_bad_file(client):
    response = client.post("/categories/import/analyze", files={"file": ("c.csv", b"Type;Categorie\nZZZ;X\n", "text/csv")})
    assert response.status_code == 422
    assert "type inconnu" in response.json()["detail"]
