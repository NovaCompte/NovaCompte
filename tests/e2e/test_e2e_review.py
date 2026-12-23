"""The review screens of the Transactions tab in a real browser.

Reconciling a statement, deciding the proposed categories ("À valider"), linking or setting aside
probable transfers, and splitting an operation. Each one changes the figures of the accounts and
the reports, so every test reads the result back from the server, not only from the screen.

The base is shared by the run: each test works on accounts and payees of its own.
"""

import itertools
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, toast
from tests.e2e.test_e2e_transfers import delete_all, show_only

_numbers = itertools.count(1)


def new_account(server, opening_balance: float = 0.0) -> dict:
    """Create an empty current account of its own; return it."""
    response = server["client"].post("/accounts", json={
        "name": f"E2E revue {next(_numbers)}", "type": "courant", "currency": "EUR",
        "opening_balance": opening_balance, "opening_date": "2026-01-01",
    })
    assert response.status_code in (200, 201), response.text
    return response.json()


def new_operation(server, account: dict, amount: float, payee: str, **fields) -> dict:
    """Create an operation; return it."""
    response = server["client"].post("/transactions", json={
        "account_id": account["id"], "date": "2026-11-10", "amount": amount, "payee": payee, **fields,
    })
    assert response.status_code in (200, 201), response.text
    return response.json()


def operations(server, account: dict) -> dict[str, dict]:
    """Operations of an account as the server holds them, by payee."""
    return {row["payee"]: row for row in server["client"].get(f"/accounts/{account['id']}/transactions").json()}


def new_categories(server, count: int) -> list[dict]:
    """Create expense categories of their own, so that each has a unique name in the lists."""
    created = []
    for _ in range(count):
        response = server["client"].post("/categories", json={"name": f"E2E rubrique {next(_numbers)}", "kind": "expense"})
        assert response.status_code in (200, 201), response.text
        created.append(response.json())
    return created


# --- Reconciliation ---


def open_reconciliation(page, account: dict) -> None:
    """Show the account in Transactions and open the reconciliation panel."""
    open_tab(page, "transactions")
    page.select_option("#transactions-account-select", label=account["name"])
    page.click("#reconcile-start")
    expect(page.locator("#reconcile-panel")).to_be_visible()


def test_a_statement_is_reconciled_only_when_the_ticked_operations_match_it(page, server):
    account = new_account(server, opening_balance=100.0)
    new_operation(server, account, -30.10, "E2E pointe un")
    new_operation(server, account, -20.20, "E2E pointe deux")
    new_operation(server, account, -5.55, "E2E pas encore passee")
    open_reconciliation(page, account)
    rows = page.locator("#reconcile-tbody tr")
    expect(rows).to_have_count(3)
    finish = page.locator("#reconcile-finish")

    page.fill("#reconcile-statement-balance", "49,70")
    expect(page.locator("#reconcile-difference")).to_have_text(re.compile(r"50,30"))
    expect(finish).to_be_disabled()
    page.check("#reconcile-check-all")
    expect(page.locator("#reconcile-difference")).to_have_text(re.compile(r"5,55"))
    expect(finish).to_be_disabled()
    rows.filter(has_text="E2E pas encore passee").get_by_role("checkbox").uncheck()
    expect(page.locator("#reconcile-difference")).to_have_text(re.compile(r"^0,00"))
    expect(finish).to_be_enabled()
    finish.click()

    assert "Rapprochement terminé : 2" in toast(page)
    expect(page.locator("#reconcile-panel")).to_be_hidden()
    held = operations(server, account)
    assert held["E2E pointe un"]["cleared_status"] == "reconciled"
    assert held["E2E pointe deux"]["cleared_status"] == "reconciled"
    assert held["E2E pas encore passee"]["cleared_status"] != "reconciled"

    # The next statement starts from this one: only the operation left out is still to tick.
    page.click("#reconcile-start")
    expect(rows).to_have_count(1)
    expect(page.locator("#reconcile-last")).to_have_text(re.compile(r"Dernier rapprochement.*49,70"))


def test_the_reconciliation_follows_the_statement_date_and_the_account(page, server):
    account = new_account(server)
    new_operation(server, account, -10, "E2E avant releve", date="2026-10-05")
    new_operation(server, account, -15, "E2E apres releve", date="2026-11-05")
    open_reconciliation(page, account)
    rows = page.locator("#reconcile-tbody tr")
    expect(rows).to_have_count(2)
    rows.filter(has_text="E2E avant releve").get_by_role("checkbox").check()

    page.fill("#reconcile-statement-date", "2026-10-31")
    page.dispatch_event("#reconcile-statement-date", "change")
    expect(rows).to_have_count(1)
    # The tick made before the date change is kept.
    expect(rows.first.get_by_role("checkbox")).to_be_checked()

    # Another account closes the panel: its ticks belong to the first account only.
    page.select_option("#transactions-account-select", label=new_account_shown(page, server)["name"])
    expect(page.locator("#reconcile-panel")).to_be_hidden()
    assert operations(server, account)["E2E avant releve"]["cleared_status"] != "reconciled"


