"""Screenshots of the real application for the showcase page, in French (site/) and in English (site/en/).

Run on purpose only: pytest tests/e2e/test_e2e_vitrine_captures.py -m captures (without
-m captures it is skipped, see tests/e2e/conftest.py). It opens the main tabs on the invented
demo base of tests/e2e (scripts/make_demo.py plus the securities of tests/e2e/seed.py) and writes
one PNG per tab to the captures/ folder of each page, plus the import preview: a copy of the one of the user guide
in French, an invented CSV statement in English. Rerun it after a visible change so the page never shows an
older version of the application. tests/test_site.py checks that every image the page cites exists.
"""

import shutil
from pathlib import Path

import pytest

from tests.e2e.conftest import open_tab

pytestmark = pytest.mark.captures

ROOT = Path(__file__).resolve().parents[2]
OUT = {"fr": ROOT / "site" / "captures", "en": ROOT / "site" / "en" / "captures"}
# The import preview of the bank connection guide, made by test_e2e_bank_sync_captures.py: copied,
# since GitHub Pages serves site/ alone and cannot reach frontend/.
IMPORT_PREVIEW = ROOT / "frontend" / "assets" / "aide" / "connexion-bancaire" / "import-apercu.png"
# A common laptop size: wide enough to show the tables whole, small enough to stay readable
# once the page shrinks the image to its column.
VIEWPORT = {"width": 1440, "height": 900}
# Toasts, the activity label and the update banner are transient and would land in some shots.
CLEAN_SHOTS = "#app-toast, #activity-label { visibility: hidden !important; }"
# (tab, file name, element to click first or None, height of the shot): one shot per feature
# block of the page. The height cuts the empty bottom of a short screen.
SHOTS = [
    ("summary", "tableau-de-bord.png", None, 900),
    ("transactions", "operations.png", None, 900),
    ("etats", "patrimoine.png", "#etats-view-networth", 900),
    ("etats", "etats.png", "#etats-view-pivot", 900),
    ("abonnements", "abonnements.png", "#subscriptions-followed tr:has-text('Energies Sud')", 900),
    ("placements", "placements.png", None, 440),
    ("credits", "credit.png", "#tab-credits >> text=Prêt immobilier Banque Azur", 900),
    ("regles", "regles.png", None, 450),
]

# Shops of the demo base that the search proposes and that nobody would follow.
SHOPS = ("Mode et Compagnie", "Boutique Jouet", "Galerie Arts", "Creche Petits Pas")

# Payees of the demo base, so that a category is suggested for each line.
STATEMENT = """Date;Description;Amount
28/12/2026;FIBRA BOX;-34,99
28/12/2026;CLUB SPORTIF ARENA;-32,00
27/12/2026;ENERGIES SUD;-98,40
27/12/2026;MODE ET COMPAGNIE;-61,50
24/12/2026;OPERATEUR MOBILE;-19,99
23/12/2026;EAUX VALLEE;-121,30
"""


def _discreet_mode_off(page, client) -> None:
    """Amounts must be readable on the page: discreet mode off on the server and in the browser."""
    client.put("/settings/privacy", json={"value": "off"})
    client.put("/settings/privacy_on_unlock", json={"value": "off"})
    page.evaluate("localStorage.setItem('privacy', 'off')")
    page.reload()
    page.wait_for_selector("#app-main")
    assert page.evaluate("document.documentElement.dataset.privacy") != "on"


def _follow_payments(client) -> None:
    """Follow the regular payments, shops aside: the page shows a tab in use, with a price and its curve."""
    proposals = [item for item in client.get("/subscriptions").json()["proposals"] if item["name"] not in SHOPS]
    decisions = [{"status": "active", **{key: item[key] for key in ("key", "amount", "rhythm", "kind")}} for item in proposals]
    assert client.post("/subscriptions", json={"decisions": decisions}).status_code == 200


def _forget_payments(client) -> None:
    """Take the decisions back: the demo base is shared with the other tests."""
    data = client.get("/subscriptions").json()
    for item in (*data["items"], *data["ended"], *data["dismissed"]):
        client.delete(f"/subscriptions/{item['id']}")


def _review(page, client, out: Path) -> None:
    """The top of the review of the current year: the sheet alone, down to where the money kept went."""
    client.put("/settings/ui.review", json={"value": '{"period": "year"}'})
    page.reload()
    page.wait_for_selector("#app-main")
    page.add_style_tag(content=CLEAN_SHOTS)
    page.set_viewport_size({"width": VIEWPORT["width"], "height": 1800})  # the whole top of the sheet at once
    open_tab(page, "etats")
    page.click("#etats-view-review")
    page.wait_for_selector("#review-sheet .review-key")
    page.wait_for_timeout(500)
    page.mouse.move(0, 0)
    sheet, last = page.locator("#review-sheet").bounding_box(), page.locator("#review-sheet .review-key").bounding_box()
    page.screenshot(path=str(out / "bilan.png"), animations="disabled",
                    clip={"x": sheet["x"], "y": sheet["y"], "width": sheet["width"], "height": last["y"] + last["height"] + 24 - sheet["y"]})
    page.set_viewport_size(VIEWPORT)
    client.put("/settings/ui.review", json={"value": "{}"})


def _english_import_preview(page, folder: Path) -> None:
    """The preview of an invented statement, never imported."""
    statement = folder / "statement.csv"
    statement.write_text(STATEMENT, encoding="utf-8")
    open_tab(page, "import")
    page.select_option("#import-account-select", index=1)
    page.set_input_files("#import-file-input", str(statement))
    page.click("#import-analyze-button")
    page.locator("#import-preview-tbody tr", has_text="FIBRA BOX").wait_for()
    page.locator("#import-preview-card").screenshot(path=str(OUT["en"] / IMPORT_PREVIEW.name), animations="disabled")


@pytest.mark.parametrize("language", ["fr", "en"])
def test_showcase_screenshots(page, server, language, tmp_path):
    """One window-sized screenshot per main tab, on the demo base."""
    out = OUT[language]
    out.mkdir(parents=True, exist_ok=True)
    page.set_viewport_size(VIEWPORT)
    server["client"].put("/settings/language", json={"value": language})
    page.evaluate("(language) => localStorage.setItem('language', language)", language)
    _discreet_mode_off(page, server["client"])
    page.add_style_tag(content=CLEAN_SHOTS)
    for tab, name, click, height in SHOTS:
        if tab == "abonnements":
            _follow_payments(server["client"])
        open_tab(page, tab)
        if click:
            page.click(click)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(800)  # charts animate in; the shot must catch them finished
        page.mouse.move(0, 0)
        page.screenshot(path=str(out / name), animations="disabled",
                        clip={"x": 0, "y": 0, "width": VIEWPORT["width"], "height": height})
        assert (out / name).stat().st_size > 10_000, f"{name} looks empty"
        if tab == "abonnements":
            _forget_payments(server["client"])
    _review(page, server["client"], out)
    if language == "fr":
        shutil.copyfile(IMPORT_PREVIEW, out / IMPORT_PREVIEW.name)
        return
    try:
        _english_import_preview(page, tmp_path)
    finally:
        server["client"].put("/settings/language", json={"value": "fr"})
