"""The Regles tab in a real browser: editor, apply, proposed rules, payees and classifier settings.

A rule rewrites the category of operations, so each journey reads the operations and the rules
back from the server. The base is shared by the run: every test files only payees of its own
(patterns no demo operation matches), deletes its rules and puts the settings back.
"""

import itertools
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab
from tests.e2e.test_e2e_categories import made  # noqa: F401 - cleanup fixture

_numbers = itertools.count(1)


def unique(label: str) -> str:
    """A name, upper case, that no other test uses and that contains no other test's name."""
    return f"E2ERG {label} {next(_numbers)}X".upper()


@pytest.fixture
def own(server, made):  # noqa: F811
    """A category, an account and helpers of the test; its rules are deleted afterwards."""
    client = server["client"]

    class Own:
        def category(self) -> dict:
            response = client.post("/categories", json={"name": unique("rubrique"), "kind": "depense"})
            assert response.status_code == 201, response.text
            made["categories"].append(response.json()["id"])
            return response.json()

        def account(self) -> dict:
            response = client.post("/accounts", json={"name": unique("compte"), "type": "courant", "currency": "EUR",
                                                      "opening_balance": 0, "opening_date": "2026-01-01"})
            assert response.status_code == 201, response.text
            made["accounts"].append(response.json()["id"])
            return response.json()

        def operation(self, account: dict, payee: str, amount: float = -10.0, **fields) -> dict:
            response = client.post("/transactions", json={"account_id": account["id"], "date": "2026-11-10",
                                                          "amount": amount, "payee": payee, **fields})
            assert response.status_code in (200, 201), response.text
            return response.json()

        def rule(self, pattern: str, category: dict, **fields) -> dict:
            response = client.post("/rules", json={"field": "payee", "match_type": "contient", "pattern": pattern,
                                                   "category_id": category["id"], **fields})
            assert response.status_code == 201, response.text
            return response.json()

        def rules(self, pattern: str) -> list[dict]:
            """The rules of the server (proposed ones included) that carry this pattern."""
            return [row for row in client.get("/rules").json() if row["pattern"] == pattern]

        def categories_of(self, account: dict) -> dict[str, int | None]:
            """Category of each operation of the account, by payee."""
            return {row["payee"]: row["category_id"]
                    for row in client.get(f"/accounts/{account['id']}/transactions").json()}

    yield Own()
    for row in client.get("/rules").json():
        if row["pattern"].startswith("E2ERG"):
            client.delete(f"/rules/{row['id']}")


def open_rules(page, subview: str | None = None) -> None:
    """Show the Regles tab, on one of its sub-views when asked."""
    open_tab(page, "regles")
    if subview:
        page.click(f'button[data-subview="rules-view-{subview}"]')


def choose_category(page, category: dict) -> None:
    """Pick the target of the rule editor in its searchable list."""
    # The only searchable list of the editor (the others are plain selects).
    combo = page.locator("#rule-editor").get_by_role("combobox", name="Catégorie ou virement")
    combo.click()
    combo.fill(category["name"])
    page.locator("#combo-popup [role=option]", has_text=category["name"]).click()


def table_row(page, rule: dict):
    """The line of a rule in the list."""
    return page.locator(f'#rules-tbody tr[data-rule-id="{rule["id"]}"]')


def test_a_new_rule_is_previewed_saved_then_applied_to_the_uncategorized_only(page, own):
    target, other, account = own.category(), own.category(), own.account()
    pattern = unique("boulanger")
    own.operation(account, f"{pattern} UN")
    own.operation(account, f"{pattern} DEUX")
    own.operation(account, f"{pattern} DEJA", category_id=other["id"])
    open_rules(page)
    page.click("#rule-new")
    page.get_by_role("textbox", name="Motif").fill(pattern)
    preview = page.locator("#rule-preview")
    expect(preview.locator(".rule-preview-summary")).to_have_text("3 opérations correspondantes, dont 2 non catégorisées")

    page.click("#rule-save")
    expect(page.locator("#app-toast")).to_contain_text("Choisir une catégorie ou un virement")
    assert own.rules(pattern) == []

    choose_category(page, target)
    expect(preview.locator(".rule-preview-summary")).to_contain_text("1 changerait de catégorie")
    expect(preview.locator("tbody tr")).to_have_count(3)
    page.click("#rule-save")
    expect(page.locator("#app-toast")).to_contain_text("Règle enregistrée")
    (rule,) = own.rules(pattern)
    assert rule["status"] == "active" and rule["category_id"] == target["id"]
    expect(page.locator("#rule-editor-title")).to_have_text(f"Modifier la règle #{rule['id']}")
    # Saving alone files nothing.
    assert list(own.categories_of(account).values()).count(None) == 2

    page.click("#rule-apply-uncategorized")
    expect(page.locator("#app-toast")).to_contain_text("2 opérations catégorisées")
    assert own.categories_of(account) == {f"{pattern} UN": target["id"], f"{pattern} DEUX": target["id"],
                                          f"{pattern} DEJA": other["id"]}
    assert len(own.rules(pattern)) == 1


