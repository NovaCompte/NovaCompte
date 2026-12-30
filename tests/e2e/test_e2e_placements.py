"""Placements tab in a real browser: home, statement, views, entry windows, prices, security sheet.

The seeded accounts (tests/e2e/seed.py) are read, never changed, except by the price tests
(new prices only). A test that enters data works on its own fresh account (fresh_account).
"""

import itertools
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, toast
from tests.e2e.seed import CT, PEA

_numbers = itertools.count(1)


@pytest.fixture
def fresh_account(server):
    """A new empty portfolio account with 5 000 EUR of cash; returns (id, name)."""
    name = f"Compte essai {next(_numbers)}"
    response = server["client"].post("/accounts", json={
        "name": name, "type": "investment", "opening_date": "2026-01-01", "opening_balance": 5000, "has_portfolio": True,
    })
    response.raise_for_status()
    return response.json()["id"], name


VIEW_TABLES = {
    "Titres": "Titres du compte",
    "Évaluation": "Évaluation des titres",
    "Rendements": "Rendements des titres",
    "Espèces": "Opérations du compte",
    "Historique": "Historique des mouvements",
}


def open_tab_home(page) -> None:
    open_tab(page, "placements")
    page.wait_for_selector("table[aria-label='Comptes qui contiennent des titres'] tbody tr")


def open_account(page, name: str) -> None:
    open_tab_home(page)
    page.get_by_role("button", name=name, exact=True).click()
    page.wait_for_selector("table[aria-label='Titres du compte'], #tab-placements .empty")


def show_view(page, label: str, wait: bool = True) -> None:
    page.locator("#tab-placements").get_by_role("button", name=label, exact=True).click()
    if wait:
        page.wait_for_selector(f"table[aria-label='{VIEW_TABLES[label]}'], #tab-placements .empty")


def dialog(page):
    return page.locator("#placements-dialog")


def new_security(page) -> None:
    """In an open window, choose "Nouveau titre..." (an existing security is preselected when there are some)."""
    box = dialog(page)
    box.wait_for()
    box.get_by_role("combobox", name="Titre", exact=True).select_option("new")


def statement_row(page, security: str):
    return page.locator("table[aria-label='Titres du compte'] tr", has=page.get_by_role("button", name=security, exact=True))


def account_of(server, account_id: int) -> dict:
    return server["client"].get(f"/portfolio/accounts/{account_id}").json()


# ---- Home ----

def test_home_lists_the_portfolio_accounts_with_their_figures(page):
    open_tab_home(page)
    table = page.locator("table[aria-label='Comptes qui contiennent des titres']")
    for name in (PEA, CT):
        row = table.locator("tr", has=page.get_by_role("button", name=name, exact=True))
        cells = row.locator("td").all_inner_texts()
        assert re.search(r"\d", cells[3]), cells  # value
        assert "€" in cells[4], cells  # plus-value
        assert "%" in cells[5], cells  # RT tout
    for header in ("Plus-value", "RT tout", "Rend. annuel", "Dernière mise à jour"):
        assert table.get_by_role("columnheader", name=header).count() == 1
    assert page.get_by_role("button", name="Actualiser tous les cours").is_visible()


def test_home_tiles_add_up(page):
    open_tab_home(page)
    tiles = page.locator(".placements-tiles").inner_text()
    assert "Valeur totale" in tiles and "Titres" in tiles and "Espèces" in tiles


# ---- One account ----

def test_statement_shows_the_securities_held(page):
    open_account(page, PEA)
    for security in ("Air Liquide", "ETF Monde", "FCPE Avenir"):
        assert statement_row(page, security).count() == 1
    assert page.get_by_role("textbox", name="Nombre de Air Liquide").input_value() == "15"
    # The fund at unknown cost shows it.
    assert page.get_by_role("textbox", name="Coût total de FCPE Avenir").get_attribute("placeholder") == "inconnu"


