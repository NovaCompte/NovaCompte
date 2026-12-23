"""Bank connection screens in a real browser, with the /bank-sync routes answered by the test.

Enable Banking is never reached: the status, link, fetch and logo routes are intercepted in the
page (Playwright routing). The fetch answers with a real analysis of a small QIF made by the
server, so the shared import preview is exercised for real.
"""

import json

from tests.e2e.conftest import open_tab
from tests.e2e.serve_offline import logo_png

BANK_QIF = (
    "!Type:Bank\r\n"
    "D04/06/26\r\n"
    "T-23.45\r\n"
    "PE2E BANQUE EPICERIE\r\n"
    "^\r\n"
)


def _connection(account_id: int | None, expired: bool = False, connection_id: int = 1,
                bank_name: str = "Banque E2E", logo_url: str | None = None, prefix: str = "") -> dict:
    """A connected bank with a current account (linked to `account_id` or not) and a card.

    `prefix` names the accounts apart and `connection_id` gives them other link ids, for a second bank."""
    base = 10 * connection_id
    return {
        "id": connection_id, "bank_name": bank_name, "country": "FR",
        "state": "expired" if expired else "authorized", "valid_until": "2027-03-01T00:00:00Z",
        "logo_url": logo_url,
        "accounts": [
            {"link_id": base + 1, "name": f"{prefix}Compte courant E2E", "account_type": "CACC",
             "iban_masked": "FR76 **** 1234", "account_id": account_id,
             "account_name": "E2E banque" if account_id else None, "last_import_at": None},
            {"link_id": base + 2, "name": f"{prefix}Carte E2E", "account_type": "CARD", "iban_masked": None,
             "account_id": None, "account_name": None, "last_import_at": None},
        ],
    }


def _status(account_id: int | None, expired: bool = False) -> dict:
    """A configured application with one bank, a current account (linked or not) and a card."""
    return {"configured": True, "application_id": "app-e2e", "sessions": [_connection(account_id, expired)]}


def _two_banks(account_id: int | None = None) -> dict:
    """Two connected banks: the first with a logo, the second without (its tile shows the name)."""
    return {"configured": True, "application_id": "app-e2e", "sessions": [
        _connection(account_id, logo_url=LOGO_URL),
        _connection(None, connection_id=2, bank_name="Crédit Sans Logo", prefix="CSL "),
    ]}


# The address status() gives: the logo id, then a digest of its bytes (ignored by the route).
LOGO_URL = "/bank-sync/logos/7?v=0123456789ab"