def test_applying_to_every_operation_asks_first_and_cancelling_writes_nothing(page, own):
    target, other, account = own.category(), own.category(), own.account()
    pattern = unique("garage")
    own.operation(account, f"{pattern} NEUF")
    own.operation(account, f"{pattern} CLASSE", category_id=other["id"])
    open_rules(page)
    page.click("#rule-new")
    page.get_by_role("textbox", name="Motif").fill(pattern)
    choose_category(page, target)

    page.click("#rule-apply-all")
    expect(page.locator("#app-dialog-message")).to_have_text(
        "1 opération déjà catégorisée changera de catégorie, 1 non catégorisée sera catégorisée.")
    page.click("#app-dialog-cancel")
    assert own.rules(pattern) == []
    assert own.categories_of(account) == {f"{pattern} NEUF": None, f"{pattern} CLASSE": other["id"]}

    page.click("#rule-apply-all")
    page.click("#app-dialog-confirm")
    expect(page.locator("#app-toast")).to_contain_text("2 opérations catégorisées")
    assert set(own.categories_of(account).values()) == {target["id"]}
    assert len(own.rules(pattern)) == 1


def test_a_disabled_rule_stays_disabled_when_it_is_edited_and_is_not_applied(page, own):
    target, account = own.category(), own.account()
    pattern = unique("cinema")
    rule = own.rule(pattern, target)
    open_rules(page)
    page.fill("#rules-filter-text", pattern.lower())
    expect(page.locator("#rules-tbody tr")).to_have_count(1)
    table_row(page, rule).get_by_role("checkbox", name="Règle active").click()
    expect(table_row(page, rule)).to_have_class(re.compile("rule-disabled"))
    assert own.rules(pattern)[0]["status"] == "disabled"

    table_row(page, rule).get_by_role("button", name="Modifier cette règle").click()
    expect(page.locator("#rule-editor-hint")).to_contain_text("Règle désactivée")
    expect(page.locator("#rule-apply-uncategorized")).to_be_disabled()
    expect(page.locator("#rule-apply-all")).to_be_disabled()
    page.click("#rule-add-condition")
    second = page.locator(".rule-condition-row").nth(1)
    second.get_by_role("combobox", name="Champ").select_option("memo")
    second.get_by_role("textbox", name="Motif").fill("seance")
    page.select_option("#rule-direction", "expense")
    page.fill("#rule-amount-min", "5")
    page.fill("#rule-amount-max", "50")
    page.select_option("#rule-account", str(account["id"]))
    page.fill("#rule-priority", "7")
    page.fill("#rule-name", "Sorties E2E")
    page.click("#rule-save")

    expect(table_row(page, rule)).to_contain_text("Sorties E2E")
    expect(table_row(page, rule)).to_contain_text("Mémo contient seance (Dépense, montant >= 5, montant <= 50)")
    (held,) = own.rules(pattern)
    assert held["status"] == "disabled"
    assert held["extra_conditions"] == [{"field": "memo", "match_type": "contient", "pattern": "seance"}]
    assert (held["direction"], held["amount_min"], held["amount_max"], held["scope_account_id"], held["priority"]) == (
        "expense", 5, 50, account["id"], 7)

    # Reopened, the editor shows the rule as saved; removing the second condition removes it.
    page.click("#rule-editor-close")
    table_row(page, rule).get_by_role("button", name="Modifier cette règle").click()
    expect(page.locator(".rule-condition-row")).to_have_count(2)
    expect(page.locator("#rule-amount-max")).to_have_value("50")
    page.locator(".rule-condition-row").nth(1).get_by_role("button", name="Retirer").click()
    page.click("#rule-save")
    expect(table_row(page, rule)).not_to_contain_text("Mémo contient")
    assert own.rules(pattern)[0]["extra_conditions"] == []


def test_deleting_a_rule_leaves_the_filed_operations_as_they_are(page, own):
    target, account = own.category(), own.account()
    pattern = unique("piscine")
    own.operation(account, pattern, category_id=target["id"])
    rule = own.rule(pattern, target)
    open_rules(page)
    delete = table_row(page, rule).get_by_role("button", name="Supprimer cette règle")
    delete.click()
    page.click("#app-dialog-cancel")
    assert len(own.rules(pattern)) == 1
    delete.click()
    page.click("#app-dialog-confirm")

    expect(table_row(page, rule)).to_have_count(0)
    assert own.rules(pattern) == []
    assert own.categories_of(account) == {pattern: target["id"]}


