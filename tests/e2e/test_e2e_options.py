"""Options tab, Claude connection (C-183): Claude Desktop first, Claude Code in a closed advanced block.

"Connecter Claude Code" is never clicked here: on a computer where Claude Code is installed, it
would really edit the user's Claude Code configuration.
"""

from playwright.sync_api import expect

from tests.e2e.conftest import _unlock_if_locked, open_tab, settled, toast


def confirm_if_asked(page):
    """Accept the confirmation dialog when one opens (a token that already exists is regenerated)."""
    page.wait_for_timeout(300)
    if page.locator("#app-dialog[open]").count():
        page.click("#app-dialog-confirm")


def test_claude_code_block_is_closed_and_tokens_are_separate(page):
    open_tab(page, "options")
    advanced = page.locator("#mcp-advanced")
    assert advanced.get_attribute("open") is None
    assert not page.locator("#mcp-cc-token-btn").is_visible()

    page.click("#mcp-desktop-token-btn")
    confirm_if_asked(page)
    assert "Jeton Claude Desktop créé" in toast(page)
    desktop_token = page.inner_text("#mcp-desktop-token-value").strip()
    assert desktop_token
    expect(page.locator("#mcp-desktop-token-btn")).to_have_text("Régénérer le jeton Claude Desktop")

    page.click("#mcp-advanced > summary")
    assert page.locator("#mcp-cc-token-btn").is_visible()
    # The Claude Code command does not carry the Claude Desktop token.
    command = page.inner_text("#mcp-cc-command")
    assert desktop_token not in command
    assert "<votre-jeton>" in command
    assert page.inner_text("#mcp-cc-token-btn") == "Créer le jeton Claude Code"


def test_connect_success_clears_a_token_created_before(page):
    """After "Connecter Claude Code", the command shown must not keep a token that was just revoked.

    The connect route is answered by the test (page.route): the real Claude Code CLI never runs.
    """
    import json

    def info_with_cli(route):
        response = route.fetch()
        body = response.json()
        body["claude_cli"] = True
        route.fulfill(response=response, body=json.dumps(body))

    page.route("**/mcp/info", info_with_cli)
    page.route("**/mcp/claude-code/connect", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"connected": True, "token": "jeton-b-de-la-connexion", "detail": "Added"})))
    open_tab(page, "options")
    page.click("#mcp-advanced > summary")
    page.click("#mcp-cc-token-btn")
    confirm_if_asked(page)
    toast(page)
    token_a = page.inner_text("#mcp-cc-token-value").strip()
    assert token_a in page.inner_text("#mcp-cc-command")

    settled(page)  # the state read again after the token moves the button: a click during it misses
    page.click("#mcp-cc-connect")
    page.click("#app-dialog-confirm")
    page.wait_for_selector("#mcp-cc-hint.ok")

    assert token_a not in page.inner_text("#mcp-cc-command")
    assert token_a not in page.inner_text("#mcp-json-content")
    assert "jeton-b-de-la-connexion" not in page.inner_text("#mcp-cc-command")


def test_discreet_mode_comes_back_on_after_unlock_when_asked(page, server):
    """Options > Affichage "Toujours masques": amounts shown before locking are blurred after the unlock."""
    open_tab(page, "options")
    page.select_option("#privacy-unlock-select", "on")
    page.wait_for_timeout(300)
    if page.evaluate("document.documentElement.dataset.privacy") == "on":
        page.click("#privacy-toggle-button")
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.dataset.privacy") == "off"
    try:
        with page.expect_navigation():
            page.click("#security-lock-now")
        _unlock_if_locked(page, server)
        page.wait_for_selector("#app-main")
        assert page.evaluate("document.documentElement.dataset.privacy") == "on"
        assert page.evaluate("localStorage.getItem('privacy')") == "on"
        open_tab(page, "options")
        assert page.input_value("#privacy-unlock-select") == "on"
    finally:
        # Leave the defaults for the other tests: option off, amounts shown.
        server["client"].put("/settings/privacy_on_unlock", json={"value": "off"})
        server["client"].put("/settings/privacy", json={"value": "off"})
        page.evaluate("localStorage.setItem('privacy', 'off')")
