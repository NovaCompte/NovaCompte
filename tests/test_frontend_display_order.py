"""Static checks for the Import "Masquer les doublons" toggle and the ledger display order.

Like tests/test_frontend_nuit2.py, these read the served files: they make sure the elements
and the wiring are present, the behaviour itself is checked in the browser.
"""

from fastapi.testclient import TestClient

from backend.main import app


def _page() -> str:
    return TestClient(app).get("/").text


def _js(name: str) -> str:
    return TestClient(app).get(f"/static/js/{name}").text


def test_import_preview_can_hide_exact_duplicates():
    page = _page()
    assert 'id="import-hide-duplicates"' in page and "Masquer les doublons" in page
    source = _js("imports.js")
    assert 'row.classList.add("exact-duplicate")' in source
    assert "function applyHideDuplicates(hide)" in source
    assert 'IMPORT_HIDE_DUPLICATES_KEY = "nm.import.hideDuplicates"' in source


def test_options_offer_the_ledger_display_order():
    page = _page()
    assert 'id="transactions-order-select"' in page
    assert 'value="newest-first"' in page and 'value="oldest-first"' in page


def test_oldest_first_order_opens_on_the_last_page():
    source = _js("transactions.js")
    assert 'TRANSACTIONS_ORDER_SETTING = "ui.transactions_order"' in source
    assert "function startPage()" in source and "return chronological ? LAST_PAGE : 0;" in source
    # Every reset of the page goes through startPage, so the chosen order applies everywhere.
    # Only the declaration and the LAST_PAGE resolution set page 0 directly.
    assert source.count("currentPage = 0;") == 2
    assert source.count("currentPage = startPage();") >= 10
    assert "const wantLast = currentPage === LAST_PAGE;" in source
    assert 'scroll.scrollTop = where === "end" ? scroll.scrollHeight : 0;' in source


def test_last_row_is_shown_even_when_drawn_while_hidden():
    """A change of order in Options redraws the hidden list: the scroll waits for the next showing."""
    source = _js("transactions.js")
    assert "function scrollTransactionsTo(where)" in source
    assert "if (scroll.clientHeight === 0) {" in source and "pendingScroll = where;" in source
    # At a later showing of the page, before the accounts and categories are reloaded (C-199).
    assert "if (pendingScroll) {" in source and "scrollTransactionsTo(pendingScroll);" in source


def test_a_draw_from_the_start_page_shows_the_first_or_last_row():
    """Newest-first opens on the first row, oldest-first on the last, whatever the old scroll."""
    source = _js("transactions.js")
    assert "startDrawPending = true;" in source
    assert 'scrollTransactionsTo(wantLast ? "end" : "start");' in source


def test_page_size_read_from_the_base_redraws_the_list():
    """The base copy arrives after the first draw (empty localStorage on another port)."""
    source = _js("transactions.js")
    block = source.split("loadPreference(TRANSACTIONS_PAGE_SIZE_SETTING")[1].split("});")[0]
    assert "currentPage = startPage();" in block and "renderTransactionsTable();" in block
