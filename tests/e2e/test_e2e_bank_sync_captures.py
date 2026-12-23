"""Screenshots of the bank connection for the user guide (docs/guide-utilisateur.md, Connexion bancaire).

Run on purpose only: pytest tests/e2e/test_e2e_bank_sync_captures.py -m captures (without
-m captures it is skipped, see tests/e2e/conftest.py). It plays the real screens, end to end,
on the invented demo base against the simulated Enable Banking of tests/e2e/serve_offline.py
(invented application, banks, accounts, operations and logo; masked IBAN): in the Banques tab,
declare the application, connect a bank, paste the return address, link the current account,
connect a second bank without a logo, then fetch into the preview from the Import tab.
Each step writes one PNG to frontend/assets/aide/connexion-bancaire/, served at
/static/assets/aide/connexion-bancaire/. tests/test_help_images.py checks their size.

The bank's authorization page is never opened (window.open is stubbed): the return address the
bank would give is built from the state of the authorization link, as the user pastes it.
"""

from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from tests.e2e.conftest import open_tab

pytestmark = pytest.mark.captures

OUT = Path(__file__).resolve().parents[2] / "frontend" / "assets" / "aide" / "connexion-bancaire"
# Narrow enough for every element screenshot to stay under 1200 px (tests/test_help_images.py).
VIEWPORT = {"width": 1200, "height": 900}
APPLICATION_ID = "3f2b8c1e-5a7d-4e90-b6c4-0d1e2f3a4b5c"
LINKED_ACCOUNT = "Banque Azur - Courant Camille"
# Toasts and the activity label are fixed on top of the page and would land in some shots.
CLEAN_SHOTS = "#app-toast, #activity-label { visibility: hidden !important; }"


