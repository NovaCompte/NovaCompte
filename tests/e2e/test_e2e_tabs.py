"""The other tabs in a real browser, on the full demo base: Bourse, Comptes, Transactions, Etats, Summary.

Yahoo answers from the recorded fixtures (tests/e2e/serve_offline.py): every search returns the
Air Liquide lines, every chart the Air Liquide year.
"""

import itertools
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, settled, toast
from tests.e2e.seed import PEA

_numbers = itertools.count(1)


# ---- Bourse ----

def add_to_watchlist(page, symbol: str) -> None:
    open_tab(page, "bourse")
    page.fill("#market-search", "air")
    option = page.locator("#market-suggestions li[role=option]", has_text=symbol).first
    option.wait_for()
    option.click()


def test_bourse_search_add_chart_periods_and_remove(page):
    add_to_watchlist(page, "AIL.F")
    assert "ajouté" in toast(page)
    row = page.locator("#market-list [aria-label]", has_text="AIL.F").first
    expect(row).to_be_visible()
    row.click()
    expect(page.locator("#market-chart")).to_be_visible()
    expect(page.locator("#market-price")).not_to_be_empty()
    for button in page.locator("#market-periods button").all():
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#market-chart")).to_be_visible()
    page.get_by_role("button", name="Retirer L'Air Liquide S.A.").first.click()
    page.get_by_role("button", name="Retirer", exact=True).click()
    expect(page.locator("#market-list")).not_to_contain_text("AIL.F")


@pytest.mark.parametrize("allow_console_errors", [["409"]])
def test_bourse_refuses_a_security_twice(page, allow_console_errors):
    add_to_watchlist(page, "AIL.DU")
    toast(page)
    page.wait_for_selector("#app-toast:not(.show)", timeout=5000)
    add_to_watchlist(page, "AIL.DU")
    page.wait_for_selector("#app-toast.show.err")
    expect(page.locator("#market-list [aria-label]", has_text="AIL.DU")).to_have_count(1)


def test_bourse_search_with_one_letter_shows_nothing(page):
    open_tab(page, "bourse")
    page.fill("#market-search", "a")
    page.wait_for_timeout(600)
    expect(page.locator("#market-suggestions")).to_be_hidden()


def test_bourse_refresh_button(page):
    open_tab(page, "bourse")
    page.click("#market-refresh")
    expect(page.locator("#market-updated")).not_to_be_empty()


# ---- Comptes ----

def test_accounts_list_filter_and_create(page):
    open_tab(page, "comptes")
    panel = page.locator("#tab-comptes")
    expect(panel).to_contain_text(PEA)
    page.fill("#accounts-filter", "PEA essai")
    expect(panel.get_by_text("Compte-titres essai").filter(visible=True)).to_have_count(0)
    expect(panel.get_by_text(PEA).filter(visible=True).first).to_be_visible()
    page.fill("#accounts-filter", "")
    name = f"Livret e2e {next(_numbers)}"
    panel.get_by_role("button", name="Ajouter un compte").click()
    page.fill("#account-form-name", name)
    page.fill("#account-form-opening-date", "2026-01-01")
    page.fill("#account-form-opening-balance", "150")
    page.click("#account-form-submit")
    expect(panel).to_contain_text(name)


def test_account_type_sets_its_availability(page):
    """I-097: the Type list offers the precise types (never Credit) and each one fills its
    availability, which stays editable."""
    open_tab(page, "comptes")
    panel = page.locator("#tab-comptes")
    panel.get_by_role("button", name="Ajouter un compte").click()
    types = page.locator("#account-form-type option").evaluate_all("options => options.map((option) => option.value)")
    assert "assurance_vie" in types and "per" in types and "credit" not in types
    expect(page.locator("#account-form-availability")).to_have_value("daily")
    page.select_option("#account-form-type", "per")
    expect(page.locator("#account-form-availability")).to_have_value("locked")
    page.select_option("#account-form-type", "assurance_vie")
    expect(page.locator("#account-form-availability")).to_have_value("invested")
    name = f"Assurance vie e2e {next(_numbers)}"
    page.fill("#account-form-name", name)
    page.fill("#account-form-opening-date", "2026-01-01")
    page.click("#account-form-submit")
    expect(panel).to_contain_text(name)
    created = page.evaluate(f"""async () => (await (await fetch("/accounts")).json())
        .find((account) => account.name === {name!r})""")
    assert (created["type"], created["availability"]) == ("assurance_vie", "invested")


