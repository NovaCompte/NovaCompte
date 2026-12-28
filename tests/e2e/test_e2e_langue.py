"""The interface in English, in a real browser: French first, English by choice."""

import re

from scripts import check_i18n


def test_french_is_the_language_at_the_start(page):
    page.goto("/")
    page.click('[data-tab="tab-options"]')
    page.wait_for_selector("#density-select")
    assert page.locator("#language-select").input_value() == "fr"
    assert page.evaluate("document.documentElement.lang") == "fr"


def test_switch_to_english_and_back(page):
    page.goto("/")
    page.evaluate('localStorage.setItem("language", "en")')
    page.reload()
    page.wait_for_function('document.querySelector("#theme-toggle-button")?.title.includes("theme")')
    assert page.evaluate("document.documentElement.lang") == "en"
    assert page.locator('[data-tab="tab-comptes"]').inner_text() == "Accounts"
    assert page.get_attribute('[data-tab="tab-comptes"]', "title") == "Accounts"
    page.wait_for_function('/\\d,\\d{3}\\.\\d{2}/.test(document.getElementById("dashboard-grid").textContent)')

    page.click('[data-tab="tab-options"]')
    page.wait_for_selector("#language-select")
    page.select_option("#language-select", "fr")
    page.wait_for_function('document.documentElement.lang === "fr" && document.querySelector("[data-tab=tab-comptes]")?.title === "Comptes"')
    assert re.search(r"\d,\d{2}", page.locator("#dashboard-grid").inner_text() or "0,00")


# Everything a user reads: visible texts, without the lists of choices and the names of the demo base.
_VISIBLE_TEXTS = """() => {
    const seen = new Set();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const element = node.parentElement;
        if (["SCRIPT", "STYLE", "OPTION"].includes(element.tagName) || !element.checkVisibility()) continue;
        seen.add(node.data.replace(/\\s+/g, " ").trim());
    }
    for (const element of document.querySelectorAll("[title], [placeholder]")) {
        if (element.checkVisibility()) seen.add(element.title).add(element.placeholder ?? "");
    }
    return [...seen];
}"""
_TABS = ("summary", "comptes", "transactions", "etats", "abonnements", "placements", "credits", "bourse", "import", "banques", "regles", "options")
# Names of categories and reports of the demo base that are also words of the interface.
_NAMES = {"Revenus et dépenses par mois", "Crédits", "Factures", "Assurances", "Santé", "Épargne"}


def test_no_screen_shows_a_french_sentence_of_the_interface(page):
    """A sentence of the dictionaries still shown in French was written outside t(), or sent by an answer nobody translates."""
    english = {**check_i18n.load_server_english(), **check_i18n.load_english()}
    page.goto("/")
    # The browser follows the language kept in the base, which the other tests share: put back at the end.
    page.evaluate('window.api.setSetting("language", "en").then(() => localStorage.setItem("language", "en"))')
    try:
        page.reload()
        page.wait_for_load_state("networkidle")
        left = {}
        for tab in _TABS:
            page.evaluate("(id) => window.activateTab(id)", f"tab-{tab}")
            page.wait_for_load_state("networkidle")
            texts = page.evaluate(_VISIBLE_TEXTS)
            # An English sentence can be written like another French one ("Total", "Gain", "Active").
            shown = {text for text in texts if english.get(text, text) != text and text not in english.values() and text not in _NAMES}
            if shown:
                left[tab] = shown
        assert page.evaluate("document.documentElement.lang") == "en"
        assert left == {}
    finally:
        page.evaluate('window.api.setSetting("language", "fr")')


def test_help_is_in_english_and_its_buttons_open_the_right_section(page, server):
    server["client"].put("/settings/language", json={"value": "en"})
    page.evaluate('localStorage.setItem("language", "en")')
    try:
        page.reload()
        page.wait_for_load_state("networkidle")
        page.evaluate('window.activateTab("tab-options")')
        page.locator("#tab-options .help-link").first.click()
        content = page.locator("#help-content")
        content.locator("h1", has_text="User guide").wait_for()
        content.locator("#onglet-options", has_text="Settings tab").wait_for()
        # A link of the English text, written with an English anchor for GitHub, still finds its section.
        content.locator('a[href="#affichage-et-densite"]').first.click()
        page.wait_for_function('document.querySelector("#affichage-et-densite").getBoundingClientRect().top < innerHeight')
        page.fill("#help-search", "reconcile")
        page.locator("#help-results .help-result", has_text="reconcil").first.wait_for()
    finally:
        server["client"].put("/settings/language", json={"value": "fr"})