def _private_key_pem() -> bytes:
    """A throwaway RSA key in PEM, like the .pem Enable Banking downloads (the fake accepts any)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _shot(page, selector: str, name: str) -> None:
    """Screenshot of one element, mouse out of the way and focus kept (it shows where to type)."""
    page.mouse.move(0, 0)
    page.locator(selector).screenshot(path=str(OUT / name), animations="disabled")


def _shot_union(page, selectors: list[str], name: str) -> None:
    """Screenshot of the smallest page area holding every element (they may be taller than the window)."""
    box = page.evaluate(
        """(selectors) => {
            const rects = selectors.map((s) => document.querySelector(s).getBoundingClientRect());
            const left = Math.min(...rects.map((r) => r.left)), top = Math.min(...rects.map((r) => r.top));
            const right = Math.max(...rects.map((r) => r.right)), bottom = Math.max(...rects.map((r) => r.bottom));
            return {x: left + window.scrollX, y: top + window.scrollY, width: right - left, height: bottom - top};
        }""",
        selectors,
    )
    page.mouse.move(0, 0)
    page.screenshot(path=str(OUT / name), full_page=True, clip=box, animations="disabled")


def _discreet_mode_off(page, client) -> None:
    """Amounts must be readable in the guide: discreet mode off on the server and in the browser."""
    client.put("/settings/privacy", json={"value": "off"})
    client.put("/settings/privacy_on_unlock", json={"value": "off"})
    page.evaluate("localStorage.setItem('privacy', 'off')")
    page.reload()
    page.wait_for_selector("#app-main")
    assert page.evaluate("document.documentElement.dataset.privacy") != "on"


def _connect(page, bank: str) -> None:
    """Connect `bank` through the real screens: add tile, bank list, "Se connecter", pasted address, "Terminer"."""
    page.click("#bank-sync-connect")
    page.wait_for_function("document.querySelectorAll('#bank-sync-bank option').length > 1")
    page.select_option("#bank-sync-bank", bank)
    page.click("#bank-sync-start")
    page.wait_for_selector("#bank-sync-return:not([hidden])")
    page.fill("#bank-sync-returned-url", _returned_address(page))
    page.click("#bank-sync-complete")
    page.locator("#bank-sync-detail h2", has_text=bank).wait_for()


def _returned_address(page) -> str:
    """The address the bank would send the browser back to, built from the state of its link."""
    state = parse_qs(urlparse(page.get_attribute("#bank-sync-open-link", "href")).query)["state"][0]
    return f"https://localhost:8000/retour-banque?state={state}&code=4b1d7e9a-2c3f-4a5b-8d6e-7f8091a2b3c4"


def test_bank_connection_screenshots_for_the_guide(page, server):
    client = server["client"]
    OUT.mkdir(parents=True, exist_ok=True)
    page.set_viewport_size(VIEWPORT)
    _discreet_mode_off(page, client)
    page.add_style_tag(content=CLEAN_SHOTS)
    account_id = next(a["id"] for a in client.get("/accounts").json() if a["name"] == LINKED_ACCOUNT)
    try:
        # 1. Nothing configured: the application form, alone in the Banques tab.
        open_tab(page, "banques")
        page.wait_for_selector("#bank-sync-setup:not([hidden])")
        _shot(page, "#tab-banques .page-body", "banques-vide.png")

        # 2. Declared and verified: the add tile alone, the connect panel open, one bank chosen.
        page.fill("#bank-sync-app-id", APPLICATION_ID)
        page.set_input_files("#bank-sync-key-file", files=[{
            "name": f"{APPLICATION_ID}.pem", "mimeType": "application/x-pem-file", "buffer": _private_key_pem()}])
        page.click("#bank-sync-save")
        page.wait_for_selector("#bank-sync-ready:not([hidden])")
        assert "vérifiée" in page.inner_text("#bank-sync-check")
        page.click("#bank-sync-connect")
        page.wait_for_function("document.querySelectorAll('#bank-sync-bank option').length > 1")
        page.select_option("#bank-sync-bank", "Banque Azur")
        assert "90 jours" in page.inner_text("#bank-sync-bank-info")
        page.evaluate("document.activeElement.blur()")
        _shot(page, "#bank-sync-connections", "banques-configuree.png")

        # 3. The bank's page "opened": the field where its return address is pasted.
        page.evaluate("window.open = () => null")
        page.click("#bank-sync-start")
        page.wait_for_selector("#bank-sync-return:not([hidden])")
        page.fill("#bank-sync-returned-url", _returned_address(page))
        # Show the start of the address (https://localhost:8000/retour-banque?...), caret at the start.
        page.evaluate("(() => { const f = document.getElementById('bank-sync-returned-url');"
                      " f.setSelectionRange(0, 0); f.scrollLeft = 0; })()")
        _shot(page, "#bank-sync-connect-panel", "banques-adresse.png")

        # 4. Connected: its detail opens; the current account linked, the card left out with its warning.
        page.click("#bank-sync-complete")
        page.wait_for_selector("#bank-sync-detail .bank-sync-card-warning")
        page.select_option("select[aria-label='Compte NovaCompte alimenté par Compte courant']", str(account_id))
        page.wait_for_function("document.querySelector('#bank-sync-import-card').hidden === false")
        page.wait_for_selector("select[aria-label='Compte NovaCompte alimenté par Compte courant']:not([disabled])")
        page.evaluate("document.activeElement.blur()")
        assert "FR76...0143" in page.inner_text("#bank-sync-detail")
        _shot(page, "#bank-sync-detail", "banques-rattachement.png")

        # 5. A second bank, without a logo: two tiles, the first one (with its logo) open.
        _connect(page, "Crédit des Vallées")
        page.locator("#bank-sync-tiles .bank-tile", has_text="Banque Azur").click()
        page.locator("#bank-sync-detail h2", has_text="Banque Azur").wait_for()
        page.wait_for_function("document.querySelector('#bank-sync-tiles .bank-tile img')?.naturalWidth > 0")
        assert page.locator("#bank-sync-tiles .bank-tile-name-large", has_text="Crédit des Vallées").count() == 1
        page.evaluate("document.activeElement.blur()")
        _shot_union(page, ["#bank-sync-tiles-title", "#bank-sync-tiles", "#bank-sync-detail"], "banques-tuiles.png")

        # 6. The Import tab: one line per linked account.
        open_tab(page, "import")
        row = page.locator("#bank-sync-import-tbody tr", has_text="Compte courant")
        row.wait_for()
        assert LINKED_ACCOUNT in row.inner_text()
        _shot(page, "#bank-sync-import-card", "import-depuis-la-banque.png")

        # 7. "Récupérer": the usual preview, with the pending card payment left out and counted.
        row.get_by_role("button", name="Récupérer").click()
        page.locator("#import-preview-tbody tr", has_text="BOULANGERIE DU MARCHE").wait_for()
        assert "1 opération en attente" in page.inner_text("#import-date-notice-text")
        page.wait_for_selector("#bank-sync-import-card:not([aria-busy])")
        _shot_union(page, ["#import-result", "#import-preview-card"], "import-apercu.png")
        page.click("#import-cancel-button")
    finally:
        # The shared server goes back to "not configured" for the tests that follow.
        client.delete("/bank-sync/config")