def test_accounts_sort_options_all_work(page):
    open_tab(page, "comptes")
    for value in page.locator("#accounts-sort option").evaluate_all("options => options.map((option) => option.value)"):
        page.select_option("#accounts-sort", value)
        expect(page.locator("#tab-comptes")).to_contain_text(PEA)


def test_account_with_securities_opens_its_statement(page):
    open_tab(page, "comptes")
    page.fill("#accounts-filter", PEA)
    settled(page)  # the saved sort of an earlier test redraws the list: a click during it is lost
    page.locator("#tab-comptes .account-portfolio-link").filter(visible=True).first.click()
    page.wait_for_selector("#tab-placements.active table[aria-label='Titres du compte']")
    expect(page.locator("#tab-placements")).to_contain_text(PEA)


# ---- Transactions ----

# Text of the transaction rows, the values of their fields included (the description is an input).
ROWS_TEXT = """() => [...document.querySelectorAll('#transactions-tbody tr')]
    .map((row) => [...row.querySelectorAll('input')].map((input) => input.value).join(' ') + ' ' + row.innerText).join(' | ')"""


def wait_rows(page, present: str | None = None, absent: str | None = None) -> None:
    """Wait until the transaction rows show `present` and no longer show `absent`."""
    check = f"(({ROWS_TEXT})())"
    conditions = []
    if present:
        conditions.append(f"{check}.includes({present!r})")
    if absent:
        conditions.append(f"!{check}.includes({absent!r})")
    page.wait_for_function("() => " + " && ".join(conditions))


def test_transactions_list_search_and_account_filter(page):
    open_tab(page, "transactions")
    expect(page.locator("#transactions-tbody tr").first).to_be_visible()
    page.select_option("#transactions-account-select", label=PEA)
    wait_rows(page, present="Dividende Air Liquide")
    page.fill("#transactions-search", "Distribution ETF")
    page.press("#transactions-search", "Enter")  # the search runs on change (Enter or leaving the field)
    wait_rows(page, present="Distribution ETF Monde", absent="Dividende Air Liquide")
    page.click("#transactions-reset-filters")


def test_transactions_period_choices_all_load(page):
    open_tab(page, "transactions")
    for value in page.locator("#transactions-period option").evaluate_all("options => options.map((option) => option.value)"):
        page.select_option("#transactions-period", value)
        if value == "custom":
            continue
        page.wait_for_timeout(150)
    expect(page.locator("#tab-transactions")).to_be_visible()


def test_transactions_flagged_filter(page):
    open_tab(page, "transactions")
    page.check("#transactions-flagged-only") if page.locator("#transactions-flagged-only").is_visible() else None
    expect(page.locator("#tab-transactions")).to_be_visible()


LIVRET = "Livret A Camille"  # an open account of the demo base (scripts/make_demo.py)
FORM_TRANSFERS = """() => [...document.querySelectorAll('#transaction-form-category optgroup[label="Virements"] option')]
    .map((option) => option.textContent)"""


def test_entry_form_offers_transfers_to_the_other_open_accounts(page):
    """The targets follow the chosen account: every open account but the one the entry goes to."""
    open_tab(page, "transactions")
    page.select_option("#transactions-account-select", label=LIVRET)
    wait_rows(page, absent="Dividende Air Liquide")
    targets = page.evaluate(FORM_TRANSFERS)
    assert f"Virement : {PEA}" in targets
    assert f"Virement : {LIVRET}" not in targets

    page.select_option("#transactions-account-select", label=PEA)
    wait_rows(page, present="Dividende Air Liquide")
    targets = page.evaluate(FORM_TRANSFERS)
    assert f"Virement : {LIVRET}" in targets
    assert f"Virement : {PEA}" not in targets


