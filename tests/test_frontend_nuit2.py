"""Static checks for the interface changes of the night batch of 2026-11-19.

Like tests/test_frontend_backlog.py, these read the served files: they make sure the
elements and the wiring are present, the behaviour itself is checked in the browser.
"""

from fastapi.testclient import TestClient

from backend.main import app


def _page() -> str:
    return TestClient(app).get("/").text


def _js(name: str) -> str:
    return TestClient(app).get(f"/static/js/{name}").text


def _css() -> str:
    return TestClient(app).get("/static/css/style.css").text


def test_etat_and_networth_tables_keep_a_horizontal_scrollbar_on_screen():
    ui = _js("ui.js")
    assert "function stickyHScroll(box)" in ui and "stickyHScroll," in ui
    reports = _js("reports.js")
    assert 'window.ui.stickyHScroll(pivotEl("pivot-table").closest(".pivot-scroll"))' in reports
    assert 'window.ui.stickyHScroll(pivotEl("networth-table").closest(".pivot-scroll"))' in reports
    css = _css()
    proxy = css[css.index(".hscroll-proxy {"):]
    proxy = proxy[:proxy.index("}")]
    assert "position: sticky" in proxy and "bottom: 0" in proxy


def test_combo_list_shows_inside_an_open_dialog():
    """A modal dialog is in the top layer: the list must be moved into it to be seen."""
    source = _js("combo.js")
    assert 'input.closest("dialog[open]") ?? document.body' in source