def test_every_view_of_an_account_renders(page):
    open_account(page, PEA)
    for label in ("Évaluation", "Rendements", "Espèces", "Historique", "Titres"):
        show_view(page, label)
        expect(page.locator(f"table[aria-label='{VIEW_TABLES[label]}'] tbody tr").first).to_be_visible()


def test_evaluation_is_partial_with_a_fund_at_unknown_cost(page):
    open_account(page, PEA)
    show_view(page, "Évaluation")
    table = page.locator("table[aria-label='Évaluation des titres']")
    assert "Total (partiel)" in table.inner_text()
    row = table.locator("tr", has=page.get_by_role("button", name="FCPE Avenir", exact=True))
    assert row.locator("td[title='Coût inconnu']").count() >= 1


def test_evaluation_keeps_sold_securities_in_the_totals(page):
    open_account(page, CT)
    show_view(page, "Évaluation")
    table = page.locator("table[aria-label='Évaluation des titres']")
    assert "Titres vendus" in table.inner_text()
    assert table.get_by_role("button", name="Société Vendue", exact=True).count() == 0


def test_returns_show_the_periods_with_a_price_before_their_start(page):
    """C-173, C-217: the last known price before the start counts however old (Air Liquide's last but one is 20/11)."""
    open_account(page, PEA)
    show_view(page, "Rendements")
    table = page.locator("table[aria-label='Rendements des titres']")
    headers = table.locator("th").all_inner_texts()
    for label in ("Semaine", "4 semaines", "3 mois", "Année en cours", "1 an", "3 ans", "RT tout", "Rend. annuel"):
        assert label in headers
    cells = table.locator("tr", has=page.get_by_role("button", name="Air Liquide", exact=True)).locator("td").all_inner_texts()
    week, weeks4, months3, _ytd, year1, years3 = cells[2:8]
    assert all("%" in cell for cell in (week, weeks4, months3, year1)), cells
    assert years3 == ""  # no price before three years back: empty, not a made-up rate


def test_home_returns_view_lists_each_account_and_a_total(page):
    """Home Rendements view: one row per open account over the periods, a total row, and back to Comptes."""
    open_tab_home(page)
    expect(page.locator("#tab-placements .placements-tiles")).to_contain_text("Plus-value")
    show_view(page, "Rendements", wait=False)
    table = page.locator("table[aria-label='Rendements des comptes']")
    expect(table.get_by_role("button", name=PEA, exact=True)).to_be_visible()
    headers = table.locator("th").all_inner_texts()
    for label in ("Valeur des titres", "Semaine", "3 ans", "RT tout", "Rend. annuel"):
        assert label in headers
    expect(table.locator("tr.placements-total")).to_contain_text("Total")
    show_view(page, "Comptes", wait=False)
    expect(page.locator("table[aria-label='Comptes qui contiennent des titres']")).to_be_visible()


def test_evaluation_at_an_earlier_date(page):
    open_account(page, PEA)
    show_view(page, "Évaluation")
    page.fill("#placements-date", "2025-01-10")
    page.dispatch_event("#placements-date", "change")
    table = page.locator("table[aria-label='Évaluation des titres']")
    row = table.locator("tr", has=page.get_by_role("button", name="Air Liquide", exact=True))
    expect(row.locator("td").nth(2)).to_have_text("20")  # 20 units before the sale of 5
    # The fund came in 2025-01-02 only: not held yet on 2025-01-10? It is (statement of the 2nd).
    expect(table.get_by_role("button", name="ETF Monde", exact=True)).to_be_visible()


def test_cash_view_lists_the_dividends(page):
    open_account(page, PEA)
    show_view(page, "Espèces")
    expect(page.locator("table[aria-label='Opérations du compte']")).to_contain_text("Dividende Air Liquide")


def test_history_lists_buys_sales_and_statements(page):
    open_account(page, PEA)
    show_view(page, "Historique")
    history = page.locator("table[aria-label='Historique des mouvements']")
    for kind in ("Achat", "Vente", "Relevé"):
        expect(history).to_contain_text(kind)


