"""Securities gains and losses in a real browser: the box of the Etats tab and the Variations view.

The first test reads the seeded securities (tests/e2e/seed.py) over the previous year, which
the other tests never change. The others work on their own account and security, created
through the API, so that their prices never reach another test.
"""

import itertools
from datetime import date, timedelta

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, toast

_numbers = itertools.count(1)


def run_pivot_with_gains(page, period: str, account_id: int | None = None) -> None:
    """Etats tab: rows by category, no columns, the gains box ticked, then Generer."""
    open_tab(page, "etats")
    page.select_option("#pivot-period", period)
    page.select_option("#pivot-rows", "category")
    page.select_option("#pivot-columns", "none")
    if account_id is not None:
        page.locator("details.pivot-multi:has(#pivot-accounts) summary").click()
        page.locator(f"#pivot-accounts input[value='{account_id}']").check()
        page.locator("details.pivot-multi:has(#pivot-accounts) summary").click()
    page.check("#pivot-securities-gains")
    page.get_by_role("button", name="Générer").click()
    page.wait_for_selector("#pivot-table tr")


def pivot_row(page, label: str):
    return page.locator("#pivot-table tr", has_text=label)


def test_pivot_box_shows_the_two_rows_and_opens_the_sheet(page):
    run_pivot_with_gains(page, "previous_year")
    expect(pivot_row(page, "Plus-values des titres")).to_have_count(1)
    expect(pivot_row(page, "Moins-values des titres")).to_have_count(1)

    pivot_row(page, "Plus-values des titres").locator(".pivot-cell").first.click()
    detail = page.locator("#pivot-detail")
    expect(detail).to_be_visible()
    expect(detail.locator("#pivot-detail-tbody tr").first).to_contain_text("Plus-values des titres")
    detail.locator("#pivot-detail-tbody button.account-name-link").first.click()
    sheet = page.locator("#placements-dialog")
    expect(sheet.locator("table[aria-label='Cours enregistrés']")).to_be_visible()
    sheet.get_by_role("button", name="Annuler").click()

    page.get_by_role("button", name="Voir le journal").click()
    page.wait_for_selector("#tab-placements.active")
    expect(page.locator("table[aria-label='Variations des titres'] tbody tr").first).to_be_visible()
    assert page.locator("#placements-gains-period").input_value() == "custom"


def test_wrong_price_is_flagged_then_removed(page, server):
    number = next(_numbers)
    client = server["client"]
    account = client.post("/accounts", json={
        "name": f"Compte variations {number}", "type": "investment", "opening_date": "2026-01-01",
        "opening_balance": 5000, "has_portfolio": True,
    })
    account.raise_for_status()
    account_id = account.json()["id"]
    name = f"Titre variations {number}"
    instrument = client.post("/portfolio/instruments", json={"name": name, "kind": "action"})
    instrument.raise_for_status()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": instrument.json()["id"], "date": "2026-11-02", "kind": "buy", "quantity": "10", "unit_price": "100",
    }).raise_for_status()

    # A wrong price, +50 %: confirmed as the entry screen asks.
    open_tab(page, "placements")
    page.get_by_role("button", name="Actualiser tous les cours").click()
    page.get_by_role("textbox", name=f"Nouveau cours de {name}").fill("150")
    page.get_by_role("button", name="Enregistrer les cours").click()
    page.get_by_role("button", name="C'est juste, enregistrer").click()
    assert "cours enregistré" in toast(page)

    # The Variations view of the account flags it.
    page.locator("#placements-actions").get_by_role("button", name="Retour").click()
    page.wait_for_selector("table[aria-label='Comptes qui contiennent des titres']")
    page.locator("#tab-placements").get_by_role("button", name=f"Compte variations {number}", exact=True).click()
    # Wait for the account screen: the home screen has a "Variations" button of its own.
    page.wait_for_selector("table[aria-label='Titres du compte']")
    page.locator(".view-switch").get_by_role("button", name="Variations", exact=True).click()
    line = page.locator("table[aria-label='Variations des titres'] tbody tr", has_text=name).first
    expect(line).to_contain_text("À vérifier")
    expect(line).to_contain_text("500,00")

    # The report shows it too, on this account alone.
    run_pivot_with_gains(page, "year", account_id)
    expect(pivot_row(page, "Plus-values des titres")).to_contain_text("500,00")

    # Corrected from the Variations view: the price is deleted in the security sheet.
    open_tab(page, "placements")
    page.get_by_role("button", name=f"Corriger le cours : {name}").click()
    sheet = page.locator("#placements-dialog")
    sheet.get_by_role("button", name="Supprimer le cours du").first.click()
    expect(sheet.locator("table[aria-label='Cours enregistrés'] tbody tr")).to_have_count(0)
    sheet.get_by_role("button", name="Annuler").click()
    expect(page.locator("#tab-placements")).to_contain_text("Aucune variation sur la période")

    # The report is back to what it was: nothing gained or lost.
    run_pivot_with_gains(page, "year", account_id)
    expect(pivot_row(page, "Plus-values des titres")).to_have_count(0)


