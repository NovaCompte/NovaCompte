"""The Etats net worth view and the Summary show the same net worth (C-260)."""

import re
from datetime import date

from tests.e2e.conftest import open_tab, settled


def _amount(text: str) -> float:
    """Number of a displayed French amount ("1 234,50 €" -> 1234.5)."""
    return float(re.sub(r"[^0-9,\-]", "", text.replace("\u2212", "-")).replace(",", "."))


def _last_total(page) -> float:
    """Total of the last row of the net worth table."""
    return _amount(page.locator("#networth-table tbody tr").last.locator("td.amount").last.inner_text())


def test_networth_view_matches_the_summary_until_tracked_accounts_are_included(page, server, tmp_path):
    created = server["client"].post("/accounts", json={
        "name": "E2E commun", "type": "courant", "opening_date": "2024-01-01", "opening_balance": 5000,
        "tracked_separately": True})
    assert created.status_code in (200, 201), created.text
    try:
        summary = server["client"].get("/summary").json()["total_net_worth"]
        open_tab(page, "etats")
        with page.expect_response(lambda r: "/reports/net-worth" in r.url):
            page.click("#etats-view-networth")
        page.wait_for_selector("#networth-table tbody td.amount")
        assert abs(_last_total(page) - summary) < 0.011
        before = page.locator("#networth-table tbody tr").last.locator("td.amount").last.text_content()
        page.check("#networth-include-tracked")
        page.wait_for_function(
            "before => [...document.querySelectorAll('#networth-table tbody tr:last-child td.amount')].pop().textContent !== before",
            arg=before)
        assert abs(_last_total(page) - summary - 5000) < 0.011
        page.screenshot(path=str(tmp_path / "patrimoine.png"))
    finally:
        server["client"].delete(f"/accounts/{created.json()['id']}")


def test_the_networth_view_is_read_again_after_the_data_changed(page, server):
    """It was read once: after an import it kept the old total until a reload of the page."""
    client = server["client"]
    account = client.post("/accounts", json={"name": "E2E ajout", "type": "courant", "opening_date": "2024-01-01"}).json()
    try:
        open_tab(page, "etats")
        page.click("#etats-view-networth")
        page.wait_for_selector("#networth-table tbody td.amount")
        before = _last_total(page)
        open_tab(page, "comptes")
        created = client.post("/transactions", json={"account_id": account["id"], "date": date.today().isoformat(),
                                                     "amount": 1234, "payee": "E2E virement"})
        assert created.status_code in (200, 201), created.text
        open_tab(page, "etats")
        settled(page)
        assert abs(_last_total(page) - before - 1234) < 0.011
    finally:
        for row in client.get(f"/accounts/{account['id']}/transactions").json():
            client.delete(f"/transactions/{row['id']}")
        client.delete(f"/accounts/{account['id']}")