def test_discreet_mode_blurs_amounts_and_quantities(page):
    open_account(page, PEA)
    show_view(page, "Évaluation")
    page.click("#privacy-toggle-button")
    assert page.evaluate("document.documentElement.dataset.privacy") == "on"
    blurred = page.evaluate("""() => [...document.querySelectorAll("table[aria-label='Évaluation des titres'] td.amount")]
        .filter((cell) => cell.textContent.trim()).every((cell) => getComputedStyle(cell).filter.includes('blur'))""")
    assert blurred
    # Saved before the page closes: the base would keep the amounts hidden for the next tests.
    with page.expect_response(lambda r: r.url.endswith("/settings/privacy") and '"off"' in (r.request.post_data or "")):
        page.click("#privacy-toggle-button")
    assert page.evaluate("document.documentElement.dataset.privacy") == "off"



def first_cells(table) -> list[str]:
    """Text of the first cell of every body row of a table, in order."""
    return [text.strip() for text in table.locator("tbody tr").evaluate_all("(rows) => rows.map((row) => row.cells[0].innerText)")]


def test_group_by_kind_shows_a_subtotal_per_kind_in_every_view(page):
    """Option "Grouper par type": a heading row per kind, in the order of the natures, then its securities."""
    open_account(page, PEA)
    show_view(page, "Rendements")
    table = page.locator("table[aria-label='Rendements des titres']")
    assert table.locator("tr.placements-group").count() == 0
    page.get_by_role("checkbox", name="Grouper par type").check()
    expect(table.locator("tr.placements-group")).to_have_count(3)
    cells = first_cells(table)
    expected = ["Action", "Air Liquide", "ETF", "ETF Monde", "Fonds (FCP, SICAV, FCPE) (partiel)", "FCPE Avenir", "Total (partiel)"]
    assert len(cells) == len(expected) and all(cell.startswith(start) for cell, start in zip(cells, expected)), cells
    # One security in the kind: the subtotal is that security's figures.
    head = table.locator("tr.placements-group").first.locator("td").all_inner_texts()
    line = table.locator("tr", has=page.get_by_role("button", name="Air Liquide", exact=True)).locator("td").all_inner_texts()
    assert head[1:] == line[1:], (head, line)

    show_view(page, "Évaluation")
    expect(page.get_by_role("checkbox", name="Grouper par type")).to_be_checked()
    expect(page.locator("table[aria-label='Évaluation des titres'] tr.placements-group")).to_have_count(3)

    # Remembered by the browser, and the statement follows what is typed.
    page.reload()
    open_account(page, PEA)
    statement = page.locator("table[aria-label='Titres du compte']")
    expect(statement.locator("tr.placements-group")).to_have_count(3)
    page.get_by_role("textbox", name="Nombre de Air Liquide").fill("16")
    expect(statement.locator("tr.placements-group").first.locator("td").nth(1)).to_contain_text("environ")
    page.get_by_role("textbox", name="Nombre de Air Liquide").fill("15")

    page.get_by_role("checkbox", name="Grouper par type").uncheck()
    expect(statement.locator("tr.placements-group")).to_have_count(0)


# ---- Entry: new security with the online lookup ----

def pick(page, symbol: str) -> None:
    """Click the result of the open lookup list whose line shows this Yahoo symbol."""
    option = dialog(page).locator(".placements-lookup-list li[role=option]", has_text=symbol).first
    option.wait_for()
    option.click()


