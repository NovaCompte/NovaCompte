"""Bilan view of the Etats tab in a real browser: what the options draw, and the sheet once printed."""

import re

import pytest

from tests.e2e.conftest import open_tab


@pytest.fixture
def sheet(page, server):
    """The view open with the default options."""
    server["client"].put("/settings/ui.review", json={"value": "{}"})
    open_tab(page, "etats")
    page.click("#etats-view-review")
    page.wait_for_selector("#review-sheet .review-key")
    return page.locator("#review-sheet")


def test_the_options_choose_what_is_drawn(page, sheet):
    text = sheet.inner_text()
    assert re.search(r"Bilan 20\d\d", text) and "Pourquoi le patrimoine a changé" in text 
    assert "Un an avant" not in text  # the demo base starts at the end of the year before
    page.locator("#review-form").get_by_label("Période").select_option("year")
    sheet.locator("th", has_text="Un an avant").first.wait_for()
    assert sheet.locator(".review-zone").count() == 11
    form = page.locator("#review-form")
    form.get_by_label("Placements").uncheck()
    form.get_by_label("Comparer à l'année d'avant").uncheck()
    assert sheet.locator(".review-placements").count() == 0 and "Un an avant" not in sheet.inner_text()
    before = sheet.locator(".review-categories tr").count()
    form.get_by_label("Sous-catégories").check()
    assert sheet.locator(".review-categories tr").count() > before
    form.get_by_label("Titre").fill("Notre année")
    assert sheet.locator("h1").inner_text() == "Notre année"

    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "etats")
    page.click("#etats-view-review")
    page.wait_for_selector("#review-sheet .review-key")
    assert sheet.locator("h1").inner_text() == "Notre année" and sheet.locator(".review-placements").count() == 0


def test_a_model_and_a_reference_for_the_securities(page, sheet):
    form = page.locator("#review-form")
    model = form.get_by_label("Modèle")
    model.select_option("placements")
    assert [zone.get_attribute("class") for zone in sheet.locator(".review-zone").all()] == ["review-zone review-placements"]
    average = sheet.locator(".review-placements").inner_text()
    reference = form.get_by_label("Comparer les titres à")
    name = reference.locator("option").nth(1).inner_text()
    reference.select_option(label=name)
    sheet.locator("tr.group", has_text="référence").wait_for()
    assert name in sheet.locator("tr.group", has_text="référence").inner_text() and sheet.locator(".review-placements").inner_text() != average
    form.get_by_label("Crédits", exact=True).check()
    assert model.input_value() == "custom" and sheet.locator(".review-loans").count() == 1
    model.select_option("bank")
    assert sheet.locator(".review-placements").count() == 0 and sheet.locator(".review-cushion").count() == 1
    assert not form.get_by_label("Comparer les titres à").is_visible()


def test_discreet_mode_blurs_the_figures_inside_the_sentences(page, sheet):
    page.evaluate("document.documentElement.dataset.privacy = 'on'")
    blurred = sheet.locator(".review-highlights .review-figure")
    assert blurred.count() > 2
    assert all("blur" in node.evaluate("node => getComputedStyle(node).filter") for node in blurred.all())


def test_another_period_and_the_accounts_of_one_person(page, sheet):
    form = page.locator("#review-form")
    form.get_by_label("Période").select_option("last_12_months")
    page.wait_for_function("document.querySelectorAll('#review-sheet .review-cashflow tbody tr').length === 12")
    whole = sheet.locator(".review-tile strong").first.inner_text()
    person = form.get_by_label("Comptes", exact=True).locator("option").nth(2).inner_text()
    form.get_by_label("Comptes", exact=True).select_option(label=person)
    page.wait_for_function("name => document.querySelector('#review-sheet .review-title').innerText.includes(name)", arg=person)
    assert sheet.locator(".review-tile strong").first.inner_text() != whole


def test_printing_gives_the_sheet_alone(page, sheet):
    page.emulate_media(media="print")
    assert not page.locator("#app-sidebar").is_visible() and not page.locator("#review-form").is_visible()
    assert sheet.is_visible()
    assert page.evaluate("[...document.querySelectorAll('body *')].filter((node) => !node.closest('#review-sheet') && !node.contains(document.querySelector('#review-sheet')) && node.checkVisibility()).length") == 0
    if page.context.browser.browser_type.name != "chromium":
        return  # Playwright writes a PDF with Chromium only: the engine of Safari stops at the layout.
    pdf = page.pdf(prefer_css_page_size=True, print_background=True)
    pages = len(re.findall(rb"/Type\s*/Page[^s]", pdf))
    assert 2 <= pages <= 8, pages