def test_proposed_rules_are_rejected_activated_one_by_one_or_all_at_once(page, own):
    target = own.category()
    patterns = [unique("propose") for _ in range(4)]
    rules = [own.rule(pattern, target, status="proposed", note="Vu trois fois") for pattern in patterns]
    open_rules(page)
    card = lambda rule: page.locator(f'#rules-proposed .rule-card[data-rule-id="{rule["id"]}"]')
    status = lambda index: [row["status"] for row in own.rules(patterns[index])]
    expect(card(rules[0])).to_contain_text("Vu trois fois")
    expect(page.locator("#rules-proposed-badge")).to_have_text("4")

    card(rules[0]).get_by_role("button", name="Rejeter").click()
    page.click("#app-dialog-cancel")
    assert status(0) == ["proposed"]
    card(rules[0]).get_by_role("button", name="Rejeter").click()
    page.click("#app-dialog-confirm")
    expect(card(rules[0])).to_have_count(0)
    assert status(0) == []

    card(rules[1]).get_by_role("button", name="Activer").click()
    expect(table_row(page, rules[1])).to_be_visible()
    assert status(1) == ["active"] and status(2) == ["proposed"]

    page.click("#rules-activate-all")
    expect(page.locator("#app-dialog-title")).to_have_text("Activer les 2 règles proposées ?")
    page.click("#app-dialog-cancel")
    assert status(2) == ["proposed"] == status(3)
    page.click("#rules-activate-all")
    page.click("#app-dialog-confirm")
    expect(page.locator("#rules-proposed-card")).to_be_hidden()
    expect(page.locator("#rules-proposed-badge")).to_be_hidden()
    assert status(2) == ["active"] == status(3)


def test_the_diagnostic_names_the_winning_rule_and_starts_a_rule_from_an_unknown_payee(page, own):
    account, first, second = own.account(), own.category(), own.category()
    conflicting, unknown = unique("conflit"), unique("inconnu")
    own.operation(account, conflicting)
    own.operation(account, unknown)
    own.rule(conflicting, first, priority=1)
    winner = own.rule(conflicting[:-1], second, priority=9)
    open_rules(page, "diagnostic")
    conflict = page.locator("#rules-conflicts tbody tr", has_text=conflicting)
    expect(conflict.locator("td").last).to_have_text(f"#{winner['id']}")

    row = page.locator("#rules-unrecognized tbody tr", has_text=unknown)
    row.get_by_role("button", name="Créer une règle").click()
    expect(page.locator("#rule-editor")).to_be_visible()
    expect(page.locator("#rule-editor-title")).to_have_text("Nouvelle règle")
    # The draft is the bank label without its numbered words.
    expect(page.get_by_role("textbox", name="Motif")).to_have_value("INCONNU")


def test_payees_are_merged_after_a_confirmation_and_one_can_start_a_rule(page, own):
    account = own.account()
    stem = unique("epicier")
    first, second, merged = f"{stem} PARIS", f"{stem} LYON", f"{stem} SEUL"
    own.operation(account, first)
    own.operation(account, first, -12)
    own.operation(account, second)
    open_rules(page, "payees")
    page.fill("#payees-search", stem)
    rows = page.locator("#payees-tbody tr")
    expect(rows).to_have_count(2)
    button = page.locator("#payees-merge-button")
    expect(button).to_be_disabled()
    rows.filter(has_text=first).get_by_role("checkbox").check()
    expect(page.locator("#payees-merge-name")).to_have_value(first)
    rows.filter(has_text=second).get_by_role("checkbox").check()
    page.fill("#payees-merge-name", merged)
    button.click()
    expect(page.locator("#app-dialog-message")).to_have_text("2 libellé(s), 3 opération(s) concernée(s).")
    page.click("#app-dialog-cancel")
    assert set(own.categories_of(account)) == {first, second}
    button.click()
    page.click("#app-dialog-confirm")

    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(merged)
    expect(button).to_be_disabled()
    assert set(own.categories_of(account)) == {merged}

    rows.first.get_by_role("button", name="Créer une règle").click()
    expect(page.locator("#rule-editor")).to_be_visible()
    # The draft comes from the bank label, which a rename leaves alone: the next imports carry it.
    expect(page.get_by_role("textbox", name="Motif")).to_have_value("EPICIER LYON")


def test_the_classifier_is_evaluated_and_a_threshold_outside_0_to_1_is_refused(page, server):
    client = server["client"]
    key = "classifier_suggest_threshold"
    previous = client.get(f"/settings/{key}")
    before = (previous.json().get("value") if previous.status_code == 200 else None) or "0.6"
    try:
        open_rules(page, "classifier")
        field = page.locator("#classifier-suggest-threshold")
        expect(field).to_have_value(str(float(before)).removesuffix(".0"))
        field.fill("0.7")
        field.press("Tab")
        expect(page.locator("#app-toast")).to_contain_text("Seuil enregistré")
        assert client.get(f"/settings/{key}").json()["value"] == "0.7"

        field.fill("2")
        field.press("Tab")
        expect(page.locator("#app-toast")).to_contain_text("entre 0 et 1")
        expect(field).to_have_value("0.7")
        assert client.get(f"/settings/{key}").json()["value"] == "0.7"

        page.click("#classifier-evaluate")
        expect(page.locator("#classifier-evaluation-info")).to_contain_text("Entraînement :")
        expect(page.locator("#classifier-evaluation tbody tr").first).to_contain_text("%")
        expect(page.locator("#classifier-evaluate")).to_be_enabled()
    finally:
        client.put(f"/settings/{key}", json={"value": before})
