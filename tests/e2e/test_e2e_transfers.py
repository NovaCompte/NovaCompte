"""Transactions tab in a real browser: choosing "Virement : <compte>" offers to create the other side.

When the target account holds no opposite operation, a dialog offers to create it at once. The
dialog follows the target account: "Creer" is the default for an account that never received a
bank statement, "Laisser en attente" for one that did (the operation would come twice with the
next statement). The full Money rebuild (format MNY) is not a bank statement.
"""

import itertools

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, settled, toast
from tests.e2e.seed import PEA
from tests.e2e.test_e2e_tabs import LIVRET

_numbers = itertools.count(1)

BANK_QIF = (
    "!Type:Bank\r\n"
    "D03/06/26\r\n"
    "T-12.34\r\n"
    "PE2E RELEVE BANCAIRE\r\n"
    "^\r\n"
)


def account_id(server, name: str) -> int:
    """Id of an account of the base, by name."""
    return next(a["id"] for a in server["client"].get("/accounts").json() if a["name"] == name)


def make_operation(server, account: str) -> dict:
    """Create an ordinary operation with a payee and an amount of its own; return it."""
    number = next(_numbers)
    response = server["client"].post("/transactions", json={
        "account_id": account_id(server, account), "date": "2026-11-10",
        "amount": -(700 + number + number / 100), "payee": f"E2E contrepartie {number}",
    })
    assert response.status_code in (200, 201), response.text
    return response.json()


