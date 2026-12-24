"""Options > Accès MCP: test button, on/off switch, the other assistants' token, update check.

Claude Code is never connected nor removed for real (the routes are answered by the test): on a
computer where it is installed that would edit the user's configuration. The update check is
answered by the test too: no call leaves the computer.
"""

import json
from pathlib import Path

import pytest

from tests.e2e.conftest import open_tab

CLIENTS = ("claude_desktop", "claude_code", "other_assistant")


@pytest.fixture
def mcp(server):
    """No token before nor after, the access switch as found."""
    client = server["client"]

    def clear() -> None:
        """Delete the token of every client."""
        for name in CLIENTS:
            assert client.delete(f"/security/mcp-token/{name}").status_code == 204

    enabled = client.get("/mcp/info").json()["enabled"]
    clear()
    yield client
    clear()
    client.put("/settings/mcp_enabled", json={"value": "true" if enabled else "false"})


def _confirm(page, accept: bool = True) -> None:
    """Answer the confirmation box."""
    page.wait_for_selector("#app-dialog[open]")
    page.click("#app-dialog-confirm" if accept else "#app-dialog-cancel")
    page.wait_for_selector("#app-dialog", state="hidden")


def test_connection_test_says_why_it_fails_and_when_it_works(page, mcp, allow_console_errors):
    """No token, a good one, a stale one and access switched off each get their own sentence."""
    mcp.put("/settings/mcp_enabled", json={"value": "true"})
    open_tab(page, "options")
    result = page.locator("#mcp-test-result")
    page.click("#mcp-test-btn")
    result.filter(has_text="Aucun jeton").wait_for()

    page.click("#mcp-desktop-token-btn")
    page.locator("#mcp-desktop-token-value").wait_for()
    page.click("#mcp-test-btn")
    result.filter(has_text="Le serveur MCP répond sur").wait_for()
    page.locator("#mcp-usage", has_text="le bouton Tester de cette page").wait_for()

    page.fill("#mcp-test-token", "un-jeton-perime")
    page.click("#mcp-test-btn")
    result.filter(has_text="refuse l'accès").wait_for()
    assert "régénéré depuis" in result.inner_text()
    page.locator("#mcp-usage", has_text="Dernier refus").wait_for()

    page.click("#mcp-toggle")
    page.locator("#mcp-status", has_text="Désactivé").wait_for()
    assert mcp.get("/mcp/info").json()["enabled"] is False
    page.click("#mcp-test-btn")
    result.filter(has_text="désactivé").wait_for()


def test_other_assistant_token_formats_and_deletion(page, mcp):
    """Every format carries the token just created; deleting it asks first and removes it from the text."""
    chromium = page.context.browser.browser_type.name == "chromium"  # WebKit has no permission to write
    page.context.grant_permissions(["clipboard-read", "clipboard-write"] if chromium else ["clipboard-read"])
    open_tab(page, "options")
    delete = page.locator("#mcp-other-token-delete")
    assert not delete.is_visible()
    page.click("#mcp-other-token-btn")
    page.locator("#mcp-other-token-value").wait_for()
    token = page.inner_text("#mcp-other-token-value").strip()
    config = page.locator("#mcp-other-config")
    assert "mcpServers" in config.inner_text() and token in config.inner_text()

    page.check("input[name=mcp-other-format][value=vscode]")
    assert '"servers"' in config.inner_text() and token in config.inner_text()
    page.click("#mcp-other-copy")
    page.locator("#app-toast.show", has_text="Copié").wait_for()  # the message of the creation may still show
    copied = json.loads(page.evaluate("navigator.clipboard.readText()"))
    assert copied["servers"]["newmoney"]["headers"]["Authorization"] == f"Bearer {token}"
    page.check("input[name=mcp-other-format][value=manual]")
    assert f"Bearer {token}" in config.inner_text()

    delete.click()
    _confirm(page, accept=False)
    assert mcp.get("/mcp/info").json()["tokens"]["other_assistant"] is True
    delete.click()
    _confirm(page)
    page.locator("#app-toast", has_text="supprimé").wait_for()
    assert mcp.get("/mcp/info").json()["tokens"]["other_assistant"] is False
    assert token not in config.inner_text()
    assert not delete.is_visible()


def test_project_file_download_carries_the_claude_code_token(page, mcp):
    """The downloaded .mcp.json holds the token; a token not shown cannot be copied."""
    open_tab(page, "options")
    page.click("#mcp-advanced > summary")
    page.click("#mcp-cc-token-btn")
    page.locator("#mcp-cc-token-value").wait_for()
    token = page.inner_text("#mcp-cc-token-value").strip()
    with page.expect_download() as download:
        page.click("#mcp-json-download")
    written = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    assert written["mcpServers"]["newmoney"]["headers"]["Authorization"] == f"Bearer {token}"
    # The extension's copy button has nothing to copy for a token that was not just created.
    page.click("#mcp-extension-token-copy")
    page.locator("#app-toast.err", has_text="régénérez-le").wait_for()


def test_removing_claude_code_asks_first_and_reports_a_half_success(page, mcp):
    """Cancelling calls nothing; an entry the CLI could not remove is said."""
    def with_cli(route):
        """Answer /mcp/info as on a computer with Claude Code connected."""
        response = route.fetch()
        body = response.json()
        body["claude_cli"] = True
        body["tokens"]["claude_code"] = True
        route.fulfill(response=response, json=body)

    calls = []

    def disconnect(route):
        """Stand for the CLI failing to remove the entry."""
        calls.append(route.request.url)
        route.fulfill(json={"removed": False, "detail": "commande refusée"})

    page.route("**/mcp/info", with_cli)
    page.route("**/mcp/claude-code/disconnect", disconnect)
    open_tab(page, "options")
    page.click("#mcp-advanced > summary")
    remove = page.locator("#mcp-cc-remove")
    remove.click()
    _confirm(page, accept=False)
    assert calls == []
    remove.click()
    _confirm(page)
    page.locator("#mcp-cc-hint.err", has_text="commande refusée").wait_for()
    assert len(calls) == 1
    assert not remove.is_visible()


def test_update_check_reports_each_answer(page, allow_console_errors):
    """A newer release, the latest one, none published and a failure."""
    allow_console_errors.append("status of 503")
    answers = [
        {"json": {"current": "1.0.0", "latest": "9.9.9", "newer": True, "url": "https://github.com/x/y/releases/9"}},
        {"json": {"current": "1.0.0", "latest": "1.0.0", "newer": False, "url": None}},
        {"json": {"current": "1.0.0", "latest": None, "newer": False, "url": None}},
        {"status": 404, "json": {"detail": "GitHub ne répond pas."}},
    ]
    page.route("**/updates/check", lambda route: route.fulfill(**answers.pop(0)))
    open_tab(page, "options")
    button, result = page.locator("#update-check-btn"), page.locator("#update-check-result")
    button.click()
    result.filter(has_text="La version 9.9.9 est disponible").wait_for()
    assert result.locator("a").get_attribute("href") == "https://github.com/x/y/releases/9"
    for expected in ("Vous avez la dernière version (1.0.0)", "Aucune version publiée", "GitHub ne répond pas."):
        button.click()
        result.filter(has_text=expected).wait_for()
