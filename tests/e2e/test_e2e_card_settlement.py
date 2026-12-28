"""Deferred debit card in a real browser, following the user guide: the rule is typed in Règles,
then the statement of the card and the one of the current account are imported. The card must be
settled without any other click, for two months, one with the settlement in the card statement.
"""

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, settled

CURRENT = "E2E courant de la carte"
CARD = "E2E carte du mois"


def _qif(*records: tuple[str, str, str]) -> str:
    """A bank QIF made of (dd/mm/yy, amount, payee) records."""
    return "!Type:Bank\r\n" + "".join(f"D{day}\r\nT{amount}\r\nP{payee}\r\n^\r\n" for day, amount, payee in records)


def _import(page, tmp_path, account: int, *records: tuple[str, str, str]) -> None:
    """Import a statement from the Import tab, every line left as the preview shows it."""
    statement = tmp_path / "releve.qif"
    statement.write_text(_qif(*records), encoding="utf-8", newline="")
    open_tab(page, "import")
    page.select_option("#import-account-select", str(account))
    page.set_input_files("#import-file-input", str(statement))
    page.click("#import-analyze-button")
    page.locator("#import-preview-tbody tr", has_text=records[-1][2]).first.wait_for()
    page.click("#import-commit-button")
    page.wait_for_selector("#import-show-imported")
    expect(page.locator("#app-dialog")).to_be_hidden()


def _shown_balance(page, name: str):
    """Locator of the balance the Comptes tab shows for an account."""
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "comptes")
    settled(page)
    return page.locator("#tab-comptes .account-row", has_text=name).locator(".account-balance")


def test_a_rule_typed_once_settles_the_card_at_each_import(page, server, tmp_path):
    client = server["client"]
    ids = {
        name: client.post("/accounts", json={
            "name": name, "type": kind, "currency": "EUR", "opening_balance": 0.0, "opening_date": "2026-01-01",
        }).json()["id"]
        for name, kind in ((CURRENT, "courant"), (CARD, "carte"))
    }
    rule_id = None
    try:
        page.reload()  # the lists were filled before the accounts existed
        page.wait_for_selector("#app-main")
        open_tab(page, "regles")
        page.click("#rule-new")
        page.locator(".rule-condition-row input").first.fill("E2E CARTE DIFFEREE")
        combo = page.locator("#rule-editor").get_by_role("combobox", name="Catégorie ou virement")
        combo.click()
        combo.fill(CARD)
        page.locator("#combo-popup [role=option]", has_text=f"Virement : {CARD}").first.click()
        page.select_option("#rule-account", str(ids[CURRENT]))
        with page.expect_response(lambda r: r.url.endswith("/rules") and r.request.method == "POST") as saved:
            page.click("#rule-save")
        rule_id = saved.value.json()["id"]

        # First month: the statement of the card holds the purchases only.
        _import(page, tmp_path, ids[CARD], ("12/05/26", "-42.50", "E2E RESTO"), ("18/05/26", "-60.00", "E2E STATION"))
        expect(_shown_balance(page, CARD)).to_contain_text("102,50")
        _import(page, tmp_path, ids[CURRENT], ("04/06/26", "-102.50", "PRLV E2E CARTE DIFFEREE MAI"))
        expect(_shown_balance(page, CARD)).to_have_text("0,00 €")

        # Second month: the debit comes first, then a statement that shows the settlement.
        _import(page, tmp_path, ids[CURRENT], ("03/07/26", "-20.00", "PRLV E2E CARTE DIFFEREE JUIN"))
        _import(page, tmp_path, ids[CARD], ("10/06/26", "-20.00", "E2E CINEMA"), ("30/06/26", "20.00", "E2E REGLEMENT"))
        expect(_shown_balance(page, CARD)).to_have_text("0,00 €")

        operations = client.get(f"/accounts/{ids[CARD]}/transactions").json()
        assert len(operations) == 5
        assert all(item["transfer_state"] == "linked" for item in operations if item["amount"] > 0)
    finally:
        if rule_id is not None:
            client.delete(f"/rules/{rule_id}")
        for account in ids.values():
            for item in client.get(f"/accounts/{account}/transactions").json():
                client.delete(f"/transactions/{item['id']}")