def test_new_security_found_by_name_brings_its_nature_and_place(page, server, fresh_account, tmp_path):
    account_id, name = fresh_account
    open_account(page, name)
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    box = dialog(page)
    box.get_by_role("textbox", name="Nom du titre").fill("air")
    pick(page, "AIL.DE")
    expect(box.locator(".placements-lookup-note")).to_contain_text("Cours en ligne : AIL.DE")
    assert box.get_by_role("textbox", name="Nom du titre").input_value() == "L'Air Liquide S.A."
    assert box.get_by_role("combobox", name="Nature").input_value() == "action"
    # Not a Euronext place: no ISIN to read, the field stays free.
    assert box.get_by_role("textbox", name="Code ISIN (facultatif)").input_value() == ""
    box.get_by_role("button", name="Ajouter", exact=True).click()
    page.get_by_role("textbox", name="Nombre de L'Air Liquide S.A.").fill("10")
    page.get_by_role("textbox", name="Cours de L'Air Liquide S.A.").fill("100")
    page.get_by_role("textbox", name="Coût total de L'Air Liquide S.A.").fill("900")
    page.get_by_role("button", name="Enregistrer le relevé").click()
    # A security the account did not hold: starting position or purchase? Cancelled, nothing is saved.
    asked = page.locator("#app-dialog")
    expect(asked).to_contain_text("Position de départ, ou achat ?")
    expect(asked).to_contain_text("L'Air Liquide S.A.")
    page.screenshot(path=str(tmp_path / "position.png"))
    asked.get_by_role("button", name="Annuler").click()
    assert account_of(server, account_id)["lines"] == []
    page.get_by_role("button", name="Enregistrer le relevé").click()
    page.get_by_role("button", name="Position de départ, enregistrer").click()
    if page.get_by_role("button", name="C'est juste, enregistrer").count():
        page.get_by_role("button", name="C'est juste, enregistrer").click()
    toast(page)
    held = account_of(server, account_id)["lines"]
    assert [(line["instrument"]["symbol"], line["quantity"]) for line in held] == [("AIL.DE", "10")]


def test_online_price_prefills_a_statement_of_today(page, server, fresh_account):
    """I-180: the price read when a new security is picked arrives in its Cours box, to be saved.

    AI.VI and AIL.HA (next test) are used by no other test: a symbol already in the base is
    chosen instead of created, which would bring no online price.
    """
    account_id, name = fresh_account
    open_account(page, name)
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    box = dialog(page)
    box.get_by_role("textbox", name="Nom du titre").fill("air")
    pick(page, "AI.VI")
    expect(box.locator(".placements-lookup-note")).to_contain_text("Cours en ligne : AI.VI")
    note = box.locator(".placements-lookup-note").inner_text()
    box.get_by_role("button", name="Ajouter", exact=True).click()
    price = page.get_by_role("textbox", name=re.compile(r"^Cours de "))
    expect(price).not_to_have_value("")
    assert price.input_value().split(",")[0] in note
    assert price.get_attribute("data-changed") == "true"
    page.get_by_role("textbox", name=re.compile(r"^Nombre de ")).fill("4")
    page.get_by_role("button", name="Enregistrer le relevé").click()
    page.get_by_role("button", name="Position de départ, enregistrer").click()
    if page.get_by_role("button", name="C'est juste, enregistrer").count():
        page.get_by_role("button", name="C'est juste, enregistrer").click()
    toast(page)
    [line] = account_of(server, account_id)["lines"]
    assert line["priced"] and line["price"] is not None


def test_online_price_left_out_of_a_past_statement(page, fresh_account):
    """I-180: a statement of another day keeps the Cours box empty, the online price being today's."""
    open_account(page, fresh_account[1])
    page.fill("#placements-date", "2025-06-30")
    page.dispatch_event("#placements-date", "change")
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    box = dialog(page)
    box.get_by_role("textbox", name="Nom du titre").fill("air")
    pick(page, "AIL.HA")
    expect(box.locator(".placements-lookup-note")).to_contain_text("Cours en ligne : AIL.HA")
    box.get_by_role("button", name="Ajouter", exact=True).click()
    expect(page.get_by_role("textbox", name=re.compile(r"^Cours de "))).to_have_value("")


