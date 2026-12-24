"""The Categories tab in a real browser: edit, merge, export and import of the tree.

Each of these rewrites what operations, rules and reports point at, so every test reads the
result back from the server. The base is shared by the run: each test works on categories of
its own; the import test sends back the tree it exported, changed only on its own categories.
"""

import itertools
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab

_numbers = itertools.count(1)


def unique(label: str) -> str:
    """A name no other test uses."""
    return f"E2ECAT {label} {next(_numbers)}"


@pytest.fixture
def made(server):
    """Ids of the rules, categories and accounts a test created, deleted afterwards."""
    created = {"rules": [], "categories": [], "accounts": []}
    yield created
    client = server["client"]
    for rule_id in created["rules"]:
        client.delete(f"/rules/{rule_id}")
    for account_id in created["accounts"]:
        for row in client.get(f"/accounts/{account_id}/transactions").json():
            client.delete(f"/transactions/{row['id']}")
        client.delete(f"/accounts/{account_id}")
    # Sub-categories first: a parent with children cannot be deleted.
    for category_id in reversed(created["categories"]):
        client.delete(f"/categories/{category_id}")


def category(server, made, name: str, **fields) -> dict:
    """Create an expense category through the API."""
    response = server["client"].post("/categories", json={"name": name, "kind": "depense", **fields})
    assert response.status_code == 201, response.text
    made["categories"].append(response.json()["id"])
    return response.json()


def operation(server, made, category_id: int) -> tuple[dict, dict]:
    """Create an account with one operation filed under category_id; return both."""
    client = server["client"]
    account = client.post("/accounts", json={"name": unique("compte"), "type": "courant", "currency": "EUR",
                                             "opening_balance": 0, "opening_date": "2026-01-01"}).json()
    made["accounts"].append(account["id"])
    response = client.post("/transactions", json={"account_id": account["id"], "date": "2026-11-10", "amount": -12.5,
                                                  "payee": unique("tiers"), "category_id": category_id})
    assert response.status_code in (200, 201), response.text
    return account, response.json()


def rule_on(server, made, category_id: int) -> dict:
    """Create a rule that files under category_id."""
    response = server["client"].post("/rules", json={"field": "payee", "match_type": "contient",
                                                     "pattern": unique("motif").upper(), "category_id": category_id})
    assert response.status_code == 201, response.text
    made["rules"].append(response.json()["id"])
    return response.json()


def categories(server) -> dict[int, dict]:
    """Categories as the server holds them, by id."""
    return {row["id"]: row for row in server["client"].get("/categories").json()}


def held_operation(server, account: dict) -> dict:
    """The single operation of an account."""
    (row,) = server["client"].get(f"/accounts/{account['id']}/transactions").json()
    return row


def row_of(page, category_id: int):
    """The line of a category in the tab."""
    return page.locator(f'#categories-list li.account-item[data-key="{category_id}"]')


def test_a_category_is_created_under_a_parent_from_the_form(page, server, made):
    parent = category(server, made, unique("parente"))
    name = unique("fille")
    open_tab(page, "categories")
    page.get_by_role("button", name="Ajouter une catégorie").click()
    page.fill("#category-form-name", name)
    page.select_option("#category-form-parent", str(parent["id"]))
    page.click("#category-form button[type=submit]")

    expect(page.locator("#categories-list li.category-child", has_text=name)).to_be_visible()
    (child,) = [row for row in categories(server).values() if row["name"] == name]
    made["categories"].append(child["id"])
    assert child["parent_id"] == parent["id"] and child["color"] is None
    # After an addition the form stays open and empty, ready for the next one.
    expect(page.locator("#category-form-name")).to_have_value("")


def test_renaming_a_category_used_by_a_rule_asks_first(page, server, made):
    target = category(server, made, unique("avec regle"))
    rule = rule_on(server, made, target["id"])
    renamed = unique("renommee")
    open_tab(page, "categories")
    row_of(page, target["id"]).get_by_role("button", name=f"Modifier {target['name']}").click()
    page.fill("#category-form-name", renamed)
    page.click("#category-form button[type=submit]")

    dialog = page.locator("#app-dialog")
    expect(dialog).to_contain_text(rule["pattern"])
    page.click("#app-dialog-cancel")
    assert categories(server)[target["id"]]["name"] == target["name"]
    expect(page.locator("#category-form-name")).to_have_value(renamed)

    page.click("#category-form button[type=submit]")
    page.click("#app-dialog-confirm")
    expect(row_of(page, target["id"])).to_contain_text(renamed)
    assert categories(server)[target["id"]]["name"] == renamed
    expect(page.locator("#category-form-name")).to_be_hidden()


def test_editing_a_category_keeps_the_icon_no_field_shows(page, server, made):
    """An icon comes with a JSON import: the form has no field for it and must not erase it."""
    target = category(server, made, unique("icone"), icon="cart", color="#112233")
    open_tab(page, "categories")
    row_of(page, target["id"]).get_by_role("button", name=f"Modifier {target['name']}").click()
    page.fill("#category-form-report-group", "Courant")
    page.click("#category-form button[type=submit]")

    expect(row_of(page, target["id"])).to_contain_text("Courant")
    held = categories(server)[target["id"]]
    assert (held["icon"], held["color"], held["report_group"]) == ("cart", "#112233", "Courant")


