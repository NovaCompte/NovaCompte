"""Rules attached to a category, listed before a change of name, type or parent (I-236)."""

from fastapi.testclient import TestClient
from sqlmodel import Session

from backend.main import app
from backend.models import Category, Rule
from backend.services import categories_service
from tests.test_mcp_tools_write import add, db, make_category  # noqa: F401


def _setup(session: Session) -> dict:
    """Factures > Internet with a named rule, Factures with an unnamed one, Loisirs without rule."""
    bills = make_category(session, "Factures")
    internet = make_category(session, "Internet", parent_id=bills.id)
    leisure = make_category(session, "Loisirs")
    add(session, Rule(field="payee", match_type="contient", pattern="FREE", category_id=internet.id, name="Free box"))
    add(session, Rule(field="memo", match_type="exact", pattern="EDF", category_id=bills.id, status="proposed"))
    return {"bills": bills.id, "internet": internet.id, "leisure": leisure.id}


def test_rules_of_a_parent_include_its_sub_categories(db):
    ids = _setup(db)

    rules = categories_service.rules_using_category(db, ids["bills"])

    assert [(r["label"], r["category_path"], r["status"]) for r in rules] == [
        ("Free box", "Factures > Internet", "active"),
        ("Mémo exact « EDF »", "Factures", "proposed"),
    ]
    assert [r["label"] for r in categories_service.rules_using_category(db, ids["internet"])] == ["Free box"]
    assert categories_service.rules_using_category(db, ids["leisure"]) == []


def test_only_name_kind_or_parent_changes_report_the_rules(db):
    ids = _setup(db)
    affected = categories_service.rules_affected_by_change

    assert affected(db, ids["internet"], {"color": "#000000", "report_group": "X"}) == []
    assert affected(db, ids["internet"], {"name": "Internet"}) == []
    assert len(affected(db, ids["internet"], {"name": "Box"})) == 1
    assert len(affected(db, ids["internet"], {"parent_id": ids["leisure"]})) == 1
    assert len(affected(db, ids["bills"], {"kind": "transfert"})) == 2


def test_rules_route(db):
    ids = _setup(db)
    client = TestClient(app)

    response = client.get(f"/categories/{ids['internet']}/rules")

    assert response.status_code == 200
    assert [rule["label"] for rule in response.json()] == ["Free box"]
    assert client.get("/categories/9999/rules").status_code == 404