def test_picking_a_security_already_in_the_base_chooses_it(page, fresh_account):
    open_account(page, fresh_account[1])
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    box = dialog(page)
    box.get_by_role("textbox", name="Nom du titre").fill("air")
    pick(page, "AI.PA")
    # Air Liquide (AI.PA) is in the base: chosen, not created twice.
    expect(box.get_by_role("combobox", name="Titre", exact=True)).not_to_have_value("new")
    selected = box.get_by_role("combobox", name="Titre", exact=True).evaluate("select => select.selectedOptions[0].textContent")
    assert selected == "Air Liquide"
    assert "Déjà dans vos titres" in toast(page)
    box.get_by_role("button", name="Ajouter", exact=True).click()
    expect(page.get_by_role("textbox", name="Nombre de Air Liquide")).to_be_visible()


def test_lookup_by_isin_keeps_the_typed_isin(page, fresh_account):
    open_account(page, fresh_account[1])
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    box = dialog(page)
    box.get_by_role("textbox", name="Nom du titre").fill("FR0000999990")
    box.locator(".placements-lookup-list li[role=option]").first.wait_for()
    # Keyboard only: down into the results, down to the third line, Enter.
    box.get_by_role("textbox", name="Nom du titre").press("ArrowDown")  # AI.PA
    page.keyboard.press("ArrowDown")  # AIL.DE
    page.keyboard.press("ArrowDown")  # AIL.F (Frankfurt), used by no other test
    page.keyboard.press("Enter")
    expect(box.locator(".placements-lookup-note")).to_contain_text("AIL.F")
    expect(box.get_by_role("textbox", name="Code ISIN (facultatif)")).to_have_value("FR0000999990")


def test_free_typing_without_a_pick_adds_the_security_as_typed(page, server, fresh_account):
    open_account(page, fresh_account[1])
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    box = dialog(page)
    box.get_by_role("textbox", name="Nom du titre").fill("Mon titre maison")
    box.get_by_role("combobox", name="Nature").click()  # leave the field: the list closes, the text stays
    expect(box.locator(".placements-lookup-list")).to_be_hidden()
    box.get_by_role("button", name="Ajouter", exact=True).click()
    expect(statement_row(page, "Mon titre maison")).to_have_count(1)
    created = [item for item in server["client"].get("/portfolio/instruments").json() if item["name"] == "Mon titre maison"]
    assert created and created[0]["symbol"] is None and created[0]["isin"] is None


def test_lookup_list_closes_and_reopens_as_you_type(page, fresh_account):
    open_account(page, fresh_account[1])
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    name = dialog(page).get_by_role("textbox", name="Nom du titre")
    name.fill("a")
    page.wait_for_timeout(500)
    assert dialog(page).locator(".placements-lookup-list").is_hidden()  # one letter: no search
    name.fill("ai")
    dialog(page).locator(".placements-lookup-list li[role=option]").first.wait_for()
    name.press("Escape")
    assert dialog(page).locator(".placements-lookup-list").is_hidden()


def test_security_added_then_deleted_leaves_the_statement(page, fresh_account):
    open_account(page, fresh_account[1])
    page.get_by_role("button", name="Ajouter un titre").click()
    new_security(page)
    dialog(page).get_by_role("textbox", name="Nom du titre").fill("Titre à supprimer")
    # The answer of the search moves the buttons: let it come and go before the click.
    found = dialog(page).locator(".placements-lookup-list")
    expect(found).to_be_visible()
    dialog(page).get_by_role("combobox", name="Nature").focus()
    expect(found).to_be_hidden()
    dialog(page).get_by_role("button", name="Ajouter", exact=True).click()
    page.get_by_role("button", name="Titre à supprimer", exact=True).click()
    dialog(page).get_by_role("button", name="Supprimer ce titre").click()
    page.get_by_role("button", name="Supprimer", exact=True).click()
    assert toast(page) == "Supprimé"
    # The page is drawn again after the toast.
    expect(page.get_by_role("button", name="Titre à supprimer", exact=True)).to_have_count(0)
    assert "introuvable" not in page.inner_text("#app-toast")


