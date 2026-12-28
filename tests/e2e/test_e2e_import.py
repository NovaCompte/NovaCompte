"""Import tab in a real browser: the category, transfer and comment of a line are corrected in the preview."""

from tests.e2e.conftest import open_tab

BANK_QIF = (
    "!Type:Bank\r\n"
    "D03/06/26\r\n"
    "T-12.34\r\n"
    "PE2E BOULANGERIE DU COIN\r\n"
    "^\r\n"
    "D02/06/26\r\n"
    "T-56.78\r\n"
    "PE2E LIBRAIRIE CENTRALE\r\n"
    "^\r\n"
)


def test_category_and_comment_typed_in_the_preview_are_imported(page, server, tmp_path):
    client = server["client"]
    account = client.post("/accounts", json={
        "name": "E2E import edition", "type": "courant", "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()
    category = client.post("/categories", json={"name": "E2E Boulangerie", "kind": "depense"}).json()
    qif = tmp_path / "releve.qif"
    qif.write_text(BANK_QIF, encoding="utf-8")
    # The account list of the tab was filled when the page loaded, before the account existed.
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "import")
    page.select_option("#import-account-select", str(account["id"]))
    page.set_input_files("#import-file-input", str(qif))
    page.click("#import-analyze-button")
    row = page.locator("#import-preview-tbody tr", has_text="BOULANGERIE DU COIN")
    row.wait_for()

    combo = row.get_by_role("combobox", name="Catégorie")
    combo.click()
    combo.fill("E2E Boul")
    page.locator("#combo-popup [role=option]", has_text="E2E Boulangerie").first.click()
    assert row.locator(".pill").inner_text() == "Nouvelle"
    row.get_by_role("textbox", name="Commentaire").fill("pain du dimanche")
    page.click("#import-commit-button")
    page.wait_for_selector("#import-show-imported")

    by_payee = {t["payee"]: t for t in client.get(f"/accounts/{account['id']}/transactions").json()}
    bakery = by_payee["E2E BOULANGERIE DU COIN"]
    assert bakery["category_id"] == category["id"]
    assert bakery["category_source"] == "manual"
    assert bakery["memo"] == "pain du dimanche"
    assert by_payee["E2E LIBRAIRIE CENTRALE"]["memo"] is None


def test_transfer_chosen_in_the_preview_is_imported_as_a_transfer(page, server, tmp_path):
    """C-206: the preview offers "Virement : <compte>" like the Operations tab."""
    client = server["client"]
    account = client.post("/accounts", json={
        "name": "E2E import virement", "type": "courant", "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()
    target = client.post("/accounts", json={
        "name": "E2E cible virement", "type": "courant", "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()
    qif = tmp_path / "releve.qif"
    qif.write_text(BANK_QIF, encoding="utf-8")
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "import")
    page.select_option("#import-account-select", str(account["id"]))
    page.set_input_files("#import-file-input", str(qif))
    page.click("#import-analyze-button")
    row = page.locator("#import-preview-tbody tr", has_text="LIBRAIRIE CENTRALE")
    row.wait_for()

    combo = row.get_by_role("combobox", name="Catégorie")
    combo.click()
    combo.fill("Virement : E2E")
    options = page.locator("#combo-popup [role=option]")
    # The imported account is never its own transfer target.
    assert options.filter(has_text="Virement : E2E import virement").count() == 0
    options.filter(has_text="Virement : E2E cible virement").first.click()
    assert row.locator(".pill").inner_text() == "Transfert"
    page.click("#import-commit-button")
    page.wait_for_selector("#import-show-imported")

    by_payee = {t["payee"]: t for t in client.get(f"/accounts/{account['id']}/transactions").json()}
    bookshop = by_payee["E2E LIBRAIRIE CENTRALE"]
    assert bookshop["is_transfer"] is True
    assert bookshop["transfer_state"] == "pending"
    assert bookshop["transfer_account_id"] == target["id"]
    assert by_payee["E2E BOULANGERIE DU COIN"]["is_transfer"] is False


CSV_CARD = (
    "Date achat;Reference;Enseigne;Montant\r\n"
    "14/06/2026;0001;E2E CAFE DES ARTS;3,00\r\n"
    "15/06/2026;0002;E2E LIBRAIRIE;41,50\r\n"
)


def test_csv_with_corrected_columns_is_imported(page, server, tmp_path):
    """A card statement writes its purchases without a sign: the user opens the card and reverses them."""
    client = server["client"]
    account = client.post("/accounts", json={
        "name": "E2E import csv", "type": "courant", "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()
    statement = tmp_path / "carte.csv"
    statement.write_text(CSV_CARD, encoding="cp1252", newline="")
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "import")
    page.select_option("#import-account-select", str(account["id"]))
    page.set_input_files("#import-file-input", str(statement))
    page.click("#import-analyze-button")
    row = page.locator("#import-preview-tbody tr", has_text="E2E LIBRAIRIE")
    row.wait_for()
    assert "41,50" in row.inner_text()

    if not page.evaluate("document.getElementById('csv-card').open"):
        page.click("#csv-card > summary")
    assert page.locator("#csv-debit-field").is_hidden()
    page.check("#csv-invert")
    page.click("#csv-reread")
    page.locator("#import-preview-tbody tr .negative, #import-preview-tbody tr td.negative").first.wait_for()
    page.click("#import-commit-button")
    page.wait_for_selector("#import-show-imported")
    assert page.locator("#csv-card").is_hidden()

    amounts = {t["payee"]: t["amount"] for t in client.get(f"/accounts/{account['id']}/transactions").json()}
    assert amounts == {"E2E CAFE DES ARTS": -3.0, "E2E LIBRAIRIE": -41.5}
