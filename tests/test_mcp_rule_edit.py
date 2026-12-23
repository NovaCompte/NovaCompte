"""MCP tools update_rule, disable_rule and delete_rule: Claude edits a rule with the user's go-ahead."""

from datetime import date

from sqlmodel import select

from backend.models import Account, Category, Rule
from backend.services import rules_service
from tests.test_mcp_rules_tools import account, add, db, fails, ok  # noqa: F401


def _rule(db, **overrides) -> Rule:
    loans = add(db, Category(name="Prêt piscine", kind="depense"))
    values = {
        "field": "payee", "match_type": "contient", "pattern": "ECHEANCE PRET", "category_id": loans.id,
        "name": "Échéance prêt piscine", "amount_min": 400.0, "note": "Saisie à la main",
    }
    values.update(overrides)
    return add(db, Rule(**values))


def test_update_rule_changes_only_the_given_fields_and_notes_why(db):
    rule = _rule(db)
    target = add(db, Category(name="Capital remboursé", kind="transfert"))

    out = ok("update_rule", {"rule_id": rule.id, "category_id": target.id, "reason": "rangement des dettes"})

    assert out["category_id"] == target.id
    assert out["pattern"] == "ECHEANCE PRET" and out["amount_min"] == 400.0 and out["status"] == "active"
    assert out["before"] == "Libellé contient ECHEANCE PRET"
    today = date.today().strftime("%d/%m/%Y")
    assert out["note"] == f"Saisie à la main\n{today}, Claude : modifiée. rangement des dettes"


def test_update_rule_can_switch_to_a_transfer_and_clear_fields(db, account):
    rule = _rule(db)
    other = add(db, Account(name="Crédit piscine", type="credit", opening_date=date(2026, 1, 1)))

    out = ok("update_rule", {
        "rule_id": rule.id, "transfer_account_id": other.id, "clear": ["amount_min", "name"], "reason": "virement",
    })

    assert out["category_id"] is None and out["transfer_account_id"] == other.id
    assert out["amount_min"] is None and out["name"] is None


def test_update_rule_keeps_a_proposed_rule_proposed_and_validates(db):
    rule = _rule(db, status="proposed", enabled=False)

    assert ok("update_rule", {"rule_id": rule.id, "pattern": "PISCINE", "reason": "x"})["status"] == "proposed"
    assert "raison" in fails("update_rule", {"rule_id": rule.id, "pattern": "X", "reason": " "})
    assert "Rien a changer" in fails("update_rule", {"rule_id": rule.id, "reason": "x"})
    assert "introuvable" in fails("update_rule", {"rule_id": rule.id, "category_id": 9999, "reason": "x"}).lower()
    assert "reguliere" in fails("update_rule", {"rule_id": rule.id, "match_type": "regex", "pattern": "(", "reason": "x"}).lower().replace("é", "e")
    assert "introuvable" in fails("update_rule", {"rule_id": 9999, "pattern": "X", "reason": "x"}).lower()


def test_disable_rule_writes_the_comment_in_the_note(db):
    rule = _rule(db, note=None)

    out = ok("disable_rule", {"rule_id": rule.id, "reason": "prêt soldé, géré par l'onglet Crédits"})

    assert out["status"] == "disabled" and out["enabled"] is False
    assert out["note"].endswith("Claude : désactivée. prêt soldé, géré par l'onglet Crédits")
    assert "raison" in fails("disable_rule", {"rule_id": rule.id, "reason": ""})


def test_delete_rule_needs_a_reason_and_removes_it(db):
    rule = _rule(db)

    assert "raison" in fails("delete_rule", {"rule_id": rule.id, "reason": ""})
    out = ok("delete_rule", {"rule_id": rule.id, "reason": "doublon de la règle de l'onglet Crédits"})

    assert out["deleted"] == rule.id
    assert out["name"] == "Échéance prêt piscine"
    assert out["conditions_text"] == "Libellé contient ECHEANCE PRET"
    assert db.exec(select(Rule)).all() == []


def test_patch_rule_refuses_unknown_or_contradictory_fields(db):
    rule = _rule(db)

    for changes, clear in (({"status": "active"}, []), ({}, ["pattern"]), ({"name": "x"}, ["name"])):
        try:
            rules_service.patch_rule(db, rule.id, changes, clear, "x")
        except Exception as exc:  # noqa: BLE001
            assert type(exc).__name__ == "ValidationError"
        else:
            raise AssertionError(f"accepted {changes} {clear}")