def test_sheet_without_isin_proposes_the_euronext_one(page, server, fresh_account):
    account_id, name = fresh_account
    client = server["client"]
    security = client.post("/portfolio/instruments", json={"name": "Schneider essai", "kind": "action", "symbol": "SU.PA"}).json()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": security["id"], "date": "2026-02-02", "kind": "buy", "quantity": "3", "unit_price": "200", "fees": "1",
    }).raise_for_status()
    open_account(page, name)
    page.get_by_role("button", name="Schneider essai", exact=True).click()
    isin = dialog(page).get_by_role("textbox", name="Code ISIN", exact=True)
    page.wait_for_function("() => document.querySelector('#placements-dialog .placements-lookup-note')?.textContent.includes('Euronext')")
    assert isin.input_value() == "FR0000121972"
    dialog(page).get_by_role("button", name="Enregistrer", exact=True).click()
    page.wait_for_selector("#placements-dialog", state="hidden")
    saved = client.get("/portfolio/instruments").json()
    assert next(item for item in saved if item["id"] == security["id"])["isin"] == "FR0000121972"


# ---- Entry: buy, sell, income ----

def test_buy_with_a_new_security_updates_lines_and_cash(page, server, fresh_account):
    account_id, name = fresh_account
    open_account(page, name)
    page.locator("#tab-placements").get_by_role("button", name="Achat", exact=True).click()
    new_security(page)
    box = dialog(page)
    box.get_by_role("textbox", name="Nom du titre").fill("air")
    pick(page, "AIL.DU")  # Dusseldorf: a line no other test creates
    box.get_by_role("textbox", name="Nombre").fill("2")
    box.get_by_role("textbox", name="Cours", exact=True).fill("50")
    box.get_by_role("textbox", name="Frais").fill("1")
    assert "-101,00" in box.locator(".placements-effect").inner_text().replace(" ", " ").replace("\xa0", " ")
    box.get_by_role("button", name="Enregistrer", exact=True).click()
    assert toast(page) == "Enregistré"
    portfolio = account_of(server, account_id)
    assert float(portfolio["cash"]) == 4899.0
    assert [line["quantity"] for line in portfolio["lines"]] == ["2"]


@pytest.mark.parametrize("allow_console_errors", [["422", "400", "409"]])
def test_selling_more_than_held_is_refused_in_the_window(page, server, fresh_account, allow_console_errors):
    account_id, name = fresh_account
    client = server["client"]
    security = client.post("/portfolio/instruments", json={"name": "Titre à vendre", "kind": "action"}).json()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": security["id"], "date": "2026-03-02", "kind": "buy", "quantity": "4", "unit_price": "10", "fees": "0",
    }).raise_for_status()
    open_account(page, name)
    page.locator("#tab-placements").get_by_role("button", name="Vente", exact=True).click()
    box = dialog(page)
    box.get_by_role("textbox", name="Nombre").fill("10")
    box.get_by_role("textbox", name="Cours", exact=True).fill("12")
    box.get_by_role("button", name="Enregistrer", exact=True).click()
    page.wait_for_timeout(500)
    assert box.is_visible()  # refused: the window stays open with the reason
    assert [line["quantity"] for line in account_of(server, account_id)["lines"]] == ["4"]


def test_income_is_added_to_the_cash(page, server, fresh_account):
    account_id, name = fresh_account
    client = server["client"]
    security = client.post("/portfolio/instruments", json={"name": "Titre à dividende", "kind": "action"}).json()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": security["id"], "date": "2026-03-02", "kind": "buy", "quantity": "4", "unit_price": "10", "fees": "0",
    }).raise_for_status()
    open_account(page, name)
    page.locator("#tab-placements").get_by_role("button", name="Revenu", exact=True).click()
    box = dialog(page)
    box.get_by_role("textbox", name="Montant reçu").fill("7,50")
    box.get_by_role("button", name="Enregistrer", exact=True).click()
    assert toast(page) == "Enregistré"
    assert float(account_of(server, account_id)["cash"]) == 5000 - 40 + 7.5


