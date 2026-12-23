"""Static checks for the discreet mode (eye button that blurs every amount).

Like tests/test_frontend_display_order.py, these read the served files: they make sure the
buttons, the wiring and the blur rules are present; the rendering is checked in the browser.
"""

from fastapi.testclient import TestClient

from backend.main import app


def _get(path: str) -> str:
    return TestClient(app).get(path).text


def test_summary_and_sidebar_have_an_eye_button():
    page = _get("/")
    assert 'id="summary-privacy-toggle"' in page and 'id="privacy-toggle-button"' in page
    assert page.count('class="icon-btn ghost privacy-toggle"') == 1
    assert 'symbol id="eye-off"' in _get("/static/assets/icons.svg")


def test_discreet_mode_applies_before_first_paint():
    page = _get("/")
    # A script loaded in <head>, neither deferred nor async, sets the attribute: amounts never flash at start-up.
    head = page.split("</head>")[0]
    assert '<script src="/static/js/boot.js"></script>' in head
    boot = _get("/static/js/boot.js")
    assert 'root.setAttribute("data-privacy", localStorage.getItem("privacy") === "on" ? "on" : "off");' in boot


def test_discreet_mode_is_saved_and_wired():
    source = _get("/static/js/theme.js")
    assert "function applyPrivacy(on)" in source
    assert 'window.api.setSetting("privacy", next ? "on" : "off")' in source
    assert 'window.api.getSetting("privacy")' in source
    assert 'document.addEventListener("DOMContentLoaded", initPrivacy);' in source


def test_discreet_mode_on_unlock_option():
    page = _get("/")
    assert 'id="privacy-unlock-select"' in page
    assert '<option value="on">Toujours masqués (mode discret)</option>' in page
    theme = _get("/static/js/theme.js")
    assert 'window.api.setSetting("privacy_on_unlock", select.value)' in theme
    assert 'document.addEventListener("DOMContentLoaded", initPrivacyOnUnlock);' in theme
    lock = _get("/static/js/lock.js")
    assert 'call("/settings/privacy_on_unlock", { method: "GET" })' in lock
    assert 'localStorage.setItem("privacy", "on");' in lock
    # Unlock and recovery both apply it before the reload.
    assert lock.count("await hideAmountsIfAsked();") == 2


def test_css_blurs_amounts_in_discreet_mode():
    css = _get("/static/css/style.css")
    assert ':root[data-privacy="on"] :is(' in css
    for selector in ("td.amount", ".account-balance", ".tile-value", ".kpi-value", ".main canvas"):
        assert selector in css.split(':root[data-privacy="on"] :is(')[1].split(")")[0]


def test_amount_cells_carry_the_amount_class():
    assert '"amount negative" : "amount"' in _get("/static/js/summary.js")
    assert 'cell(formatMoney(item.total), "num amount")' in _get("/static/js/payees.js")
    assert '"hint kpi-compare"' in _get("/static/js/charts.js")
    assert "dash-note-amounts" in _get("/static/js/dashboard.js")