def test_account_created_in_comptes_reaches_transactions_without_reload(page):
    """An account created after Transactions was first shown appears there without a reload (C-199).

    Transactions used to load its accounts on its first showing only: the new account was
    missing from the account menu and from the "Virement : <compte>" targets until F5.
    """
    open_tab(page, "transactions")
    page.select_option("#transactions-account-select", label=LIVRET)
    wait_rows(page, absent="Dividende Air Liquide")

    name = f"PERECO e2e {next(_numbers)}"
    open_tab(page, "comptes")
    panel = page.locator("#tab-comptes")
    panel.get_by_role("button", name="Ajouter un compte").click()
    page.fill("#account-form-name", name)
    page.fill("#account-form-opening-date", "2026-01-01")
    page.click("#account-form-submit")
    expect(panel).to_contain_text(name)

    open_tab(page, "transactions")
    page.wait_for_function(f"() => ({FORM_TRANSFERS})().includes({f'Virement : {name}'!r})")
    menu = page.locator("#transactions-account-select option").evaluate_all("options => options.map((option) => option.textContent)")
    assert name in menu
    # The account, the page and the rows on screen are kept: only the lists were reloaded.
    assert page.locator("#transactions-account-select option:checked").inner_text() == LIVRET
    row_targets = page.locator("#transactions-tbody tr select optgroup[label='Virements'] option")
    expect(row_targets.filter(has_text=f"Virement : {name}").first).to_be_attached()  # the rows are drawn after the form


def test_category_created_elsewhere_reaches_transactions_without_reload(page, server):
    """Same reload at the next showing for the categories: a new one joins the lists, a deleted one leaves (C-199)."""
    open_tab(page, "transactions")
    expect(page.locator("#transactions-tbody tr").first).to_be_visible()
    name = f"E2E categorie {next(_numbers)}"
    created = server["client"].post("/categories", json={"name": name, "kind": "depense"})
    assert created.status_code == 201, created.text
    listed = f"""() => [...document.querySelectorAll('#transaction-form-category option')]
        .some((option) => option.textContent === {name!r})"""
    try:
        open_tab(page, "summary")
        open_tab(page, "transactions")
        page.wait_for_function(listed)
        filter_options = page.locator("#transactions-category-filter option").evaluate_all(
            "options => options.map((option) => option.textContent)")
        assert name in filter_options
    finally:
        server["client"].delete(f"/categories/{created.json()['id']}")
    open_tab(page, "summary")
    open_tab(page, "transactions")
    page.wait_for_function(f"() => !({listed})()")


def test_entry_form_creates_a_transfer(page, server):
    """Choosing "Virement : <compte>" in the entry form creates the operation as a transfer to that account."""
    payee = f"E2E virement saisi {next(_numbers)}"
    open_tab(page, "transactions")
    page.select_option("#transactions-account-select", label=LIVRET)
    page.click("#transaction-new")
    page.fill("#transaction-form-date", "2026-11-15")
    page.fill("#transaction-form-payee", payee)
    combo = page.locator("#transaction-form-category-combo")
    combo.click()
    combo.fill(PEA)
    page.locator("#combo-popup [role=option]", has_text=f"Virement : {PEA}").first.click()
    page.fill("#transaction-form-amount", "-123.45")
    page.click("#transaction-form button[type=submit]")
    # Nothing opposite exists in the target account: the form offers to create it, like a row
    # does (tests/e2e/test_e2e_transfers.py). Declined here.
    expect(page.locator("#app-dialog-title")).to_have_text("Créer l'opération en face ?")
    page.click("#app-dialog-cancel")
    wait_rows(page, present=payee)

    found = server["client"].get("/transactions/search", params={"text": payee}).json()["items"]
    try:
        assert len(found) == 1
        # The offer was declined: the transfer waits for the import of the target account.
        assert found[0]["transfer_state"] == "pending"
        assert found[0]["transfer_account_id"] == server["ids"]["accounts"][PEA]
        assert found[0]["category_id"] is None
        assert "Virement en attente" in toast(page)
    finally:
        for item in found:
            server["client"].delete(f"/transactions/{item['id']}")


# ---- Etats, Summary, theme ----

@pytest.mark.parametrize("view", ["etats-view-pivot", "etats-view-networth"])
def test_reports_views_draw(page, view):
    open_tab(page, "etats")
    button = page.locator(f"#{view}")
    if button.is_visible():
        button.click()
    expect(page.locator("#tab-etats")).not_to_be_empty()