def make_statement_account(server) -> str:
    """Create an account that received a bank statement (one QIF import); return its name."""
    client = server["client"]
    name = f"E2E avec releve {next(_numbers)}"
    account = client.post("/accounts", json={
        "name": name, "type": "courant", "currency": "EUR", "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()
    analyzed = client.post("/imports/analyze", data={"account_id": str(account["id"])},
                           files={"file": ("releve.qif", BANK_QIF.encode("utf-8"), "application/octet-stream")})
    assert analyzed.status_code == 200, analyzed.text
    committed = client.post("/imports/commit", json={"token": analyzed.json()["token"]})
    assert committed.status_code == 200, committed.text
    return name


def found(server, text: str) -> list[dict]:
    """Operations whose text matches, over every account."""
    return server["client"].get("/transactions/search", params={"text": text}).json()["items"]


def delete_all(server, *texts: str) -> None:
    """Delete the operations matching any of the texts (cleanup: the base is shared by the run)."""
    for text in texts:
        for item in found(server, text):
            server["client"].delete(f"/transactions/{item['id']}")


def show_only(page, account: str, payee: str):
    """Open Transactions on the account, keep the operation with this payee; return its row."""
    open_tab(page, "transactions")
    page.select_option("#transactions-account-select", label=account)
    page.fill("#transactions-search", payee)
    page.press("#transactions-search", "Enter")
    settled(page)
    rows = page.locator("#transactions-tbody tr")
    expect(rows).to_have_count(1)
    expect(rows.first.get_by_role("textbox", name="Libellé")).to_have_value(payee)
    return rows.first


def choose_transfer(page, row, target: str) -> None:
    """Pick "Virement : <target>" in the category list of a row."""
    combo = row.get_by_role("combobox", name="Catégorie")
    combo.click()
    combo.fill(target)
    page.locator("#combo-popup [role=option]", has_text=f"Virement : {target}").first.click()


def test_choosing_a_transfer_offers_to_create_the_other_side(page, server):
    operation = make_operation(server, LIVRET)
    mirror_payee = f"Virement : {LIVRET}"
    try:
        choose_transfer(page, show_only(page, LIVRET, operation["payee"]), PEA)

        dialog = page.locator("#app-dialog")
        expect(dialog).to_be_visible()
        expect(dialog.locator("#app-dialog-title")).to_have_text("Créer l'opération en face ?")
        expect(dialog.locator("#app-dialog-message")).to_contain_text(PEA)
        expect(dialog.locator("#app-dialog-cancel")).to_have_text("Laisser en attente")
        # The target never received a statement: creating is the default answer.
        expect(dialog.locator("#app-dialog-confirm")).to_have_text("Créer")
        expect(dialog.locator("#app-dialog-confirm")).to_be_focused()
        dialog.locator("#app-dialog-confirm").click()

        assert "Opération en face créée" in toast(page)
        source = found(server, operation["payee"])[0]
        assert source["transfer_state"] == "linked"
        assert source["transfer_account_id"] == account_id(server, PEA)
        mirrors = [item for item in found(server, mirror_payee) if item["amount"] == -operation["amount"]]
        assert len(mirrors) == 1
        assert mirrors[0]["account_id"] == account_id(server, PEA)
    finally:
        delete_all(server, operation["payee"])
        for item in found(server, mirror_payee):
            if item["amount"] == -operation["amount"]:
                server["client"].delete(f"/transactions/{item['id']}")


def test_declining_the_offer_leaves_the_transfer_pending(page, server):
    operation = make_operation(server, LIVRET)
    try:
        choose_transfer(page, show_only(page, LIVRET, operation["payee"]), PEA)
        page.locator("#app-dialog #app-dialog-cancel").click()

        assert "Virement en attente" in toast(page)
        source = found(server, operation["payee"])[0]
        assert source["transfer_state"] == "pending"
        assert source["transfer_account_id"] == account_id(server, PEA)
        assert not [item for item in found(server, f"Virement : {LIVRET}") if item["amount"] == -operation["amount"]]
    finally:
        delete_all(server, operation["payee"])


def test_offer_warns_and_defaults_to_waiting_when_the_target_receives_statements(page, server):
    target = make_statement_account(server)
    operation = make_operation(server, LIVRET)
    try:
        choose_transfer(page, show_only(page, LIVRET, operation["payee"]), target)

        dialog = page.locator("#app-dialog")
        expect(dialog).to_be_visible()
        expect(dialog.locator("#app-dialog-message")).to_contain_text("releve")
        expect(dialog.locator("#app-dialog-message")).to_contain_text("prendra sa place")
        expect(dialog.locator("#app-dialog-confirm")).to_have_text("Créer quand même")
        # Enter must not create a probable duplicate: the default answer is to wait.
        expect(dialog.locator("#app-dialog-cancel")).to_be_focused()
        page.keyboard.press("Enter")

        assert "Virement en attente" in toast(page)
        assert found(server, operation["payee"])[0]["transfer_state"] == "pending"
        assert not [item for item in found(server, f"Virement : {LIVRET}") if item["amount"] == -operation["amount"]]
    finally:
        delete_all(server, operation["payee"])


def test_money_rebuild_does_not_count_as_a_statement(page, server):
    """A base rebuilt from Money has one MNY import per account: they are history, not statements."""
    operation = make_operation(server, LIVRET)
    try:
        row = show_only(page, LIVRET, operation["payee"])
        # No MNY import can be made on a base that already holds accounts: the answer is replaced.
        page.evaluate("() => { window.api.listImports = async () => [{ id: 1, format: 'MNY' }]; }")
        choose_transfer(page, row, PEA)

        dialog = page.locator("#app-dialog")
        expect(dialog.locator("#app-dialog-confirm")).to_have_text("Créer")
        expect(dialog.locator("#app-dialog-confirm")).to_be_focused()
        dialog.locator("#app-dialog-cancel").click()
    finally:
        delete_all(server, operation["payee"])


def test_unknown_import_history_defaults_to_waiting(page, server):
    """When the imports of the target cannot be read, the careful dialog is shown."""
    operation = make_operation(server, LIVRET)
    try:
        row = show_only(page, LIVRET, operation["payee"])
        page.evaluate("() => { window.api.listImports = async () => { throw new Error('indisponible'); }; }")
        choose_transfer(page, row, PEA)

        dialog = page.locator("#app-dialog")
        expect(dialog.locator("#app-dialog-confirm")).to_have_text("Créer quand même")
        expect(dialog.locator("#app-dialog-cancel")).to_be_focused()
        dialog.locator("#app-dialog-cancel").click()
    finally:
        delete_all(server, operation["payee"])


def test_arrows_button_of_a_pending_transfer_shows_the_same_offer(page, server):
    target = make_statement_account(server)
    operation = make_operation(server, LIVRET)
    assigned = server["client"].post("/transfers/assign", json={
        "transaction_id": operation["id"], "target_account_id": account_id(server, target),
    })
    assert assigned.json()["state"] == "pending"
    mirror_payee = f"Virement : {LIVRET}"
    try:
        row = show_only(page, LIVRET, operation["payee"])
        row.locator(".create-mirror-btn").click()

        dialog = page.locator("#app-dialog")
        expect(dialog.locator("#app-dialog-message")).to_contain_text("prendra sa place")
        expect(dialog.locator("#app-dialog-cancel")).to_be_focused()
        dialog.locator("#app-dialog-confirm").click()

        assert "Opération en face créée" in toast(page)
        assert found(server, operation["payee"])[0]["transfer_state"] == "linked"
    finally:
        delete_all(server, operation["payee"])
        for item in found(server, mirror_payee):
            if item["amount"] == -operation["amount"]:
                server["client"].delete(f"/transactions/{item['id']}")


def test_a_debit_to_a_card_is_settled_without_a_dialog(page, server):
    """The monthly debit of a deferred debit card: its settlement is created at once."""
    client = server["client"]
    name = f"E2E carte différée {next(_numbers)}"
    card = client.post("/accounts", json={
        "name": name, "type": "carte", "currency": "EUR", "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()
    operation = make_operation(server, LIVRET)
    try:
        page.reload()  # the account list was filled before the card existed
        page.wait_for_selector("#app-main")
        choose_transfer(page, show_only(page, LIVRET, operation["payee"]), name)

        assert "Opération en face créée" in toast(page)
        expect(page.locator("#app-dialog")).to_be_hidden()
        settlements = client.get(f"/accounts/{card['id']}/transactions").json()
        assert [item["amount"] for item in settlements] == [-operation["amount"]]
        assert found(server, operation["payee"])[0]["transfer_state"] == "linked"
    finally:
        delete_all(server, operation["payee"])
        for item in client.get(f"/accounts/{card['id']}/transactions").json():
            client.delete(f"/transactions/{item['id']}")
        client.delete(f"/accounts/{card['id']}")
