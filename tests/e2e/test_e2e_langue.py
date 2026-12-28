"""The interface in English, in a real browser: the choice is hidden until everything is translated."""

import re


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
