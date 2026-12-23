"""The content security policy on every screen, and small faults of the security screens.

The shared server is only read here: the answers that would change something are replaced in
the browser (page.route).
"""

import re

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, settled

TABS = ("summary", "transactions", "etats", "placements", "credits", "bourse", "import", "banques",
        "comptes", "categories", "regles", "options", "aide")


def test_no_screen_breaks_the_content_security_policy(page, server):
    """Every tab, the charts and the diagrams of the help, with inline and foreign scripts forbidden."""
    violations = []
    page.expose_function("noteViolation", lambda what: violations.append(what))
    page.add_init_script(
        "document.addEventListener('securitypolicyviolation',"
        " (event) => window.noteViolation(`${event.violatedDirective} ${event.blockedURI}`));"
    )
    response = page.goto("/")
    assert "script-src 'self'" in response.headers["content-security-policy"]
    page.wait_for_selector("#app-main")
    assert page.locator("html").get_attribute("data-theme") in ("light", "dark")
    for tab in TABS:
        open_tab(page, tab)
        settled(page)
    open_tab(page, "aide")
    page.locator("#help-doc-list button", has_text="Architecture").click()
    expect(page.locator("#help-content .help-diagram svg").first).to_be_visible(timeout=30_000)
    settled(page)
    assert violations == []


def test_a_second_dialog_answers_for_itself(page):
    """Opening a dialog over another refuses the first and waits for the second."""
    page.evaluate(
        "() => { window.__first = 'pending'; window.__second = 'pending';"
        " window.ui.confirm({ title: 'Premier' }).then((ok) => { window.__first = ok; });"
        " window.ui.confirm({ title: 'Second' }).then((ok) => { window.__second = ok; }); }"
    )
    page.wait_for_function("() => window.__first === false")
    expect(page.locator("#app-dialog-title")).to_have_text("Second")
    page.evaluate("() => new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve)))")
    assert page.evaluate("() => window.__second") == "pending"
    page.click("#app-dialog-confirm")
    page.wait_for_function("() => window.__second === true")


def test_a_refused_password_change_empties_the_new_password_fields(page, allow_console_errors):
    allow_console_errors.append("status of 500")
    page.route("**/security/password", lambda route: route.fulfill(status=409, json={"detail": "Refus d'essai"}))
    open_tab(page, "options")
    page.fill("#security-current-password", "ancien mot de passe")
    page.fill("#security-new-password", "nouveau mot de passe")
    page.fill("#security-confirm-password", "nouveau mot de passe")
    page.click("#security-password-submit")
    expect(page.locator("#security-password-message")).to_have_text("Refus d'essai")
    expect(page.locator("#security-new-password")).to_have_value("")
    expect(page.locator("#security-confirm-password")).to_have_value("")


def test_a_refused_recovery_empties_the_new_password_fields(page):
    page.route("**/security/recover", lambda route: route.fulfill(status=409, json={"detail": "Refus d'essai"}))
    page.evaluate("() => window.lock.show({ status: 'locked', idle_minutes: null })")
    page.locator("#lock-screen").get_by_text("Mot de passe oublié ?").click()
    fields = page.locator("#lock-screen input[type=password]")
    page.locator("#lock-screen .lock-key-input").fill("AAAA")
    fields.nth(0).fill("nouveau mot de passe")
    fields.nth(1).fill("nouveau mot de passe")
    page.locator("#lock-screen button[type=submit]").click()
    expect(page.locator("#lock-screen")).to_contain_text("Refus d'essai")
    expect(fields.nth(0)).to_have_value("")
    expect(fields.nth(1)).to_have_value("")


def test_purging_plaintext_copies_refreshes_the_backup_list(page):
    page.route("**/security/plaintext-backups",
               lambda route: route.fulfill(json={"filenames": ["newmoney_ancienne.db"]}))
    page.route("**/security/purge-plaintext-backups",
               lambda route: route.fulfill(json={"deleted": ["newmoney_ancienne.db"]}))
    open_tab(page, "options")
    page.locator("#security-plaintext-list input[type=checkbox]").check()
    settled(page)
    page.click("#security-plaintext-purge")
    with page.expect_request(re.compile(r"/backups$")):
        page.click("#app-dialog-confirm")


def test_the_deletion_window_asks_for_no_password_before_it_knows(page):
    """The password field only appears once the server said that the folder has one."""
    held = []
    page.route("**/security/folders/*/contents", lambda route: held.append(route))
    open_tab(page, "options")
    page.locator("#security-folders-list").get_by_role("button", name="Supprimer définitivement").first.click()
    page.wait_for_selector("#security-folder-delete-dialog[open]")
    expect(page.locator("#security-folder-delete-password-field")).to_be_hidden()
    page.wait_for_function("() => window.activity.pending() > 0")
    held[0].continue_()
    expect(page.locator("#security-folder-delete-password-field")).to_be_visible()
    page.click("#security-folder-delete-cancel")


def test_a_failed_startup_backup_is_shown(page):
    def with_warning(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "backup_warning": "Sauvegarde non faite : essai"})

    expect(page.locator("#backup-warning")).to_be_hidden()
    page.route("**/security/status", with_warning)
    page.reload()
    expect(page.locator("#backup-warning")).to_have_text("Sauvegarde non faite : essai")