def test_summary_privacy_button_hides_amounts_everywhere(page):
    open_tab(page, "summary")
    page.click("#summary-privacy-toggle")
    assert page.evaluate("document.documentElement.dataset.privacy") == "on"
    open_tab(page, "placements")
    page.wait_for_selector("table[aria-label='Comptes qui contiennent des titres'] td.amount")
    assert page.evaluate("getComputedStyle(document.querySelector(\"table[aria-label='Comptes qui contiennent des titres'] td.amount\")).filter").startswith("blur")
    # Saved before the page closes: the base would keep the amounts hidden for the next tests.
    with page.expect_response(lambda r: r.url.endswith("/settings/privacy") and '"off"' in (r.request.post_data or "")):
        page.click("#privacy-toggle-button")
    assert page.evaluate("document.documentElement.dataset.privacy") == "off"


def test_summary_accounts_block_sorts_by_name_type_and_balance(page, server):
    """The headers of "Par compte" sort the block; the choice comes back after a reload."""
    open_tab(page, "summary")
    block = page.locator("#dashboard-grid .dash-block", has=page.locator("h2", has_text="Par compte"))
    names = "rows => rows.map((row) => row.cells[0].innerText.trim())"
    types = "rows => rows.map((row) => row.cells[1].innerText.trim())"
    balances = "rows => rows.map((row) => window.ui.parseAmount(row.cells[2].innerText.replace(/[^\\d,.\\-\\s]/g, '')))"
    rows = block.locator("tbody tr")
    expect(rows.first).to_be_visible()
    collate = "(list) => [...list].sort((a, b) => a.localeCompare(b, 'fr', { sensitivity: 'base', numeric: true }))"

    block.get_by_role("button", name="Trier par compte").click()
    shown = rows.evaluate_all(names)
    assert len(shown) > 2 and shown == page.evaluate(collate, shown)
    block.get_by_role("button", name="Trier par compte").click()
    assert rows.evaluate_all(names) == shown[::-1]

    block.get_by_role("button", name="Trier par type").click()
    shown_types = rows.evaluate_all(types)
    assert len(set(shown_types)) > 1 and shown_types == page.evaluate(collate, shown_types)

    block.get_by_role("button", name="Trier par solde").click()
    amounts = rows.evaluate_all(balances)
    assert amounts == sorted(amounts, reverse=True)
    expect(block.locator("th[aria-sort='descending']")).to_have_text("Solde")
    # Reloading before the sort is saved in the base would lose it: wait for the answer.
    with page.expect_response(lambda r: "/settings/ui." in r.url and "asc" in (r.request.post_data or "")):
        block.get_by_role("button", name="Trier par solde").click()
    assert rows.evaluate_all(balances) == sorted(amounts)

    # A new browser profile has no local copy: the one saved in the base brings the sort back.
    page.evaluate("localStorage.removeItem('nm.summary.accountsSort')")
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "summary")
    expect(block.locator("th[aria-sort='ascending']")).to_have_text("Solde")
    assert rows.evaluate_all(balances) == sorted(amounts)
    server["client"].put("/settings/ui.summary_accounts_sort", json={"value": "default"})


def test_summary_long_table_block_can_be_shown_in_full(page, server):
    """A table block taller than its box offers "Afficher tout le tableau"; the choice survives a reload."""
    client = server["client"]
    config = {"period": "all", "rows": "payee", "columns": "year", "small_threshold_pct": 0}
    report = client.post("/reports/pivot/saved", json={"name": f"E2E long {next(_numbers)}", "config": config})
    assert report.status_code == 201, report.text
    block = client.post("/dashboard/blocks", json={"saved_report_id": report.json()["id"], "display": "table", "width": "full"})
    assert block.status_code == 201, block.text
    block_id = block.json()["id"]
    try:
        open_tab(page, "summary")
        card = page.locator(f'#dashboard-grid .dash-block[data-block-id="{block_id}"]')
        scroll = card.locator(".dash-body > .pivot-scroll")
        expect(scroll.locator("tbody tr").first).to_be_visible()
        assert scroll.evaluate("box => box.scrollHeight > box.clientHeight + 1"), "the table must overflow its box"

        card.get_by_role("button", name="Afficher tout le tableau").click()
        expanded = re.compile(r"\bis-expanded\b")
        expect(card).to_have_class(expanded)
        assert scroll.evaluate("box => box.scrollHeight <= box.clientHeight + 1")
        expect(card.get_by_role("button", name="Réduire le tableau")).to_have_attribute("aria-expanded", "true")

        page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "summary")
        expect(card).to_have_class(expanded)
        card.get_by_role("button", name="Réduire le tableau").click()
        expect(card).not_to_have_class(expanded)
        assert scroll.evaluate("box => box.scrollHeight > box.clientHeight + 1")
    finally:
        client.delete(f"/dashboard/blocks/{block_id}?delete_report=true")
        page.evaluate("localStorage.removeItem('dashboard-expanded-blocks')")


