"""MCP tools category_usage, merge_category and delete_category (cleaning up the category tree)."""

from datetime import date

from sqlmodel import Session, select

from backend.mcp.tools import TOOL_KINDS
from backend.models import Category, PayeeMemory, Rule, Transaction
from tests.test_mcp_tools_write import add, db, fails, make_account, make_category, ok, reload  # noqa: F401


def _tree(session: Session) -> dict:
    """An old "Baby" next to "Enfants", one operation, one rule and one memory on "Baby"."""
    family = make_category(session, "Famille")
    baby = make_category(session, "Baby", parent_id=family.id)
    children = make_category(session, "Enfants", parent_id=family.id)
    account = make_account(session)
    tx = add(session, Transaction(
        account_id=account.id, date=date(2026, 2, 1), amount=-20.0, raw_payee="CRECHE", payee="CRECHE",
        category_id=baby.id, category_source="rule",
    ))
    add(session, Rule(field="payee", match_type="contient", pattern="CRECHE", category_id=baby.id))
    add(session, PayeeMemory(normalized_payee="creche", category_id=baby.id, hit_count=2))
    return {"family": family.id, "baby": baby.id, "children": children.id, "tx": tx.id, "account": account.id}


def test_kinds():
    assert TOOL_KINDS["category_usage"] == "lecture"
    assert TOOL_KINDS["merge_category"] == "écriture"
    assert TOOL_KINDS["delete_category"] == "écriture"


def test_usage_says_what_a_merge_would_move(db):
    ids = _tree(db)

    out = ok("category_usage", {"category_id": ids["baby"]})

    assert out["category"]["path"] == "Famille > Baby"
    assert out["usage"] == {
        "transactions": 1, "splits": 0, "rules": 1, "memories": 1, "suggestions": 0,
        "children": 0, "loan_operations": 0,
    }
    assert out["rules_list"] == [
        {"id": out["rules_list"][0]["id"], "label": "Libellé contient « CRECHE »",
         "category_path": "Famille > Baby", "status": "active"},
    ]
    assert ok("category_usage", {"category_id": ids["family"]})["usage"]["children"] == 2
    assert "introuvable" in fails("category_usage", {"category_id": 9999}).lower()


def test_merge_moves_everything_without_marking_operations_manual(db):
    ids = _tree(db)

    out = ok("merge_category", {"source_id": ids["baby"], "target_id": ids["children"], "reason": "doublon Money"})

    assert (out["transactions_moved"], out["rules_moved"]) == (1, 1)
    assert reload(db, Category, ids["baby"]) is None
    moved = reload(db, Transaction, ids["tx"])
    assert moved.category_id == ids["children"] and moved.category_source == "rule"
    assert db.exec(select(Rule)).one().category_id == ids["children"]


def test_merge_needs_a_reason_and_keeps_the_service_refusals(db):
    ids = _tree(db)

    assert "reason" in fails("merge_category", {"source_id": ids["baby"], "target_id": ids["children"], "reason": " "})
    assert "sous-catégories" in fails("merge_category", {"source_id": ids["family"], "target_id": ids["children"], "reason": "x"})
    assert reload(db, Category, ids["baby"]) is not None


def test_merge_refuses_a_category_of_the_credits_module(db):
    ids = _tree(db)
    add(db, Transaction(
        account_id=ids["account"], date=date(2026, 3, 1), amount=-9.0, raw_payee="Echeance 1/240 - intérêts",
        payee="Echeance 1/240 - intérêts", category_id=ids["baby"], category_source="loan", loan_part="interest",
    ))

    assert ok("category_usage", {"category_id": ids["baby"]})["usage"]["loan_operations"] == 1
    assert "module Crédits" in fails("merge_category", {"source_id": ids["baby"], "target_id": ids["children"], "reason": "x"})


def test_delete_only_a_category_nothing_uses(db):
    ids = _tree(db)

    refused = fails("delete_category", {"category_id": ids["baby"], "reason": "x"})
    assert "1 opérations" in refused and "1 règles" in refused and "fusionnez" in refused
    assert "2 sous-catégories" in fails("delete_category", {"category_id": ids["family"], "reason": "x"})
    assert "reason" in fails("delete_category", {"category_id": ids["children"], "reason": ""})

    out = ok("delete_category", {"category_id": ids["children"], "reason": "vide après fusion"})

    assert out == {"deleted": ids["children"], "name": "Famille > Enfants"}
    assert reload(db, Category, ids["children"]) is None


def test_parent_emptied_by_merges_can_then_be_deleted(db):
    ids = _tree(db)
    other = make_category(db, "Foyer")
    ok("merge_category", {"source_id": ids["children"], "target_id": ids["baby"], "reason": "x"})
    # "Baby" now carries the CRECHE rule: moving it needs the user's go-ahead (I-236).
    ok("update_category", {"category_id": ids["baby"], "parent_id": other.id, "confirm_rules": True})

    ok("delete_category", {"category_id": ids["family"], "reason": "parent vide"})

    assert reload(db, Category, ids["family"]) is None


def test_update_category_lists_the_rules_and_waits_for_confirmation(db):
    """I-236: renaming, moving or retyping a category used by rules needs confirm_rules."""
    ids = _tree(db)

    message = fails("update_category", {"category_id": ids["baby"], "name": "Bebe"})

    assert "1 règle(s)" in message and "CRECHE" in message and "confirm_rules=True" in message
    assert reload(db, Category, ids["baby"]).name == "Baby"
    # The parent counts too: renaming it changes the path the rule shows.
    assert "CRECHE" in fails("update_category", {"category_id": ids["family"], "name": "Foyer"})

    out = ok("update_category", {"category_id": ids["baby"], "name": "Bebe", "confirm_rules": True})

    assert out["name"] == "Bebe"


def test_update_category_without_rule_or_harmless_change_needs_no_confirmation(db):
    ids = _tree(db)

    assert ok("update_category", {"category_id": ids["children"], "name": "Enfant"})["name"] == "Enfant"
    assert ok("update_category", {"category_id": ids["baby"], "color": "#112233"})["color"] == "#112233"
    assert ok("update_category", {"category_id": ids["baby"], "name": "Baby"})["name"] == "Baby"
