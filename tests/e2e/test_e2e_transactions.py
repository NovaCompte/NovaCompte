"""The Transactions list in a real browser: amount edits, filters, sorting, paging, arrivals.

Splits, reconciliation, proposals and probable transfers are in test_e2e_review.py. The base is
shared by the run: each test works on accounts and payees of its own.
"""

import itertools
import re

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, toast
from tests.e2e.test_e2e_review import new_account, new_categories, new_operation, operations

_numbers = itertools.count(1)


def show_account(page, account: dict):
    """Open Transactions on an account; return the rows of the list."""
    open_tab(page, "transactions")
    page.select_option("#transactions-account-select", label=account["name"])
    return page.locator("#transactions-tbody tr")


def row_of(page, payee: str):
    """The line showing this payee (it is held in a text field)."""
    return page.locator(f'#transactions-tbody tr:has(input[data-field="payee"][data-saved="{payee}"])')


def type_amount(row, side: str, value: str) -> None:
    """Unlock the Depense ("debit") or Revenu ("credit") field of a line, type, and leave it."""
    field = row.locator(f".{side}-cell input")
    field.dblclick()
    field.fill(value)
    field.press("Tab")


def payees(page) -> list[str]:
    """Payees of the lines shown, in order."""
    return page.locator('#transactions-tbody input[data-field="payee"]').evaluate_all(
        "inputs => inputs.map((input) => input.value)")


def test_an_amount_change_can_be_undone_and_a_change_of_direction_is_confirmed(page, server):
    account = new_account(server)
    payee = f"E2E montant {next(_numbers)}"
    new_operation(server, account, -50, payee)
    show_account(page, account)
    line = row_of(page, payee)

    type_amount(line, "debit", "60,50")
    expect(page.locator("#app-toast")).to_contain_text("Transaction mise à jour")
    assert operations(server, account)[payee]["amount"] == -60.5
    page.locator("#app-toast button", has_text="Annuler").click()
    expect(page.locator("#app-toast")).to_contain_text("Montant rétabli")
    assert operations(server, account)[payee]["amount"] == -50
    expect(line.locator(".debit-cell input")).to_have_value("50,00")

    # Typed in the income column: asked first, and refused leaves everything as it was.
    type_amount(line, "credit", "50")
    expect(page.locator("#app-dialog-title")).to_contain_text("Changer le sens")
    page.click("#app-dialog-cancel")
    expect(line.locator(".credit-cell input")).to_have_value("")
    assert operations(server, account)[payee]["amount"] == -50
    type_amount(line, "credit", "50")
    page.click("#app-dialog-confirm")
    expect(line.locator(".debit-cell input")).to_have_value("")
    assert operations(server, account)[payee]["amount"] == 50

    # Emptying the only filled column would mean zero: asked too.
    type_amount(line, "credit", "")
    expect(page.locator("#app-dialog")).to_be_visible()
    page.click("#app-dialog-cancel")
    expect(line.locator(".credit-cell input")).to_have_value("50,00")
    type_amount(line, "credit", "abc")
    expect(page.locator("#app-toast")).to_contain_text("Montant invalide")
    assert operations(server, account)[payee]["amount"] == 50


def test_the_amount_of_a_linked_transfer_changes_on_both_sides_after_a_confirmation(page, server):
    source, target = new_account(server), new_account(server)
    payee = f"E2E virement montant {next(_numbers)}"
    operation = new_operation(server, source, -200, payee)
    linked = server["client"].post("/transfers/assign", json={
        "transaction_id": operation["id"], "target_account_id": target["id"], "create_mirror": True})
    assert linked.status_code == 200, linked.text
    show_account(page, source)
    line = row_of(page, payee)

    type_amount(line, "debit", "250")
    expect(page.locator("#app-dialog-message")).to_contain_text(f"({target['name']}) passera à 250,00")
    page.click("#app-dialog-cancel")
    assert operations(server, source)[payee]["amount"] == -200
    type_amount(line, "debit", "250")
    page.click("#app-dialog-confirm")
    expect(page.locator("#app-toast")).to_contain_text("Transaction mise à jour")

    [other] = server["client"].get(f"/accounts/{target['id']}/transactions").json()
    assert (operations(server, source)[payee]["amount"], other["amount"]) == (-250, 250)