def new_account_shown(page, server) -> dict:
    """An existing account of the demo base, offered in the account list of the page."""
    offered = page.locator("#transactions-account-select option").all_inner_texts()
    return next(row for row in server["client"].get("/accounts").json()
                if row["name"] in offered and not row["name"].startswith("E2E"))


# --- Probable transfers ---


def probable_pair(server, amount: float) -> tuple[dict, dict, str]:
    """Two operations that look like one transfer, in two new accounts; return the accounts and the payee."""
    source, target = new_account(server), new_account(server)
    payee = f"VIR E2E probable {next(_numbers)}"
    new_operation(server, source, -amount, payee)
    new_operation(server, target, amount, payee)
    return source, target, payee


def open_probable_transfers(page):
    """Show the "Virements probables" view; return its rows."""
    open_tab(page, "transactions")
    page.click("#probable-transfers-btn")
    expect(page.locator("#probable-transfers-view")).to_be_visible()
    return page.locator("#probable-transfers-tbody tr")


def test_a_probable_transfer_is_linked_from_the_list(page, server):
    source, target, payee = probable_pair(server, 812.34)
    row = open_probable_transfers(page).filter(has_text=payee)
    # The money leaves the source: it is shown first whatever the order of creation.
    expect(row.locator("td").nth(1)).to_have_text(source["name"])
    expect(row.locator("td").nth(3)).to_have_text(target["name"])

    row.get_by_role("button", name="Relier").click()

    assert "Virement relié" in toast(page)
    expect(row).to_have_count(0)
    left, right = operations(server, source)[payee], operations(server, target)[payee]
    assert left["is_transfer"] and right["is_transfer"]
    assert left["linked_transaction_id"] == right["id"] and right["linked_transaction_id"] == left["id"]


def test_a_pair_set_aside_is_never_proposed_again(page, server):
    source, _target, payee = probable_pair(server, 823.45)
    row = open_probable_transfers(page).filter(has_text=payee)

    row.get_by_role("button", name="Pas un virement").click()

    assert "Paire écartée" in toast(page)
    expect(row).to_have_count(0)
    page.reload()
    expect(open_probable_transfers(page).filter(has_text=payee)).to_have_count(0)
    assert not operations(server, source)[payee]["is_transfer"]


# --- Proposed categories ---

THRESHOLDS = {
    "proposes": {"classifier_suggest_threshold": "0.05", "classifier_auto_threshold": "0.9999999"},
    "defaults": {"classifier_suggest_threshold": "0.60", "classifier_auto_threshold": "0.95"},
}


@pytest.fixture
def default_thresholds(server):
    """Put the thresholds of the classifier back after the test (the base is shared by the run)."""
    yield
    for key, value in THRESHOLDS["defaults"].items():
        server["client"].put(f"/settings/{key}", json={"value": value})


def proposals(server, count: int) -> tuple[dict, dict, dict, list[str]]:
    """Make the local classifier propose a category for new operations.

    Two words seen only in one category teach the classifier; the thresholds are moved so that it
    proposes instead of deciding. Returns the account, the proposed category, another one, and the payees.
    """
    client = server["client"]
    proposed, other = new_categories(server, 2)
    account = new_account(server)
    word = f"ZORGLUB{'ABCDEFGH'[next(_numbers) % 8]}"
    for number in range(15):
        new_operation(server, account, -10 - number, f"{word} KRAPOTKINE BOUTIQUE {'ABCDEFGHIJKLMNO'[number] * 3}",
                      category_id=proposed["id"])
    payees = [f"{word} KRAPOTKINE NOUVEAU {'XYZW'[number] * 3}" for number in range(count)]
    for number, payee in enumerate(payees):
        new_operation(server, account, -90 - number, payee)
    for key, value in THRESHOLDS["proposes"].items():
        assert client.put(f"/settings/{key}", json={"value": value}).status_code == 200
    assert client.post("/rules/apply").status_code == 200
    waiting = {row["payee"]: row for row in client.get("/suggestions").json()}
    assert all(waiting[payee]["category_id"] == proposed["id"] for payee in payees), waiting
    return account, proposed, other, payees