def test_buy_and_price_of_the_same_day_share_one_explained_line(page, server):
    """I-191: the line reads "Achat + cours", details its effect on hover and opens both the buy and the price."""
    number = next(_numbers)
    client = server["client"]
    account = client.post("/accounts", json={
        "name": f"Compte achat cours {number}", "type": "investment", "opening_date": "2020-01-01",
        "opening_balance": 5000, "has_portfolio": True,
    })
    account.raise_for_status()
    account_id = account.json()["id"]
    name = f"Titre achat cours {number}"
    instrument = client.post("/portfolio/instruments", json={"name": name, "kind": "action"})
    instrument.raise_for_status()
    instrument_id = instrument.json()["id"]
    before, day = (date.today() - timedelta(days=20)).isoformat(), (date.today() - timedelta(days=1)).isoformat()
    for body in ({"date": before, "kind": "buy", "quantity": "10", "unit_price": "100"},
                 {"date": day, "kind": "buy", "quantity": "6", "unit_price": "109", "fees": "2"}):
        client.post(f"/portfolio/accounts/{account_id}/operations", json={"instrument_id": instrument_id, **body}).raise_for_status()
    client.put("/portfolio/prices/dated", json={"prices": [{"instrument_id": instrument_id, "date": day, "price": "110"}]}).raise_for_status()

    open_tab(page, "placements")
    page.wait_for_selector("table[aria-label='Comptes qui contiennent des titres']")
    page.locator("#tab-placements").get_by_role("button", name=f"Compte achat cours {number}", exact=True).click()
    page.wait_for_selector("table[aria-label='Titres du compte']")
    page.locator(".view-switch").get_by_role("button", name="Variations", exact=True).click()
    page.select_option("#placements-gains-period", "all")
    line = page.locator("table[aria-label='Variations des titres'] tbody tr", has_text=name).first
    # 10 held from 100 to 110, 6 bought at 109 worth 110, 2 of fees: one line, +104.
    expect(line).to_contain_text("Achat + cours")
    expect(line).to_contain_text("104,00")
    effect = line.locator("td.amount")
    effect.hover()
    detail = effect.get_attribute("title")
    assert "Parts déjà détenues : +100,00" in detail and "Parts achetées" in detail and "+6,00" in detail and "Frais : -2,00" in detail
    expect(line.get_by_role("button", name=f"Voir le mouvement : {name}")).to_be_visible()

    # The pencil of the line opens the sheet, where the price of the day is listed.
    line.get_by_role("button", name=f"Corriger le cours : {name}").click()
    sheet = page.locator("#placements-dialog")
    expect(sheet.locator("table[aria-label='Cours enregistrés'] tbody tr")).to_have_count(1)
    sheet.get_by_role("button", name="Annuler").click()
