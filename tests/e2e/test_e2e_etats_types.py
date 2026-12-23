"""Etats tab in a real browser: the "Types de compte" and "Disponibilites" lists and groupings.

Reads the accounts of the demo base (scripts/make_demo.py): two savings accounts, "Livret A
Camille" (type epargne, available) and "Plan épargne logement" (type epargne_bloquee, locked),
an Assurance vie and a PEA.
"""

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab


def toggle_list(page, container_id: str) -> None:
    """Open or close one floating checklist of the report form."""
    page.locator(f"details.pivot-multi:has(#{container_id}) > summary").click()


def tick(page, container_id: str, value: str) -> None:
    """Tick one box of a checklist, then close the list."""
    toggle_list(page, container_id)
    page.locator(f"#{container_id} input[value='{value}']").check()
    toggle_list(page, container_id)


def visible_accounts(page) -> list[str]:
    """Names shown in the Comptes checklist (the list is opened, read, then closed)."""
    toggle_list(page, "pivot-accounts")
    names = [text.strip() for text in page.locator("#pivot-accounts label.pivot-check:visible").all_inner_texts()]
    toggle_list(page, "pivot-accounts")
    return names


def test_type_and_availability_lists_narrow_the_accounts_and_the_report(page):
    open_tab(page, "etats")
    page.wait_for_selector("#pivot-account-types label.pivot-check", state="attached")

    toggle_list(page, "pivot-account-types")
    types = page.locator("#pivot-account-types label.pivot-check").all_inner_texts()
    toggle_list(page, "pivot-account-types")
    types = [text.strip() for text in types]
    # The types used by the base, in the order of the Comptes form, with their labels (other tests
    # of the package add accounts of other types: only the order of these ones is checked).
    expected = ["Courant", "Carte", "Livret / épargne disponible", "Épargne bloquée (PEL, CEL, CAT)",
                "Assurance vie", "PEA"]
    assert [label for label in types if label in expected] == expected

    toggle_list(page, "pivot-availabilities")
    expect(page.locator("#pivot-availabilities label.pivot-check")).to_have_text(
        ["Compte courant", "Épargne disponible", "Épargne bloquée", "Investissements", "Dettes", "Non renseigné"]
    )
    toggle_list(page, "pivot-availabilities")

    tick(page, "pivot-account-types", "epargne")
    tick(page, "pivot-account-types", "epargne_bloquee")
    expect(page.locator("[data-count-for='pivot-account-types']")).to_have_text("2")
    assert visible_accounts(page) == ["Livret A Camille", "Plan épargne logement"]

    page.select_option("#pivot-period", "previous_year")
    page.select_option("#pivot-rows", "availability")
    page.select_option("#pivot-columns", "account_type")
    page.uncheck("#pivot-exclude-transfers")
    page.get_by_role("button", name="Générer").click()
    table = page.locator("#pivot-table")
    expect(table.locator("thead th", has_text="Livret / épargne disponible")).to_have_count(1)
    expect(table.locator("thead th", has_text="Épargne bloquée (PEL, CEL, CAT)")).to_have_count(1)
    expect(table.locator("thead th", has_text="Courant")).to_have_count(0)
    expect(table.locator("td.pivot-label", has_text="Épargne disponible").first).to_be_visible()
    expect(table.locator("td.pivot-label", has_text="Épargne bloquée").first).to_be_visible()
    expect(table.locator("td.pivot-label", has_text="Compte courant")).to_have_count(0)

    tick(page, "pivot-availabilities", "immediate")
    assert visible_accounts(page) == ["Livret A Camille"]
    page.get_by_role("button", name="Générer").click()
    expect(table.locator("td.pivot-label", has_text="Épargne bloquée")).to_have_count(0)
    expect(table.locator("td.pivot-label", has_text="Épargne disponible").first).to_be_visible()
