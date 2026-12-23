"""Static checks for the Bourse tab: navigation, panel, help, script and period handling.

Like tests/test_frontend_privacy.py, these read the served files; the rendering itself is
checked in the browser.
"""

from fastapi.testclient import TestClient

from backend.main import app


def _get(path: str) -> str:
    return TestClient(app).get(path).text


def test_nav_has_bourse_button():
    assert 'data-tab="tab-bourse"' in _get("/")


def test_bourse_panel_and_help():
    page = _get("/")
    assert 'id="tab-bourse"' in page
    assert 'data-help="guide-utilisateur#onglet-bourse"' in page


def test_market_script_loaded():
    assert '/static/js/market.js' in _get("/")
    assert TestClient(app).get("/static/js/market.js").status_code == 200


def test_periods_listed():
    source = _get("/static/js/market.js")
    for period in ("1J", "1S", "1M", "6M", "1A", "5A", "Max"):
        assert f'"{period}"' in source


def test_period_storage_key():
    assert '"newmoney.market.period"' in _get("/static/js/market.js")


def test_api_functions_exposed():
    source = _get("/static/js/api.js")
    for name in ("listWatchlist", "addWatchlistItem", "removeWatchlistItem", "reorderWatchlist",
                 "searchMarket", "getMarketChart"):
        assert f"async function {name}(" in source
        exported = source.split("window.api = {")[1].split("}")[0]
        assert name in [entry.strip().rstrip(",") for entry in exported.splitlines()]


def test_discreet_mode_leaves_quotes_readable():
    """The discreet mode blurs every .main canvas; quotes are public, so the Bourse tab opts out."""
    css = _get("/static/css/style.css")
    assert ':root[data-privacy="on"] #tab-bourse canvas' in css
    override = css.split(':root[data-privacy="on"] #tab-bourse canvas')[1].split("}")[0]
    assert "filter: none" in override
    source = _get("/static/js/market.js")
    assert "amount" not in source.replace("ui.amount", "")


def test_search_suggestions_survive_keyboard_focus():
    """ArrowDown moves focus onto a suggestion: hiding on the input's blur dropped it before Enter.

    The list must close only when focus leaves the whole search block (checked in the browser:
    type, ArrowDown, Enter adds the security).
    """
    source = _get("/static/js/market.js")
    assert 'addEventListener("blur"' not in source
    assert 'addEventListener("focusout"' in source
    assert "event.currentTarget.contains(event.relatedTarget)" in source