def test_category_period_search_and_amount_filters_narrow_the_list(page, server):
    account = new_account(server)
    [category] = new_categories(server, 1)
    word = f"E2Efiltre{next(_numbers)}"
    new_operation(server, account, -31.11, f"{word} avec", category_id=category["id"], date="2025-03-10")
    new_operation(server, account, -42.22, f"{word} sans", date="2026-11-10")
    new_operation(server, account, 42.22, f"{word} retour", date="2026-11-11")
    rows = show_account(page, account)
    expect(rows).to_have_count(3)
    reset = page.locator("#transactions-reset-filters")
    expect(reset).to_be_hidden()

    combo = page.locator(".toolbar").get_by_role("combobox", name="Catégorie").first
    combo.click()
    combo.fill(category["name"])
    page.locator("#combo-popup [role=option]", has_text=category["name"]).first.click()
    expect(rows).to_have_count(1)
    reset.click()
    expect(rows).to_have_count(3)

    page.select_option("#transactions-period", "custom")
    page.fill("#transactions-date-from", "2025-03-01")
    page.fill("#transactions-date-to", "2025-03-31")
    page.locator("#transactions-date-to").dispatch_event("change")
    expect(rows).to_have_count(1)
    expect(row_of(page, f"{word} avec")).to_have_count(1)
    reset.click()
    expect(page.locator("#transactions-date-from")).to_be_hidden()

    # Across accounts: the exact amount, its sign giving the side.
    page.select_option("#transactions-account-select", "all")
    page.fill("#transactions-search", word)
    page.press("#transactions-search", "Enter")
    expect(rows).to_have_count(3)
    amount = page.locator("#transactions-amount")
    amount.fill("42,22")
    amount.press("Enter")
    expect(rows).to_have_count(2)
    amount.fill("-42,22")
    amount.press("Enter")
    expect(rows).to_have_count(1)
    expect(row_of(page, f"{word} sans")).to_have_count(1)
    amount.fill("abc")
    amount.press("Enter")
    assert "Montant invalide" in toast(page)
    expect(amount).to_have_attribute("aria-invalid", "true")
    reset.click()
    expect(amount).to_have_value("")
    expect(page.locator("#transactions-search")).to_have_value("")


def test_the_list_is_sorted_and_paged_by_the_server(page, server):
    account = new_account(server)
    number = next(_numbers)
    for position in range(104):
        new_operation(server, account, -(1 + (position * 37) % 104), f"E2E page {number}-{position:03d}",
                      date=f"2026-{1 + position // 28:02d}-{1 + position % 28:02d}")
    rows = show_account(page, account)
    pager = page.locator("#transactions-pager")
    expect(rows).to_have_count(100)
    expect(pager).to_contain_text("1-100 sur 104")
    expect(page.locator("#transactions-page-prev")).to_be_disabled()
    page.click("#transactions-page-next")
    expect(rows).to_have_count(4)
    expect(pager).to_contain_text("101-104 sur 104")
    expect(page.locator("#transactions-page-next")).to_be_disabled()

    # A new sort starts again on the first page: largest expense first, then the reverse.
    page.click('#transactions-table [data-sort="amount"]')
    expect(pager).to_contain_text("1-100 sur 104")
    expect(rows.first.locator(".debit-cell input")).to_have_value("104,00")
    expect(page.locator("#transactions-balance-col")).to_be_hidden()
    page.click('#transactions-table [data-sort="amount"]')
    expect(rows.first.locator(".debit-cell input")).to_have_value("1,00")

    # The last line of the last page is deleted: the list falls back to the page that exists.
    page.click('#transactions-table [data-sort="date"]')
    page.click("#transactions-page-last")
    expect(rows).to_have_count(4)
    for line in server["client"].get(f"/accounts/{account['id']}/transactions").json():
        if line["payee"] in payees(page)[1:]:
            assert server["client"].delete(f"/transactions/{line['id']}").status_code == 204
    rows.first.get_by_role("button", name="Supprimer cette opération").click()
    page.click("#app-dialog-confirm")
    expect(pager).to_contain_text("1-100 sur 100")
    expect(rows).to_have_count(100)


def test_the_comptes_and_categories_pages_open_the_matching_list(page, server):
    account, elsewhere = new_account(server), new_account(server)
    [category] = new_categories(server, 1)
    number = next(_numbers)
    new_operation(server, account, -10, f"E2E classee {number}", category_id=category["id"])
    new_operation(server, account, -11, f"E2E a classer {number}")
    new_operation(server, elsewhere, -12, f"E2E ailleurs {number}", category_id=category["id"])
    # A search left over from earlier must not hide what the counter counted.
    open_tab(page, "transactions")
    page.fill("#transactions-search", "introuvable")
    page.press("#transactions-search", "Enter")

    open_tab(page, "comptes")
    line = page.locator("#comptes-list li.account-row",
                        has=page.get_by_role("button", name=account["name"], exact=True))
    line.get_by_role("button", name="1 à classer").click()

    page.wait_for_selector("#tab-transactions.active")
    expect(page.locator("#transactions-account-select")).to_have_value(str(account["id"]))
    expect(page.locator("#transactions-category-filter")).to_have_value("uncategorized")
    expect(page.locator("#transactions-tbody tr")).to_have_count(1)
    expect(row_of(page, f"E2E a classer {number}")).to_have_count(1)

    page.select_option("#transactions-account-select", "all")
    page.fill("#transactions-search", "introuvable")
    page.press("#transactions-search", "Enter")
    open_tab(page, "categories")
    page.fill("#categories-filter", category["name"])
    page.get_by_role("button", name=f"Voir les transactions de {category['name']}", exact=True).click()

    page.wait_for_selector("#tab-transactions.active")
    expect(page.locator("#transactions-category-filter")).to_have_value(str(category["id"]))
    expect(page.locator("#transactions-tbody tr")).to_have_count(2)
    expect(page.locator("#transactions-tbody")).to_contain_text(re.compile(account["name"]))
    page.click("#transactions-reset-filters")
