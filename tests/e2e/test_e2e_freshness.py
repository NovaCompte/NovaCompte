"""Age of the accounts' data in a real browser: the Import card and the Comptes column."""

import os
from datetime import date, timedelta
from pathlib import Path

from tests.e2e.conftest import open_tab, settled


def _ofx(last_day: date, fitid: str) -> str:
    """Smallest OFX statement with one operation on last_day."""
    posted = last_day.strftime("%Y%m%d")
    return (
        "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\nCHARSET:1252\n"
        "COMPRESSION:NONE\nOLDFILEUID:NONE\nNEWFILEUID:NONE\n\n"
        "<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>EUR<BANKTRANLIST>"
        f"<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>{posted}<TRNAMT>-10.00<FITID>{fitid}<NAME>E2E FRAICHEUR {fitid}</STMTTRN>"
        "</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n"
    )


def _import(page, account_id: int, path: Path) -> None:
    open_tab(page, "import")
    page.select_option("#import-account-select", str(account_id))
    page.set_input_files("#import-file-input", str(path))
    page.click("#import-analyze-button")
    page.wait_for_selector("#import-preview-tbody tr")
    page.click("#import-commit-button")
    page.wait_for_selector("#import-result .notice.ok")


def _shot(page, name: str) -> None:
    """Screenshot for a human check when NEWMONEY_E2E_SHOTS names a folder."""
    folder = os.environ.get("NEWMONEY_E2E_SHOTS")
    if folder:
        page.screenshot(path=str(Path(folder) / f"{name}.png"), full_page=False)


def test_import_card_and_comptes_column_show_the_age(page, server, tmp_path):
    client = server["client"]
    today = date.today()
    accounts = {}
    for name in ("E2E Frais", "E2E Ancien"):
        accounts[name] = client.post("/accounts", json={
            "name": name, "type": "courant", "currency": "EUR", "opening_balance": 0.0, "opening_date": "2025-01-01",
        }).json()
    recent = tmp_path / "recent.ofx"
    recent.write_text(_ofx(today - timedelta(days=3), "F1"), encoding="utf-8")
    old = tmp_path / "old.ofx"
    old.write_text(_ofx(today - timedelta(days=45), "F2"), encoding="utf-8")
    page.reload()
    page.wait_for_selector("#app-main")

    _import(page, accounts["E2E Frais"]["id"], recent)
    _import(page, accounts["E2E Ancien"]["id"], old)

    card = page.locator("#import-freshness")
    card.wait_for(state="visible")
    settled(page)  # the card of the first import is on screen until the second redraws it
    names = card.locator("tbody tr td:first-child").all_inner_texts()
    assert names.index("E2E Ancien") < names.index("E2E Frais")
    old_row = card.locator("tbody tr", has_text="E2E Ancien")
    assert "err" in old_row.locator(".freshness-pill").get_attribute("class")
    assert old_row.locator(".freshness-pill").inner_text() == "il y a 45 j"
    recent_row = card.locator("tbody tr", has_text="E2E Frais")
    assert "ok" in recent_row.locator(".freshness-pill").get_attribute("class")
    assert recent_row.locator(".freshness-pill").inner_text() == "il y a 3 j"
    card.scroll_into_view_if_needed()
    _shot(page, "import-fraicheur")

    # A click on the name picks the account for the next import.
    recent_row.locator("button").click()
    assert page.input_value("#import-account-select") == str(accounts["E2E Frais"]["id"])

    open_tab(page, "comptes")
    row = page.locator("#comptes-list .account-row", has_text="E2E Ancien")
    row.wait_for()
    pill = row.locator(".account-freshness .freshness-pill")
    assert pill.inner_text() == "il y a 45 j"
    assert "err" in pill.get_attribute("class")
    assert "Dernier import le" in pill.get_attribute("title")
    # Accounts of the demo base were never imported: their pill stays grey.
    grey = page.locator("#comptes-list .account-row .freshness-pill:not(.ok):not(.warn):not(.err)")
    assert grey.count() > 0
    assert page.locator("#comptes-list .account-column-freshness").inner_text() == "Dernière opération"
    row.scroll_into_view_if_needed()
    _shot(page, "comptes-fraicheur")