def test_merging_moves_operations_and_rules_to_the_chosen_category(page, server, made):
    source = category(server, made, unique("a fusionner"))
    target = category(server, made, unique("gardee"))
    account, _ = operation(server, made, source["id"])
    rule = rule_on(server, made, source["id"])
    open_tab(page, "categories")
    merge = row_of(page, source["id"]).get_by_role("button", name=f"Fusionner {source['name']} dans")
    dialog = page.locator("#category-merge-dialog")

    merge.click()
    # The operation filed by hand also taught the payee memory.
    expect(dialog).to_contain_text("Utilisée par 1 opération, 1 règle, 1 tiers mémorisé.")
    expect(dialog).to_contain_text(rule["pattern"])
    dialog.get_by_role("button", name="Annuler").click()
    expect(dialog).to_be_hidden()
    assert source["id"] in categories(server)

    merge.click()
    dialog.get_by_role("combobox").click()
    dialog.get_by_role("combobox").fill(target["name"])
    options = page.locator("#combo-popup [role=option]")
    expect(options).to_have_count(1)  # the list is drawn again at each letter: wait for the last time
    options.filter(has_text=target["name"]).click()
    dialog.get_by_role("button", name="Fusionner").click()

    expect(row_of(page, source["id"])).to_have_count(0)
    assert source["id"] not in categories(server)
    assert held_operation(server, account)["category_id"] == target["id"]
    (held,) = [row for row in server["client"].get("/rules").json() if row["id"] == rule["id"]]
    assert held["category_id"] == target["id"]


def test_a_parent_is_not_merged_and_a_category_used_by_a_rule_is_not_deleted(page, server, made):
    parent = category(server, made, unique("parente"))
    child = category(server, made, unique("fille"), parent_id=parent["id"])
    ruled = category(server, made, unique("sous regle"))
    rule_on(server, made, ruled["id"])
    used = category(server, made, unique("utilisee"))
    account, _ = operation(server, made, used["id"])
    open_tab(page, "categories")

    row_of(page, parent["id"]).get_by_role("button", name=f"Fusionner {parent['name']} dans").click()
    expect(page.locator("#app-dialog")).to_contain_text("sous-catégories")
    page.click("#app-dialog-confirm")
    expect(page.locator("#category-merge-dialog")).to_be_hidden()

    row_of(page, ruled["id"]).get_by_role("button", name=f"Supprimer {ruled['name']}").click()
    page.click("#app-dialog-confirm")
    expect(page.locator("#categories-status")).to_contain_text("règle automatique")
    assert {parent["id"], child["id"], ruled["id"]} <= set(categories(server))

    # A category that only files operations is deleted after confirmation: they lose it.
    delete = row_of(page, used["id"]).get_by_role("button", name=f"Supprimer {used['name']}")
    delete.click()
    expect(page.locator("#app-dialog")).to_contain_text("1 opération deviendra sans catégorie")
    page.click("#app-dialog-cancel")
    assert used["id"] in categories(server)
    delete.click()
    page.click("#app-dialog-confirm")
    expect(row_of(page, used["id"])).to_have_count(0)
    expect(page.locator("#categories-status")).to_be_empty()
    assert held_operation(server, account)["category_id"] is None


def test_the_exported_tree_is_imported_back_with_a_replacement_for_the_lost_category(page, server, made, tmp_path):
    lost = category(server, made, unique("perdue"))
    account, _ = operation(server, made, lost["id"])
    added = unique("ajoutee")
    before = {row["id"]: (row["name"], row["parent_id"], row["color"], row["is_archived"])
              for row in categories(server).values()}

    open_tab(page, "categories")
    page.click("#categories-transfer-button")
    page.select_option("#categories-export-format", "json")
    with page.expect_download() as download:
        page.click("#categories-export-button")
    document = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    document["categories"] = [row for row in document["categories"] if row["id"] != lost["id"]]
    document["categories"].append({"name": added, "kind": "depense", "parent_id": None})
    edited = tmp_path / "categories.json"
    edited.write_text(json.dumps(document), encoding="utf-8")

    page.set_input_files("#categories-import-file", str(edited))
    page.click("#categories-analyze-button")
    report = page.locator("#categories-import-report")
    expect(report).to_contain_text("1 nouvelle, 0 modifiée")
    expect(report).to_contain_text("1 perdue.")
    # The bulk choice applies to the ticked lines only.
    report.get_by_label("Remplacement pour les lignes cochées").select_option(label=added)
    report.get_by_role("button", name="Appliquer à la sélection").click()
    replacement = report.get_by_label(f"Remplacer {lost['name']} par")
    expect(replacement).to_have_value("")
    report.get_by_label("Tout cocher").check()
    report.get_by_role("button", name="Appliquer à la sélection").click()
    expect(replacement.locator("option:checked")).to_have_text(added)

    report.get_by_role("button", name="Importer").click()
    page.click("#app-dialog-cancel")
    assert lost["id"] in categories(server)
    report.get_by_role("button", name="Importer").click()
    page.click("#app-dialog-confirm")
    expect(page.locator("#categories-status")).to_contain_text("1 créée(s), 0 modifiée(s), 1 supprimée(s)")

    held = categories(server)
    (new,) = [row for row in held.values() if row["name"] == added]
    made["categories"].append(new["id"])
    assert held_operation(server, account)["category_id"] == new["id"]
    # Every other category came back exactly as it was.
    del before[lost["id"]]
    assert {key: (row["name"], row["parent_id"], row["color"], row["is_archived"])
            for key, row in held.items() if key != new["id"]} == before


def test_an_unreadable_category_file_is_explained_and_changes_nothing(page, server, tmp_path):
    before = categories(server)
    broken = tmp_path / "categories.json"
    broken.write_text("{ ceci n'est pas un fichier", encoding="utf-8")
    open_tab(page, "categories")
    page.click("#categories-transfer-button")
    page.set_input_files("#categories-import-file", str(broken))
    page.click("#categories-analyze-button")

    report = page.locator("#categories-import-report")
    expect(report.locator(".categories-import-error")).not_to_be_empty()
    expect(report.get_by_role("button", name="Importer")).to_have_count(0)
    assert categories(server) == before
