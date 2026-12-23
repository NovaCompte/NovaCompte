"""The Aide tab (search, links between documents) and the sortable tables, in a real browser."""

import itertools
import re

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab
from tests.e2e.test_e2e_review import new_account, new_operation

_numbers = itertools.count(1)


def test_the_help_is_searched_and_a_result_opens_its_section(page, server):
    open_tab(page, "aide")
    expect(page.locator("#help-content h1").first).to_be_visible()

    page.fill("#help-search", "beneficiaires fusionner")
    results = page.locator("#help-results .help-result")
    expect(results.first).to_be_visible()
    expect(page.locator("#help-toc")).to_be_hidden()
    # Accents do not count: the accented word of the text is highlighted.
    expect(page.locator("#help-results mark", has_text=re.compile("néficiaire", re.I)).first).to_be_visible()
    section = results.first.locator(".help-result-section").inner_text()
    results.first.click()
    expect(page.locator("#help-content :is(h1,h2,h3,h4,h5,h6)", has_text=section).first).to_be_in_viewport()

    page.fill("#help-search", "zzzyxq")
    expect(page.locator("#help-results")).to_contain_text("Aucun résultat.")
    page.fill("#help-search", "")
    expect(page.locator("#help-results")).to_be_hidden()
    expect(page.locator("#help-toc")).to_be_visible()


def test_links_of_the_help_stay_in_the_tab(page, server):
    open_tab(page, "aide")
    documents = page.locator("#help-doc-list button")
    documents.filter(has_text="Guide utilisateur").click()
    content = page.locator("#help-content")
    title = content.locator("h1").first
    expect(title).to_contain_text("Guide")

    content.locator('a[href="#glossaire"]').first.click()
    expect(content.locator("#glossaire")).to_be_in_viewport()
    content.locator('a[href="demarrage.md"]').first.click()

    expect(documents.filter(has_text="Démarrage")).to_have_class("active")
    expect(title).to_contain_text("Démarr")
    expect(page.locator("#tab-aide")).to_have_class(re.compile("active"))


def test_a_column_header_sorts_the_payees_by_their_figures(page, server):
    account = new_account(server)
    mark = f"E2Etri{next(_numbers)}"
    for payee, amounts in ((f"{mark} beta", [-1500]), (f"{mark} alpha", [-20, -20, -20]), (f"{mark} gamma", [-300, -1])):
        for amount in amounts:
            new_operation(server, account, amount, payee)
    open_tab(page, "regles")
    page.click('[data-subview="rules-view-payees"]')
    page.fill("#payees-search", mark)
    names = page.locator("#payees-tbody tr td:nth-child(2)")
    expect(names).to_have_count(3)
    header = lambda label: page.locator("#payees-table thead").get_by_role("button", name=label, exact=True)
    order = lambda *words: expect(names).to_contain_text(list(words))

    header("Libellé").click()
    order("alpha", "beta", "gamma")
    header("Nombre").click()  # numbers start with the largest
    order("alpha", "gamma", "beta")
    header("Total").click()  # amounts are compared as numbers: "-1 500,00" is the smallest
    order("alpha", "gamma", "beta")
    header("Total").click()
    order("beta", "gamma", "alpha")
    # The chosen order survives a redraw of the rows.
    page.fill("#payees-search", f"{mark} ")
    expect(names).to_have_count(3)
    order("beta", "gamma", "alpha")
