"""Import tab in a real browser: forcing a probable duplicate, then undoing an import.

Undoing deletes operations, so both journeys read the account back from the server. Each test
imports into an account of its own.
"""

import itertools

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab

_numbers = itertools.count(1)


def new_account(server) -> dict:
    response = server["client"].post("/accounts", json={
        "name": f"E2E annulation {next(_numbers)}", "type": "courant", "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2026-01-01"})
    assert response.status_code == 201, response.text
    return response.json()


def operations(server, account: dict) -> list[dict]:
    return server["client"].get(f"/accounts/{account['id']}/transactions").json()


def analyze(page, account: dict, path) -> None:
    """Choose the account and the file in the Import tab, then show the preview."""
    # The account list of the tab is filled when the page loads: reload after creating the account.
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "import")
    page.select_option("#import-account-select", str(account["id"]))
    page.set_input_files("#import-file-input", str(path))
    page.click("#import-analyze-button")
    page.locator("#import-preview-tbody tr").first.wait_for()


def qif(tmp_path, *lines: tuple[str, str, str]):
    """Write a QIF bank file of (date dd/mm/yy, amount, payee) lines."""
    path = tmp_path / "releve.qif"
    records = "".join(f"D{day}\r\nT{amount}\r\nP{payee}\r\n^\r\n" for day, amount, payee in lines)
    path.write_text("!Type:Bank\r\n" + records, encoding="utf-8")
    return path


def test_a_probable_duplicate_is_left_out_unless_it_is_ticked(page, server, tmp_path):
    account = new_account(server)
    held = server["client"].post("/transactions", json={
        "account_id": account["id"], "date": "2026-06-02", "amount": -45.6, "payee": "E2E STATION DU PORT"})
    assert held.status_code in (200, 201), held.text
    analyze(page, account, qif(tmp_path, ("04/06/26", "-45.60", "E2E STATION DU PORT CARTE"),
                               ("05/06/26", "-8.00", "E2E KIOSQUE")))
    row = page.locator("#import-preview-tbody tr", has_text="STATION DU PORT")
    button = page.locator("#import-commit-button")
    expect(page.locator("#import-probable-notice")).to_contain_text("1 ligne ressemble")
    expect(row).to_contain_text("Déjà présent : 02/06/2026")
    expect(button).to_have_text("Importer (1)")

    row.get_by_label("Importer quand même").check()
    expect(button).to_have_text("Importer (2)")
    row.get_by_label("Importer quand même").uncheck()
    expect(button).to_have_text("Importer (1)")
    row.get_by_label("Importer quand même").check()
    button.click()
    page.wait_for_selector("#import-show-imported")

    assert sorted(item["amount"] for item in operations(server, account)) == [-45.6, -45.6, -8.0]


def test_an_import_is_undone_from_the_history_after_a_confirmation(page, server, tmp_path):
    account = new_account(server)
    kept = server["client"].post("/transactions", json={
        "account_id": account["id"], "date": "2026-03-01", "amount": -1.0, "payee": "E2E saisie a la main"})
    assert kept.status_code in (200, 201), kept.text
    analyze(page, account, qif(tmp_path, ("02/06/26", "-12.00", "E2E FLEURISTE"), ("03/06/26", "-13.00", "E2E TABAC")))
    page.click("#import-commit-button")
    page.wait_for_selector("#import-show-imported")

    history = page.locator("#import-history-tbody tr", has_text=account["name"])
    undo = history.get_by_role("button", name="Annuler")
    panel = page.locator("#import-undo-panel")
    undo.click()
    expect(panel).to_contain_text(f"Import releve.qif ({account['name']}")
    expect(panel).to_contain_text("2 opérations seront supprimées")
    page.click("#import-undo-cancel")
    expect(panel).to_be_hidden()
    assert len(operations(server, account)) == 3

    undo.click()
    page.click("#import-undo-confirm")
    expect(page.locator("#app-toast")).to_contain_text("Import annulé. Sauvegarde :")
    expect(panel).to_be_hidden()
    # The undone import leaves the history.
    expect(history).to_have_count(0)
    assert [item["payee"] for item in operations(server, account)] == ["E2E saisie a la main"]


def test_an_encrypted_copy_is_given_back_as_the_original_file(page, server, tmp_path):
    """Options of the user who only has the application: pick a copy of imports/, download the statement."""
    account = new_account(server)
    source = qif(tmp_path, ("02/06/26", "-12.00", "E2E COPIE CHIFFREE"))
    original = source.read_bytes()
    imports = server["log"].parent / "data" / "imports"
    before = set(imports.glob("*_releve.qif.enc"))
    analyze(page, account, source)
    page.click("#import-commit-button")
    page.wait_for_selector("#import-show-imported")
    (copy,) = set(imports.glob("*_releve.qif.enc")) - before
    assert copy.read_bytes().startswith(b"NovaCompte-import-v1")

    with page.expect_download() as download:
        with page.expect_file_chooser() as chooser:
            page.click("#import-decrypt-button")
        chooser.value.set_files(copy)

    assert download.value.suggested_filename == copy.name.removesuffix(".enc")
    assert open(download.value.path(), "rb").read() == original
