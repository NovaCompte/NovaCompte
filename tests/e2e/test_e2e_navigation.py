"""Every tab opens on the full demo base without error, with its help, its URL and on a phone."""

import pytest

from tests.e2e.conftest import PASSWORD, open_tab

TABS = ["summary", "comptes", "transactions", "etats", "placements", "bourse", "categories", "regles", "import", "options", "aide"]


@pytest.mark.parametrize("name", TABS)
def test_each_tab_opens_without_error(page, name):
    open_tab(page, name)
    panel = page.locator(f"#tab-{name}")
    assert panel.is_visible()
    assert page.url.endswith(f"#{name}")
    # Something is drawn: no tab stays blank on a full base.
    assert panel.inner_text().strip()


@pytest.mark.parametrize("name", TABS)
def test_each_tab_is_reached_by_its_url(page, name):
    page.goto(f"/#{name}")
    page.wait_for_selector(f"#tab-{name}.active")


def test_every_tab_help_button_opens_its_section(page):
    for name in [tab for tab in TABS if tab != "aide"]:
        open_tab(page, name)
        button = page.locator(f"#tab-{name} .help-link").first
        if not button.count():
            continue
        button.click()
        page.wait_for_selector("#help-content h1, #help-content h2, #help-content h3")
        assert page.locator("#help-content").inner_text().strip()
        page.keyboard.press("Escape")


def test_back_and_forward_follow_the_tabs(page):
    open_tab(page, "transactions")
    open_tab(page, "placements")
    page.go_back()
    page.wait_for_selector("#tab-transactions.active")
    page.go_forward()
    page.wait_for_selector("#tab-placements.active")


@pytest.mark.parametrize("name", ["summary", "transactions", "placements", "bourse", "comptes"])
def test_tabs_fit_a_phone_screen(page, name):
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(f"/#{name}")
    page.wait_for_selector(f"#tab-{name}.active")
    page.wait_for_timeout(300)
    # The page itself never scrolls sideways (wide tables scroll inside their own card).
    overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1


def test_lock_then_unlock_with_the_password(page, server):
    page.click("#lock-button")
    page.wait_for_selector("#lock-screen:not([hidden]) input[type=password]")
    page.fill("#lock-screen input[type=password]", PASSWORD)
    page.keyboard.press("Enter")
    page.wait_for_selector("#lock-screen", state="hidden")
    page.wait_for_load_state("load")  # unlocking reloads the page: a click before its scripts run is lost
    open_tab(page, "placements")
    # Locking ended every session: the API client of the next tests takes the new one.
    for cookie in page.context.cookies():
        server["cookies"][cookie["name"]] = cookie["value"]
        server["client"].cookies.set(cookie["name"], cookie["value"])


@pytest.mark.parametrize("allow_console_errors", [["401", "429"]])
def test_wrong_password_keeps_the_lock(page, server, allow_console_errors):
    page.click("#lock-button")
    page.wait_for_selector("#lock-screen:not([hidden]) input[type=password]")
    page.fill("#lock-screen input[type=password]", "pas le bon mot de passe")
    page.keyboard.press("Enter")
    page.wait_for_timeout(800)
    assert page.locator("#lock-screen").is_visible()
    assert page.locator("#lock-screen").inner_text().strip()  # a message says why
    # After a wrong password the next attempt waits (1 s, then 2, 4...): no guessing at full speed.
    page.wait_for_timeout(1500)
    page.fill("#lock-screen input[type=password]", PASSWORD)
    page.keyboard.press("Enter")
    page.wait_for_selector("#lock-screen", state="hidden")
    for cookie in page.context.cookies():
        server["cookies"][cookie["name"]] = cookie["value"]
        server["client"].cookies.set(cookie["name"], cookie["value"])
