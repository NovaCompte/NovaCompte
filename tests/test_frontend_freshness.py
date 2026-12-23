"""Static checks for the age of the accounts' data (Comptes column, Import card).

Like tests/test_frontend.py, these read the served files: they make sure the elements and the
wiring are present; the behaviour itself is checked in the browser.
"""

from fastapi.testclient import TestClient

from backend.main import app


def _page() -> str:
    return TestClient(app).get("/").text


def _js(name: str) -> str:
    return TestClient(app).get(f"/static/js/{name}").text


def test_api_and_ui_helpers_exist():
    assert 'request("/accounts/freshness")' in _js("api.js")
    ui = _js("ui.js")
    assert "function freshness(lastOperationDate)" in ui
    assert "function freshnessPill(entry, options = {})" in ui
    assert "FRESH_OK_DAYS = 7" in ui and "FRESH_WARN_DAYS = 30" in ui


def test_comptes_rows_show_the_age_column():
    source = _js("accounts.js")
    assert "window.api.listAccountFreshness()" in source
    assert 'accountsEl("span", "account-freshness")' in source
    assert "window.ui.freshnessPill(freshness, { colored: !account.is_closed })" in source
    assert '"Dernière opération"' in source


def test_import_tab_has_the_freshness_card_with_help():
    body = _page()
    card = body[body.index('id="import-freshness"'):]
    card = card[: card.index('id="money-import-card"')]
    assert 'data-help="guide-utilisateur#fraicheur-des-comptes"' in card
    assert 'id="import-freshness-tbody"' in card
    source = _js("imports.js")
    assert "function renderFreshnessCard(accounts, freshness)" in source
    # Reloaded when the tab is shown, after an import and after an undo.
    assert source.count("refreshFreshnessCard();") == 3