def test_privacy_choice_survives_a_reload(page):
    assert page.evaluate("document.documentElement.dataset.privacy") == "off", "left hidden by an earlier test"
    # Each choice is saved before the page reloads or closes: the base would keep the former one (C-205, C-265).
    with page.expect_response(lambda r: r.url.endswith("/settings/privacy") and r.request.method == "PUT"):
        page.click("#privacy-toggle-button")
    page.reload()
    page.wait_for_selector("#app-main")
    assert page.evaluate("document.documentElement.dataset.privacy") == "on"
    with page.expect_response(lambda r: r.url.endswith("/settings/privacy") and r.request.method == "PUT"):
        page.click("#privacy-toggle-button")


def test_theme_button_switches_and_back(page):
    before = page.evaluate("document.documentElement.dataset.theme || ''")
    toggle = page.locator(".tab-bar button", has_text="Thème").first
    toggle.click()
    after = page.evaluate("document.documentElement.dataset.theme || ''")
    assert after != before
    page.locator(".tab-bar button", has_text="Thème").first.click()
    assert page.evaluate("document.documentElement.dataset.theme || ''") == before


def test_comptes_sort_is_remembered_after_closing(page, server):
    open_tab(page, "comptes")
    with page.expect_response(lambda r: r.url.endswith("/settings/ui.accounts_sort") and r.request.method == "PUT"):
        page.select_option("#accounts-sort", "amount-desc")

    page.reload()
    page.wait_for_selector("#app-main")
    assert page.input_value("#accounts-sort") == "amount-desc"

    # A new browser profile has no local copy: the one saved in the base brings the sort back.
    page.evaluate("localStorage.removeItem('nm.accounts.sort')")
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "comptes")
    page.wait_for_function("document.getElementById('accounts-sort').value === 'amount-desc'")
    server["client"].put("/settings/ui.accounts_sort", json={"value": "default"})


def test_late_base_reply_does_not_undo_a_choice_just_made(page, server):
    """The saved sort read at start-up arrives after the user picked another one: the choice stays."""
    server["client"].put("/settings/ui.accounts_sort", json={"value": "amount-asc"})
    held = []

    def hold_reads(route):
        """Keep the start-up read waiting, let the save through."""
        if route.request.method == "GET":
            held.append(route)
        else:
            route.continue_()

    page.route("**/settings/ui.accounts_sort", hold_reads)
    try:
        with page.expect_request(lambda r: r.url.endswith("/settings/ui.accounts_sort")):
            page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "comptes")
        page.select_option("#accounts-sort", "amount-desc")
        assert held
        for route in held:
            with page.expect_response(lambda r: r.url.endswith("/settings/ui.accounts_sort") and r.request.method == "GET"):
                route.fulfill(json={"key": "ui.accounts_sort", "value": "amount-asc"})
        page.evaluate("() => new Promise((done) => setTimeout(done, 50))")
        assert page.input_value("#accounts-sort") == "amount-desc"
    finally:
        page.unroute("**/settings/ui.accounts_sort")
        server["client"].put("/settings/ui.accounts_sort", json={"value": "default"})


def test_transactions_page_size_comes_back_from_the_base(page, server):
    open_tab(page, "transactions")
    page.wait_for_selector("#transactions-page-size")
    # Reloading before the choice is saved in the base would lose it: wait for the answer.
    with page.expect_response(lambda r: r.url.endswith("/settings/ui.transactions_page_size") and r.request.method == "PUT"):
        page.select_option("#transactions-page-size", "200")

    # Launcher on another port: the browser copy is gone, only the base remembers.
    page.evaluate("localStorage.removeItem('nm.transactions.pageSize')")
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "transactions")
    page.wait_for_function("document.getElementById('transactions-page-size')?.value === '200'")
    # The next tests share the base: leaving before the answer would keep 200 lines for them.
    with page.expect_response(lambda r: r.url.endswith("/settings/ui.transactions_page_size") and r.request.method == "PUT"):
        page.select_option("#transactions-page-size", "100")