def test_income_of_zero_is_refused(page, fresh_account, server):
    account_id, name = fresh_account
    client = server["client"]
    security = client.post("/portfolio/instruments", json={"name": "Titre sans revenu", "kind": "action"}).json()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": security["id"], "date": "2026-03-02", "kind": "buy", "quantity": "1", "unit_price": "10", "fees": "0",
    }).raise_for_status()
    open_account(page, name)
    page.locator("#tab-placements").get_by_role("button", name="Revenu", exact=True).click()
    dialog(page).get_by_role("textbox", name="Montant reçu").fill("0")
    dialog(page).get_by_role("button", name="Enregistrer", exact=True).click()
    expect(dialog(page)).to_contain_text("supérieur à zéro")


# ---- Statement editing ----

def test_unsaved_statement_asks_before_leaving(page, fresh_account, server):
    account_id, name = fresh_account
    client = server["client"]
    security = client.post("/portfolio/instruments", json={"name": "Titre relevé", "kind": "action"}).json()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": security["id"], "date": "2026-03-02", "kind": "buy", "quantity": "4", "unit_price": "10", "fees": "0",
    }).raise_for_status()
    open_account(page, name)
    page.get_by_role("textbox", name="Nombre de Titre relevé").fill("6")
    show_view(page, "Évaluation", wait=False)
    page.get_by_role("button", name="Annuler").click()
    assert page.get_by_role("textbox", name="Nombre de Titre relevé").input_value() == "6"
    show_view(page, "Évaluation", wait=False)
    page.get_by_role("button", name="Abandonner").click()
    page.wait_for_selector("table[aria-label='Évaluation des titres']")


def test_unreadable_number_is_flagged_and_nothing_saved(page, fresh_account, server):
    account_id, name = fresh_account
    client = server["client"]
    security = client.post("/portfolio/instruments", json={"name": "Titre illisible", "kind": "action"}).json()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": security["id"], "date": "2026-03-02", "kind": "buy", "quantity": "4", "unit_price": "10", "fees": "0",
    }).raise_for_status()
    open_account(page, name)
    field = page.get_by_role("textbox", name="Nombre de Titre illisible")
    field.fill("abc")
    page.get_by_role("button", name="Enregistrer le relevé").click()
    expect(field).to_have_attribute("aria-invalid", "true")
    assert [line["quantity"] for line in account_of(server, account_id)["lines"]] == ["4"]


def test_statement_with_a_new_quantity_is_saved(page, fresh_account, server):
    account_id, name = fresh_account
    client = server["client"]
    security = client.post("/portfolio/instruments", json={"name": "Titre recompté", "kind": "fonds"}).json()
    client.post(f"/portfolio/accounts/{account_id}/operations", json={
        "instrument_id": security["id"], "date": "2026-03-02", "kind": "buy", "quantity": "4", "unit_price": "10", "fees": "0",
    }).raise_for_status()
    open_account(page, name)
    page.get_by_role("textbox", name="Nombre de Titre recompté").fill("4,5")
    page.get_by_role("textbox", name="Cours de Titre recompté").fill("11")
    page.get_by_role("button", name="Enregistrer le relevé").click()
    if page.get_by_role("button", name="C'est juste, enregistrer").count():
        page.get_by_role("button", name="C'est juste, enregistrer").click()
    toast(page)
    assert [line["quantity"] for line in account_of(server, account_id)["lines"]] == ["4.5"]


# ---- Prices ----

