"""Tests of the server-mode parts of the interface (static files read through TestClient)."""

import re

import pytest
from fastapi.testclient import TestClient

from backend.main import app

HOST = "money.exemple.fr"


@pytest.fixture
def server_env(tmp_path, monkeypatch):
    """Server mode with one declared host name and no trusted proxy."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")


@pytest.fixture
def client() -> TestClient:
    """A browser-like client."""
    return TestClient(app)


def test_health_reports_server_mode(server_env):
    """/health says server_mode true in server mode."""
    client = TestClient(app, base_url=f"http://{HOST}")
    assert client.get("/health").json()["server_mode"] is True


def test_health_reports_exe_mode(client):
    """/health says server_mode false for the executable."""
    assert client.get("/health").json()["server_mode"] is False


def test_exe_only_elements_are_marked(client):
    """The PC-only elements carry the exe-only class."""
    html = client.get("/").text
    for element_id in (
        "security-datadir-card",
        "mcp-extension-open",
        "mcp-extension-path",
        "mcp-cc-connect",
        "mcp-cc-remove",
    ):
        assert re.search(
            rf'id="{element_id}"[^>]*class="[^"]*exe-only|class="[^"]*exe-only[^"]*"[^>]*id="{element_id}"', html
        ), element_id


def test_css_hides_exe_only_in_server_mode(client):
    """The style sheet hides exe-only elements under the server-mode class."""
    assert ".server-mode .exe-only" in client.get("/static/css/style.css").text


def test_page_sets_server_mode_class_from_health(client):
    """api.js sets the server-mode class from /health."""
    js = client.get("/static/js/api.js").text
    assert "server_mode" in js and "server-mode" in js


def test_wizard_sends_setup_token(client):
    """The wizard knows the setup token header and the status flag."""
    js = client.get("/static/js/lock.js").text
    assert "X-Setup-Token" in js and "setup_token_required" in js


def _intro_source(js: str) -> str:
    """Return the source of renderWizardIntro, up to the next wizard step."""
    start = js.index("function renderWizardIntro(")
    return js[start : js.index("function renderWizardPassword(", start)]


def test_every_intro_exit_captures_the_setup_token(client):
    """Commencer, restore and import all store the typed token before leaving the intro screen."""
    intro = _intro_source(client.get("/static/js/lock.js").text)
    assert "function captureSetupToken()" in intro
    assert "Saisissez le jeton d'installation" in intro
    for target in ("renderWizardPassword()", "renderRestoreExport()", "renderImport()"):
        assert re.search(rf"if \(captureSetupToken\(\)\) \{{\s*{re.escape(target)}", intro), target
    assert "() => renderRestoreExport()" not in intro and "() => renderImport()" not in intro


def test_first_run_calls_send_the_setup_headers(client):
    """The setup, import-existing and restore-export calls all carry the setup token headers."""
    js = client.get("/static/js/lock.js").text
    assert js.count("headers: setupHeaders()") >= 3
    for path in ("/security/setup", "/security/import-existing", "/security/restore-export"):
        call = js[js.index(f'call("{path}"') :][:200]
        assert "headers: setupHeaders()" in call, path


def test_claude_code_automatic_steps_are_exe_only(client):
    """The automatic Claude Code connection heading, steps and buttons are hidden on a server."""
    html = client.get("/").text
    assert '<h3 class="exe-only">Connexion automatique</h3>' in html
    assert re.search(r'class="mcp-steps exe-only" id="mcp-cc-auto-steps"', html)
    assert re.search(r'<div class="mcp-actions exe-only">\s*<button[^>]*id="mcp-cc-connect"', html)


def test_desktop_extension_step_names_the_file(client):
    """The Claude Desktop step names newmoney.mcpb instead of pointing at the hidden previous step."""
    html = client.get("/").text
    assert "et choisir ce fichier" not in html
    assert "Remettre le fichier <code>newmoney.mcpb</code> à Claude Desktop" in html


def test_lock_screen_has_server_screens_for_convert_and_missing_folder(client):
    """In server mode the convert state and a missing volume get their own messages, without folder choice."""
    js = client.get("/static/js/lock.js").text
    assert "function renderServerConvert()" in js
    assert re.search(r'case "convert":\s*if \(info\.server_mode === true\) \{\s*renderServerConvert\(\);', js)
    missing = js[js.index("function renderDataDirMissing(") :]
    missing = missing[: missing.index("if (!info.data_dir)")]
    assert "info.server_mode === true" in missing and "NEWMONEY_DATA_DIR" in missing
    assert "Choisir un autre dossier" not in missing
