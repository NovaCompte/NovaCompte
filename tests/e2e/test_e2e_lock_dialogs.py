"""The lock screen against an open modal dialog, in a real browser.

A dialog opened with showModal() sits in the browser's top layer: above the lock screen, which it
also makes inert. Only a browser shows that, so this is checked end to end. The server is left
unlocked (it is shared by the other tests): the page is told to lock as api.js would.
"""

from tests.e2e.conftest import open_tab


def test_locking_closes_the_open_dialog_and_leaves_the_password_field_usable(page):
    open_tab(page, "comptes")
    page.evaluate(
        "() => { window.__answer = 'pending';"
        " window.ui.confirm({ title: 'Supprimer le compte ?', message: 'Compte Joint 1 234,56' })"
        ".then((ok) => { window.__answer = ok; }); }"
    )
    page.wait_for_selector("#app-dialog[open]")

    page.evaluate("() => window.lock.show({ status: 'locked', idle_minutes: null })")

    page.wait_for_selector("#lock-screen input[type=password]")
    assert page.locator("dialog[open]").count() == 0
    # A real click and real typing: both fail while a modal dialog makes the screen inert.
    page.locator("#lock-screen input[type=password]").click(timeout=3000)
    page.keyboard.type("abc")
    assert page.locator("#lock-screen input[type=password]").input_value() == "abc"
    # Closing is a refusal: nothing was confirmed on the user's behalf.
    page.wait_for_function("() => window.__answer === false", timeout=3000)
