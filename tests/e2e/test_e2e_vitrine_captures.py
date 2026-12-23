"""Screenshots of the real application for the showcase page (site/index.html).

Run on purpose only: pytest tests/e2e/test_e2e_vitrine_captures.py -m captures (without
-m captures it is skipped, see tests/e2e/conftest.py). It opens the main tabs on the invented
demo base of tests/e2e (scripts/make_demo.py plus the securities of tests/e2e/seed.py) and writes
one PNG per tab to site/captures/, plus a copy of the import preview of the user guide. Rerun it after a visible change so the page never shows an
older version of the application. tests/test_site.py checks that every image the page cites exists.
"""

import shutil
from pathlib import Path

import pytest

from tests.e2e.conftest import open_tab

pytestmark = pytest.mark.captures

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "site" / "captures"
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
    ("placements", "placements.png", None, 440),
    ("credits", "credit.png", "#tab-credits >> text=Prêt immobilier Banque Azur", 900),
    ("regles", "regles.png", None, 450),
]


def _discreet_mode_off(page, client) -> None:
    """Amounts must be readable on the page: discreet mode off on the server and in the browser."""
    client.put("/settings/privacy", json={"value": "off"})
    client.put("/settings/privacy_on_unlock", json={"value": "off"})
    page.evaluate("localStorage.setItem('privacy', 'off')")
    page.reload()
    page.wait_for_selector("#app-main")
    assert page.evaluate("document.documentElement.dataset.privacy") != "on"


def test_showcase_screenshots(page, server):
    """One window-sized screenshot per main tab, on the demo base."""
    OUT.mkdir(parents=True, exist_ok=True)
    page.set_viewport_size(VIEWPORT)
    _discreet_mode_off(page, server["client"])
    page.add_style_tag(content=CLEAN_SHOTS)
    for tab, name, click, height in SHOTS:
        open_tab(page, tab)
        if click:
            page.click(click)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(800)  # charts animate in; the shot must catch them finished
        page.mouse.move(0, 0)
        page.screenshot(path=str(OUT / name), animations="disabled",
                        clip={"x": 0, "y": 0, "width": VIEWPORT["width"], "height": height})
        assert (OUT / name).stat().st_size > 10_000, f"{name} looks empty"
    shutil.copyfile(IMPORT_PREVIEW, OUT / IMPORT_PREVIEW.name)
