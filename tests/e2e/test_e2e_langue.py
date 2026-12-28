"""The interface in English, in a real browser: the choice is hidden until everything is translated."""

import re

from scripts import check_i18n


def test_language_choice_is_hidden_in_french(page):
    page.goto("/")
    page.click('[data-tab="tab-options"]')
    page.wait_for_selector("#density-select")
    assert page.locator("#language-field").is_hidden()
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
    page.wait_for_selector("#language-field:not([hidden])")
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