def _json(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


def _serve_logo(page) -> None:
    """Answer the logo of the first bank with a real PNG, as the server would."""
    page.route(lambda url: "/bank-sync/logos/7?v=" in url, lambda route: route.fulfill(
        status=200, content_type="image/png", body=logo_png(), headers={"X-Content-Type-Options": "nosniff"}))


def _new_account(client) -> dict:
    """A NovaCompte account the bank's current account can feed."""
    return client.post("/accounts", json={
        "name": "E2E banque", "type": "courant", "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()


def _analysis_route(client, account):
    """A fetch route answering with the server's real analysis of BANK_QIF for `account`."""
    def on_fetch(route):
        analysis = client.post("/imports/analyze", data={"account_id": str(account["id"])},
                               files={"file": ("banque-e2e.qif", BANK_QIF.encode("utf-8"), "text/plain")}).json()
        _json(route, {**analysis, "account_id": account["id"], "date_notice": "1 opération en attente n'est pas reprise."})
    return on_fetch


def test_banks_tab_links_an_account_and_import_fetches_into_the_preview(page, server):
    client = server["client"]
    account = _new_account(client)
    state = {"status": _status(None), "calls": []}

    def on_status(route):
        state["calls"].append("status")
        _json(route, state["status"])

    def on_link(route):
        body = json.loads(route.request.post_data)
        state["status"] = _status(body["account_id"])
        _json(route, state["status"]["sessions"][0]["accounts"][0])

    page.route("**/bank-sync/status", on_status)
    page.route("**/bank-sync/links/11", on_link)
    page.route("**/bank-sync/links/11/fetch", _analysis_route(client, account))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    page.wait_for_selector("#bank-sync-ready:not([hidden])")
    # The detail is drawn once the NovaCompte accounts are read, after the status; with a single
    # bank it is open without a click.
    warning = page.locator("#bank-sync-detail .bank-sync-card-warning")
    warning.wait_for()
    assert "débit immédiat" in warning.inner_text()
    assert page.inner_text("#bank-sync-app-label") == "app-e2e"
    assert page.locator("#bank-sync-setup").is_hidden()
    assert page.locator("#bank-sync-tiles .bank-tile").first.get_attribute("aria-expanded") == "true"
    assert state["calls"] == ["status"]

    open_tab(page, "import")
    assert page.locator("#bank-sync-import-card").is_hidden()

    open_tab(page, "banques")
    page.select_option("select[aria-label='Compte NovaCompte alimenté par Compte courant E2E']", str(account["id"]))
    page.wait_for_function("document.querySelector('#bank-sync-import-card').hidden === false")

    open_tab(page, "import")
    row = page.locator("#bank-sync-import-tbody tr", has_text="Compte courant E2E")
    assert "E2E banque" in row.inner_text()
    row.get_by_role("button", name="Récupérer").click()
    page.locator("#import-preview-tbody tr", has_text="BANQUE EPICERIE").wait_for()
    assert "en attente" in page.inner_text("#import-date-notice-text")
    assert page.get_attribute("#bank-sync-import-card", "aria-busy") is None
    assert page.input_value("#import-account-select") == str(account["id"])
    page.click("#import-cancel-button")


def test_tiles_show_the_logo_or_the_name_and_a_click_shows_the_bank_accounts(page, server):
    _serve_logo(page)
    page.route("**/bank-sync/status", lambda route: _json(route, _two_banks()))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    tiles = page.locator("#bank-sync-tiles .bank-tile")
    tiles.nth(2).wait_for()
    assert tiles.count() == 3
    with_logo, by_name, add = tiles.nth(0), tiles.nth(1), tiles.nth(2)

    # The logo tile: the image (decorative, empty alternative) and the name as text under it.
    logo = with_logo.locator("img")
    page.wait_for_function("document.querySelector('#bank-sync-tiles .bank-tile img')?.naturalWidth > 0")
    assert logo.get_attribute("alt") == "" and logo.get_attribute("src") == LOGO_URL
    assert "Banque E2E" in with_logo.inner_text()
    # The other tile: no image, the name written large.
    assert by_name.locator("img").count() == 0
    assert by_name.locator(".bank-tile-name.bank-tile-name-large").inner_text() == "Crédit Sans Logo"
    for tile in (with_logo, by_name):
        assert "Autorisée jusqu'au 01/03/2027" in tile.inner_text()
        assert "Aucun compte rattaché" in tile.inner_text()
        assert tile.get_attribute("aria-controls") == "bank-sync-detail"
    assert "Connecter une banque" in add.inner_text()

    # Two banks: nothing open until a click.
    assert page.locator("#bank-sync-detail").is_hidden()
    assert with_logo.get_attribute("aria-expanded") == "false" and by_name.get_attribute("aria-expanded") == "false"

    by_name.click()
    detail = page.locator("#bank-sync-detail")
    detail.locator("tr", has_text="CSL Compte courant E2E").wait_for()
    assert by_name.get_attribute("aria-expanded") == "true" and with_logo.get_attribute("aria-expanded") == "false"
    assert "Crédit Sans Logo" in detail.locator("h2").inner_text()
    assert "Banque E2E" not in detail.inner_text()
    assert detail.get_by_role("button", name="Renouveler").count() == 1
    assert detail.get_by_role("button", name="Déconnecter").count() == 1

    with_logo.click()
    detail.locator("h2", has_text="Banque E2E").wait_for()
    assert with_logo.get_attribute("aria-expanded") == "true" and by_name.get_attribute("aria-expanded") == "false"
    assert "CSL" not in detail.inner_text()


def test_two_logins_at_one_bank_show_two_tiles_each_with_its_own_accounts(page, server):
    """A couple after the joint account moved to the second login: same bank name twice."""
    account = _new_account(server["client"])
    first = _connection(None, prefix="Seul ")
    first["accounts"] = first["accounts"][1:]
    second = _connection(account["id"], connection_id=2, prefix="Joint ")
    status = {"configured": True, "application_id": "app-e2e", "sessions": [first, second]}
    page.route("**/bank-sync/status", lambda route: _json(route, status))
    open_tab(page, "banques")

    tiles = page.locator("#bank-sync-tiles .bank-tile[data-connection-id]")
    tiles.nth(1).wait_for()
    assert tiles.count() == 2
    assert "Aucun compte rattaché" in tiles.nth(0).inner_text()
    assert "1 compte rattaché" in tiles.nth(1).inner_text()
    detail = page.locator("#bank-sync-detail")
    tiles.nth(0).click()
    detail.locator("tbody tr", has_text="Seul Carte E2E").wait_for()
    assert detail.locator("tbody tr").count() == 1
    tiles.nth(1).click()
    detail.locator("tbody tr", has_text="Joint Compte courant E2E").wait_for()
    assert detail.locator("tbody tr").count() == 2
    assert "Seul" not in detail.inner_text()


def test_chosen_bank_stays_chosen_after_a_reload_and_is_dropped_when_it_disappears(page, server):
    client = server["client"]
    account = _new_account(client)
    state = {"status": _two_banks()}

    def on_link(route):
        body = json.loads(route.request.post_data)
        state["status"] = _two_banks(body["account_id"])
        _json(route, state["status"]["sessions"][0]["accounts"][0])

    _serve_logo(page)
    page.route("**/bank-sync/status", lambda route: _json(route, state["status"]))
    page.route("**/bank-sync/links/11", on_link)
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    page.locator("#bank-sync-tiles .bank-tile").first.click()
    page.select_option("select[aria-label='Compte NovaCompte alimenté par Compte courant E2E']", str(account["id"]))
    # The link reloads the status: the tile now counts one account and the same bank stays open.
    page.locator("#bank-sync-tiles .bank-tile", has_text="1 compte rattaché").wait_for()
    assert page.locator("#bank-sync-tiles .bank-tile").first.get_attribute("aria-expanded") == "true"
    assert page.locator("#bank-sync-detail").is_visible()

    # The open bank vanishes (disconnected elsewhere), two remain: nothing is open any more.
    state["status"] = {**_two_banks(), "sessions": [
        _connection(None, connection_id=2, bank_name="Crédit Sans Logo", prefix="CSL "),
        _connection(None, connection_id=3, bank_name="Troisième Banque", prefix="TB "),
    ]}
    open_tab(page, "import")
    open_tab(page, "banques")
    page.locator("#bank-sync-tiles .bank-tile", has_text="Troisième Banque").wait_for()
    assert page.locator("#bank-sync-detail").is_hidden()
    assert page.locator("#bank-sync-tiles .bank-tile[aria-expanded='true']").count() == 0


def test_add_tile_opens_the_connect_panel(page, server):
    page.route("**/bank-sync/status", lambda route: _json(route, {**_status(None), "sessions": []}))
    page.route("**/bank-sync/banks*", lambda route: _json(route, {"banks": [{"name": "Banque E2E", "country": "FR",
                                                                             "max_days": 180, "beta": False}],
                                                                  "redirect_urls": ["https://exemple.test/retour-banque"]}))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    add = page.locator("#bank-sync-connect")
    add.wait_for()
    # An application without banks: the grid holds the add tile alone.
    assert page.locator("#bank-sync-tiles .bank-tile").count() == 1
    assert add.get_attribute("aria-expanded") == "false"
    add.click()
    page.wait_for_selector("#bank-sync-connect-panel:not([hidden])")
    page.locator("#bank-sync-bank option", has_text="Banque E2E").wait_for(state="attached")
    assert add.get_attribute("aria-expanded") == "true"
    page.click("#bank-sync-connect-cancel")
    page.wait_for_selector("#bank-sync-connect-panel", state="hidden")
    assert add.get_attribute("aria-expanded") == "false"


def test_fetch_from_the_bank_detail_brings_the_preview_in_the_import_tab(page, server):
    client = server["client"]
    account = _new_account(client)
    page.route("**/bank-sync/status", lambda route: _json(route, _status(account["id"])))
    page.route("**/bank-sync/links/11/fetch", _analysis_route(client, account))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    row = page.locator("#bank-sync-detail tr", has_text="Compte courant E2E")
    row.get_by_role("button", name="Récupérer").wait_for()
    assert "Jamais" in row.inner_text()
    # The card is not linked: no fetch for it.
    assert page.locator("#bank-sync-detail tr", has_text="Carte E2E").get_by_role("button", name="Récupérer").count() == 0
    row.get_by_role("button", name="Récupérer").click()
    page.wait_for_selector("#tab-import.active")
    page.locator("#import-preview-tbody tr", has_text="BANQUE EPICERIE").wait_for()
    assert page.input_value("#import-account-select") == str(account["id"])
    assert page.get_attribute("#bank-sync-detail", "aria-busy") is None
    page.click("#import-cancel-button")


def test_nothing_of_the_bank_connection_is_in_the_options(page):
    open_tab(page, "options")
    assert page.locator("#tab-options [id^='bank-sync']").count() == 0
    assert "Connexion bancaire" not in page.inner_text("#tab-options")


def test_expired_connection_sends_to_the_banks_tab(page, server):
    page.route("**/bank-sync/status", lambda route: _json(route, _status(1, expired=True)))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "import")
    row = page.locator("#bank-sync-import-tbody tr", has_text="Compte courant E2E")
    assert "À reconnecter" in row.inner_text()
    assert row.get_by_role("button", name="Récupérer").count() == 0
    row.get_by_role("button", name="Ouvrir l'onglet Banques").click()
    page.wait_for_selector("#tab-banques.active")
    tile = page.locator("#bank-sync-tiles .bank-tile", has_text="Banque E2E")
    tile.wait_for()
    assert "À reconnecter" in tile.inner_text()
    page.locator("#bank-sync-detail").get_by_role("button", name="Reconnecter").wait_for()


def test_help_button_of_the_tab_shows_the_guide_screenshots(page):
    """The "?" of the tab opens the guide section, and its screenshots survive DOMPurify and load."""
    open_tab(page, "banques")
    page.click("#tab-banques .page-title button[data-help]")
    page.wait_for_selector("#tab-aide.active")
    images = page.locator("#help-content img[src*='/aide/connexion-bancaire/']")
    images.first.wait_for()
    assert images.count() == 7
    page.wait_for_function(
        "[...document.querySelectorAll(\"#help-content img[src*='/aide/connexion-bancaire/']\")]"
        ".every((img) => img.complete && img.naturalWidth > 0)")
    assert all(images.nth(index).get_attribute("alt") for index in range(images.count()))


def test_unconfigured_tab_shows_the_application_form(page):
    page.route("**/bank-sync/status",
               lambda route: _json(route, {"configured": False, "application_id": None, "sessions": []}))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    page.wait_for_selector("#bank-sync-setup:not([hidden])")
    assert page.locator("#bank-sync-ready").is_hidden()
    assert page.locator("#bank-sync-tiles").is_hidden()
    page.click("#bank-sync-save")
    assert "identifiant" in page.inner_text("#bank-sync-setup-message")


def test_bank_return_finishes_the_connection_by_itself(page, server):
    """The bank sends the browser to /retour-banque: NovaCompte finishes the connection, no paste."""
    sent = []

    def on_complete(route):
        sent.append(json.loads(route.request.post_data)["returned_url"])
        _json(route, _status(None))

    page.route("**/bank-sync/status", lambda route: _json(route, _status(None)))
    page.route("**/bank-sync/sessions/complete", on_complete)
    page.goto("/retour-banque?state=etat-e2e&code=code-e2e")
    page.wait_for_selector("#tab-banques.active")
    page.locator("#bank-sync-tiles", has_text="Banque E2E").wait_for()
    assert sent == [f"{server['url']}/retour-banque?state=etat-e2e&code=code-e2e"]
    assert page.evaluate("sessionStorage.getItem('newmoney-bank-return')") is None
    assert "code" not in page.url and "retour-banque" not in page.url
    assert page.locator("#bank-sync-connect-panel").is_hidden()

    # A reload does not send the same code again.
    page.reload()
    page.wait_for_selector("#app-main")
    assert len(sent) == 1


def test_failed_bank_return_leaves_the_address_ready_to_paste(page, server):
    """When the automatic end fails, the address waits in the paste field of the Banques tab.

    The refusal is a 422 here: the page treats every status but 401 and 423 alike, and the
    harness fails a test on any 5xx answer (an Enable Banking refusal is a 502 in real use)."""
    page.route("**/bank-sync/status", lambda route: _json(route, _status(None)))
    page.route("**/bank-sync/sessions/complete",
               lambda route: _json(route, {"detail": "Enable Banking a refusé la demande (422) : code expiré"}, 422))
    page.goto("/retour-banque?state=etat-e2e&code=code-e2e")
    page.wait_for_selector("#tab-banques.active")
    page.wait_for_selector("#bank-sync-return:not([hidden])")
    assert page.input_value("#bank-sync-returned-url") == f"{server['url']}/retour-banque?state=etat-e2e&code=code-e2e"
    assert page.evaluate("sessionStorage.getItem('newmoney-bank-return')") is None


def test_waiting_tab_notices_a_connection_finished_in_another_tab(page, server):
    """The tab that opened the bank page closes its paste step once the return tab has connected
    the bank, and shows the new bank's accounts."""
    state = {"status": {**_status(None), "sessions": []}}
    page.route("**/bank-sync/status", lambda route: _json(route, state["status"]))
    page.route("**/bank-sync/banks*", lambda route: _json(route, {"banks": [{"name": "Banque E2E", "country": "FR",
                                                                             "max_days": 180, "beta": False}],
                                                                  "redirect_urls": ["https://exemple.test/retour-banque"]}))
    page.route("**/bank-sync/sessions", lambda route: _json(route, {"url": "about:blank", "redirect_url": "https://exemple.test/retour-banque"}))
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "banques")
    page.click("#bank-sync-connect")
    page.locator("#bank-sync-bank option", has_text="Banque E2E").wait_for(state="attached")
    page.select_option("#bank-sync-bank", "Banque E2E")
    with page.context.expect_page() as popup:
        page.click("#bank-sync-start")
    popup.value.close()
    page.wait_for_selector("#bank-sync-return:not([hidden])")

    state["status"] = _status(None)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#bank-sync-connect-panel", state="hidden")
    page.locator("#bank-sync-detail", has_text="Compte courant E2E").wait_for()


CONTROL_PANEL = "https://enablebanking.com/cp/applications"


def test_bank_without_accounts_says_to_link_them_on_enable_banking(page, server):
    """C-231: a restricted application read no account: the tile warns, the detail links to the panel."""
    empty = {**_connection(None), "accounts": []}
    page.route("**/bank-sync/status", lambda route: _json(route, {**_status(None), "sessions": [empty]}))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    tile = page.locator("#bank-sync-tiles .bank-tile[data-connection-id='1']")
    tile.wait_for()
    count = tile.locator(".bank-tile-count")
    assert count.inner_text() == "⚠ Aucun compte donné"
    assert "bank-tile-count-warning" in count.get_attribute("class")
    # A single bank opens its detail by itself.
    help_text = page.locator("#bank-sync-detail .bank-sync-link-reminder")
    help_text.wait_for()
    assert "Link accounts" in help_text.inner_text() and "Renouveler" in help_text.inner_text()
    link = help_text.locator("a")
    assert link.get_attribute("href") == CONTROL_PANEL
    assert link.get_attribute("target") == "_blank" and link.get_attribute("rel") == "noopener"


def test_connect_panel_reminds_to_link_a_new_bank_only(page, server):
    """The "link first" reminder shows for a bank not connected yet, not for one being renewed."""
    page.route("**/bank-sync/status", lambda route: _json(route, _status(None)))
    page.route("**/bank-sync/banks*", lambda route: _json(route, {"banks": [
        {"name": "Banque E2E", "country": "FR", "max_days": 180, "beta": False},
        {"name": "Autre Banque", "country": "FR", "max_days": 90, "beta": False},
    ], "redirect_urls": ["https://exemple.test/retour-banque"]}))
    page.reload()
    page.wait_for_selector("#app-main")

    open_tab(page, "banques")
    page.locator("#bank-sync-connect").click()
    page.locator("#bank-sync-bank option", has_text="Autre Banque").wait_for(state="attached")
    reminder = page.locator("#bank-sync-link-reminder")
    page.select_option("#bank-sync-bank", "Autre Banque")
    reminder.wait_for()
    assert "Link accounts" in reminder.inner_text()
    assert reminder.locator("a").get_attribute("href") == CONTROL_PANEL
    page.select_option("#bank-sync-bank", "Banque E2E")
    reminder.wait_for(state="hidden")
    page.click("#bank-sync-connect-cancel")