def test_proposed_categories_are_accepted_changed_or_refused_one_by_one(page, server, default_thresholds):
    account, proposed, other, payees = proposals(server, 3)
    open_tab(page, "transactions")
    page.click("#transactions-pending-btn")
    rows = page.locator("#suggestions-tbody tr")
    kept, changed, refused = (rows.filter(has_text=payee) for payee in payees)
    combo = changed.get_by_role("combobox", name="Catégorie proposée")
    combo.click()
    combo.fill(other["name"])
    page.locator("#combo-popup [role=option]", has_text=other["name"]).first.click()

    kept.get_by_role("button", name="Accepter").click()
    expect(kept).to_have_count(0)
    # Accepting a line redraws the others: the category picked on this one is still there.
    changed.get_by_role("button", name="Accepter").click()
    expect(changed).to_have_count(0)
    refused.get_by_role("button", name="Refuser").click()
    expect(refused).to_have_count(0)

    held = operations(server, account)
    assert held[payees[0]]["category_id"] == proposed["id"]
    assert held[payees[1]]["category_id"] == other["id"]
    assert held[payees[2]]["category_id"] is None


def test_every_proposal_is_accepted_at_once_after_a_confirmation(page, server, default_thresholds):
    account, proposed, _other, payees = proposals(server, 2)
    open_tab(page, "transactions")
    page.click("#transactions-pending-btn")
    expect(page.locator("#suggestions-tbody tr").filter(has_text=payees[0])).to_have_count(1)

    page.click("#suggestions-accept-all")
    page.click("#app-dialog-cancel")
    assert operations(server, account)[payees[0]]["category_id"] is None
    page.click("#suggestions-accept-all")
    page.click("#app-dialog-confirm")

    expect(page.locator("#suggestions-tbody tr")).to_have_count(0)
    expect(page.locator("#suggestions-empty")).to_be_visible()
    held = operations(server, account)
    assert [held[payee]["category_id"] for payee in payees] == [proposed["id"]] * 2


# --- Splits ---


def fill_part(page, position: int, category: dict, amount: str) -> None:
    """Fill one line of the open split editor."""
    line = page.locator(".split-editor .split-row").nth(position)
    combo = line.get_by_role("combobox", name="Catégorie")
    combo.click()
    combo.fill(category["name"])
    page.locator("#combo-popup [role=option]", has_text=category["name"]).first.click()
    line.get_by_role("spinbutton", name="Montant").fill(amount)


def test_a_split_must_add_up_then_can_be_removed_to_change_the_amount(page, server):
    account = new_account(server)
    payee = f"E2E ventilation {next(_numbers)}"
    operation = new_operation(server, account, -50, payee)
    first, second = new_categories(server, 2)
    splits = f"/transactions/{operation['id']}/splits"
    try:
        row = show_only(page, account["name"], payee)
        row.locator("[data-ventiler-transaction]").click()
        page.click("[data-add-split]")
        fill_part(page, 0, first, "-20")
        fill_part(page, 1, second, "-25")
        page.click("[data-save-splits]")
        expect(page.locator(".split-total")).to_contain_text("doit égaler")
        assert server["client"].get(splits).json() == []

        fill_part(page, 1, second, "-30")
        page.click("[data-save-splits]")
        assert "Ventilation enregistrée" in toast(page)
        saved = server["client"].get(splits).json()
        assert sorted((part["category_id"], part["amount"]) for part in saved) == sorted(
            [(first["id"], -20), (second["id"], -30)])

        # The amount cannot change under its parts: refused, and the screen shows the real one.
        row = show_only(page, account["name"], payee)
        amount = row.locator(".debit-cell input")
        amount.dblclick()  # read-only until then
        amount.fill("80")
        amount.press("Tab")
        page.wait_for_function("() => document.querySelector('#app-toast').innerText.includes('ventilée')")
        assert operations(server, account)[payee]["amount"] == -50
        expect(page.locator("#transactions-tbody tr").first.locator(".debit-cell input")).to_have_value(re.compile("^50,00"))

        # Every line removed: the operation is an ordinary one again.
        row = show_only(page, account["name"], payee)
        row.locator("[data-ventiler-transaction]").click()
        expect(page.locator(".split-editor .split-row")).to_have_count(2)
        page.locator("[data-remove-split]").first.click()
        page.locator("[data-remove-split]").first.click()
        page.click("[data-save-splits]")
        expect(page.locator(".split-editor")).to_have_count(0)
        assert server["client"].get(splits).json() == []
        assert not operations(server, account)[payee]["is_split"]
    finally:
        delete_all(server, payee)