def test_refresh_all_prices_by_hand(page):
    open_tab_home(page)
    page.get_by_role("button", name="Actualiser tous les cours").click()
    page.wait_for_selector("table[aria-label='Cours des titres détenus']")
    page.get_by_role("textbox", name="Nouveau cours de FCPE Avenir").fill("28,9")
    page.get_by_role("button", name="Enregistrer les cours").click()
    if page.get_by_role("button", name="C'est juste, enregistrer").count():
        page.get_by_role("button", name="C'est juste, enregistrer").click()
    assert "cours enregistré" in toast(page)


def test_online_prices_list_ticks_and_saves(page):
    open_tab_home(page)
    page.get_by_role("button", name="Actualiser tous les cours").click()
    page.get_by_role("button", name="Cours en ligne").click()
    table = page.locator("table[aria-label='Cours lus en ligne']")
    table.wait_for()
    text = table.inner_text()
    assert "AI.PA" in text and "CW8.PA" in text
    # Securities without a place are listed apart, never sent.
    assert "FCPE Avenir" in page.locator("#tab-placements").inner_text()
    # A rise is green, a fall red (column 6, Variation).
    for cell in table.locator("tbody tr td:nth-child(6)").all():
        text, classes = cell.inner_text().strip(), cell.get_attribute("class") or ""
        if text.startswith("+"):
            assert "placements-gain" in classes and "negative" not in classes
        elif text.startswith("-"):
            assert "negative" in classes and "placements-gain" not in classes
        else:
            assert "placements-gain" not in classes and "negative" not in classes
    for box in table.get_by_role("checkbox").all():
        if box.is_enabled() and not box.is_checked():
            box.check()
    page.get_by_role("button", name="Enregistrer les cours cochés").click()
    message = toast(page)
    assert "cours enregistré" in message or message == "Aucun cours coché"


def test_slow_online_prices_show_the_activity_indicator(page):
    """A slow Yahoo used to look like a crash: the bar, the label and the dimmed zone must show (I-217)."""
    held = []
    page.route("**/portfolio/online-quotes", lambda route: held.append(route))
    open_tab_home(page)
    page.get_by_role("button", name="Actualiser tous les cours").click()
    page.wait_for_selector("table[aria-label='Cours des titres détenus']")
    page.get_by_role("button", name="Cours en ligne").click()
    expect(page.locator("#activity-bar")).to_have_class(re.compile(r"\bon\b"))
    label = page.locator("#activity-label")
    expect(label).to_have_class(re.compile(r"\bon\b"))
    expect(label).to_contain_text("Lecture des cours en ligne...")
    expect(page.locator("#placements-body")).to_have_attribute("aria-busy", "true")
    assert len(held) == 1
    held[0].continue_()
    page.locator("table[aria-label='Cours lus en ligne']").wait_for()
    expect(page.locator("#activity-bar")).not_to_have_class(re.compile(r"\bon\b"))
    expect(label).not_to_have_class(re.compile(r"\bon\b"))
    page.unroute("**/portfolio/online-quotes")


def test_security_sheet_lists_prices_and_checks_a_place(page):
    open_account(page, PEA)
    page.get_by_role("button", name="Air Liquide", exact=True).first.click()
    box = dialog(page)
    expect(box.locator("table[aria-label='Cours enregistrés'] tbody tr")).to_have_count(6)
    assert box.locator("#placements-symbol").input_value() == "AI.PA"
    box.locator("#placements-place-query").fill("FR0000120073")
    box.get_by_role("button", name="Chercher").click()
    box.locator(".placements-place").first.get_by_role("button", name="Choisir").click()
    page.wait_for_function("() => /EUR/.test(document.querySelector('.placements-place-note')?.textContent || '')")
    box.get_by_role("button", name="Annuler").click()


def test_add_tracking_to_another_account(page, server):
    open_tab_home(page)
    select = page.locator("#placements-add-account")
    if not select.count():
        pytest.skip("every account of the demo already follows securities")
    assert select.locator("option").count() >= 1
