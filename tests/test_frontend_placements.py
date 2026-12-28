"""Static checks for the Placements tab; the rendering itself is checked in the browser."""

import re

from fastapi.testclient import TestClient

from backend.main import app


def _get(path: str) -> str:
    response = TestClient(app).get(path)
    assert response.status_code == 200, path
    return response.text


def test_nav_panel_help_dialog_and_script():
    page = _get("/")
    assert page.index('data-tab="tab-placements"') < page.index('data-tab="tab-bourse"')
    assert 'id="tab-placements"' in page
    assert 'data-help="guide-utilisateur#onglet-placements"' in page
    assert 'id="placements-dialog"' in page
    assert page.index("/static/js/tabs.js") < page.index("/static/js/placements.js")


def test_every_api_call_of_the_tab_exists():
    api = _get("/static/js/api.js")
    exported = {entry.strip().rstrip(",") for entry in api.split("window.api = {")[1].split("}")[0].splitlines()}
    used = set(re.findall(r"window\.api\.(\w+)", _get("/static/js/placements.js")))
    assert used - exported == set()


def test_names_are_never_written_as_html():
    assert "innerHTML" not in _get("/static/js/placements.js")


def test_account_form_sends_the_portfolio_box():
    assert 'id="account-form-has-portfolio"' in _get("/")
    source = _get("/static/js/accounts.js")
    assert 'has_portfolio: formData.get("has_portfolio") === "on"' in source
    assert "openPlacementsAccount(account.id)" in source


def test_discreet_mode_hides_the_effect_on_cash():
    assert ".placements-effect, " in _get("/static/css/style.css")


def test_import_tab_never_leaves_a_rejected_account_reload():
    """C-152: the lists are reloaded at startup while the app may still be locked (Session expiree)."""
    source = _get("/static/js/imports.js")
    body = source[source.index("function initImportsTab()"):]
    body = body[:body.index("initMoneyImport(")]
    assert body.count("reloadAccounts().catch(") == 2
    assert not re.search(r"^\s*reloadAccounts\(\);", body, re.M)


def test_online_prices_screen_saves_each_price_on_its_own_day():
    source = _get("/static/js/placements.js")
    body = source[source.index("async function buildOnline()"):]
    body = body[:body.index("/** Add a line to the list")]
    assert "window.api.fetchOnlineQuotes()" in body
    assert 'window.api.setDatedPrices(kept, "yahoo")' in body
    # Only "ok" lines start ticked; "same" and "error" lines cannot be kept.
    assert 'checked: quote.status === "ok"' in body
    assert 'quote.status === "ok" || quote.status === "check"' in body
    assert "date: quote.date" in body


def test_security_sheet_has_place_and_percent():
    source = _get("/static/js/placements.js")
    sheet = source[source.index("async function openInstrument("):]
    assert "placeChooser(instrument, {" in sheet and "quoted_in_percent: percent.checked" in sheet
    assert "symbol: place.symbol()" in sheet
    chooser = source[source.index("function placeChooser("):source.index("async function openInstrument(")]
    # A place whose price is not in euros is kept only once converted at the day's rate.
    assert "euro = await euroPrice(chart);" in chooser and "symbol.value = result.symbol;" in chooser
    assert "price: euro.price" in chooser
    assert "window.api.searchMarket(text)" in chooser and 'window.api.getMarketChart(result.symbol, "1M")' in chooser


def test_icons_of_the_tab_exist():
    icons = set(re.findall(r'id="([a-z0-9-]+)"', _get("/static/assets/icons.svg")))
    used = set(re.findall(r'icon: "([a-z0-9-]+)"', _get("/static/js/placements.js")))
    assert used <= icons, used - icons


def test_evaluation_and_returns_views():
    source = _get("/static/js/placements.js")
    assert '["evaluation", window.t("Évaluation")]' in source and '["rendements", window.t("Rendements")]' in source
    assert "buildEvaluation(portfolio)" in source and "buildReturns(portfolio)" in source
    for key in ("week", "weeks4", "months3", "ytd", "year1", "years3"):
        assert f'["{key}", ' in source
    # Rates stay readable in discreet mode: class num, never the blurred amount class.
    rate = source[source.index("function rateCell("):source.index("function moneyCell(")]
    assert '"amount' not in rate and "num" in rate


def test_home_shows_plus_value_and_returns():
    source = _get("/static/js/placements.js")
    assert '[window.t("Plus-value"), "amount"], [window.t("RT tout"), "num"], [window.t("Rend. annuel"), "num"]' in source
    assert "rateCell(account.rt_total" in source and "rateCell(account.rt_annual" in source


def test_discreet_mode_blurs_quantities_in_evaluation():
    source = _get("/static/js/placements.js")
    body = source[source.index("function buildEvaluation("):source.index("function buildReturns(")]
    assert "amountCell(unitsText(line.quantity))" in body


def test_new_security_name_looks_the_security_up_online():
    source = _get("/static/js/placements.js")
    lookup = source.split("function securityLookup(")[1].split("\n    }\n")[0]
    # Same search as the Bourse tab; only the typed text leaves the machine.
    assert "window.api.searchMarket(query)" in lookup
    # A pick fills the nature, the ISIN when an ISIN was typed, and the place when its price is
    # in euros or converts to euros.
    assert "KIND_OF_QUOTE_TYPE[result.quote_type]" in lookup
    assert "ISIN_PATTERN.test(query.toUpperCase())" in lookup
    assert "await euroPrice(chart)" in lookup
    # Free typing: a new keystroke forgets the pick, a failed search stays quiet.
    assert "picked = null" in lookup
    chooser = source.split("function instrumentChooser(")[1].split("async function openAddInstrument")[0]
    assert "securityLookup(name, kind, isin, known)" in chooser
    assert "symbol: lookup.symbol()" in chooser
    assert ".placements-lookup-list" in _get("/static/css/style.css")


def test_isin_is_looked_up_on_euronext_quietly():
    source = _get("/static/js/placements.js")
    lookup = source.split("function securityLookup(")[1].split("\n    }\n")[0]
    assert "fillIsin(isin, result.symbol)" in lookup
    sheet = source.split("async function openInstrument(")[1]
    assert "fillIsin(isin, instrument.symbol)" in sheet


def test_picking_a_security_already_saved_selects_it_instead_of_creating_it():
    # Found by the end-to-end tests: picking a security the base already has sent a create
    # that the server refused (same symbol). The chooser now selects the saved one.
    source = _get("/static/js/placements.js")
    lookup = source.split("function securityLookup(")[1].split("\n    }\n")[0]
    assert "onKnown({ symbol: result.symbol, isin: typed })" in lookup
    chooser = source.split("function instrumentChooser(")[1].split("async function openAddInstrument")[0]
    known = chooser.split("function known(")[1].split("\n        }\n")[0]
    assert "instrument.symbol === symbol" in known and "instrument.isin === code" in known
    assert 'select.value !== "new"' in known  # only while a new security is being typed
    assert "Déjà dans vos titres" in known


def test_deleted_security_leaves_the_statement():
    sheet = _get("/static/js/placements.js").split("async function openInstrument(")[1]
    deletion = sheet.split("window.api.deleteInstrument(instrument.id)")[1].split("}")[0]
    assert "state.extra = state.extra.filter((item) => item.id !== instrument.id)" in deletion


def test_gains_view_on_account_and_home():
    source = _get("/static/js/placements.js")
    assert '["variations", window.t("Variations")]' in source and "buildGains(" in source
    assert "Aucune variation sur la période" in source and "À vérifier" in source
    assert 'button(window.t("Variations"), ' in source


def test_gains_view_has_its_help():
    assert '"data-help": "guide-utilisateur#variations"' in _get("/static/js/placements.js")


def test_gains_amounts_blur_in_discreet_mode():
    source = _get("/static/js/placements.js")
    body = source[source.index("async function buildGains("):source.index("function gainsRange(")]
    assert "amountCell(money(row.effect)" in body and "amountCell(money(plus)," in body
    # The change of price stays readable: a rate, not an amount.
    assert "rateCell(row.change_pct" in body


def test_gains_entry_points_are_exposed():
    source = _get("/static/js/placements.js")
    assert "window.openPlacementsGains = " in source and "window.openPlacementsInstrument = " in source
    assert "listPortfolioGains(" in _get("/static/js/api.js")


def test_security_sheet_keeps_price_shows_source_and_adds_to_bourse():
    """I-165, I-168, I-171: the sheet keeps a checked price, tells each price's source, follows in Bourse."""
    source = _get("/static/js/placements.js")
    assert '"Garder ce cours"' in source and 'setDatedPrices([{ instrument_id: instrument.id' in source
    assert 'const PRICE_SOURCES = { manual: window.t("Saisi"), yahoo: window.t("En ligne"), money: "Money" };' in source
    assert '"Ajouter à Bourse"' in source and "listWatchlist({ quotes: false })" in source


def test_isin_search_also_searches_by_name():
    """I-166: an ISIN search is followed by a search with the name of the security."""
    source = _get("/static/js/placements.js")
    chooser = source[source.index("function placeChooser("):source.index("const PRICE_SOURCES")]
    assert "ISIN_TEXT.test(" in chooser and "window.api.searchMarket(title)" in chooser


def test_securities_list_and_stop_following():
    """I-164 and C-163: a list of every security, and "Ne plus suivre" on an account."""
    source = _get("/static/js/placements.js")
    assert "async function buildSecurities()" in source and "listInstrumentsOverview()" in source
    assert '"Ne plus suivre"' in source and "has_portfolio: false" in source


def test_price_in_another_currency_is_converted_to_euros():
    """A price in dollars is converted at the rate read online, the conversion shown."""
    source = _get("/static/js/placements.js")
    helper = source.split("async function euroPrice(")[1].split("\n    }\n")[0]
    assert 'chart.currency === "EUR"' in helper and "window.api.getEurRate(" in helper
    assert "taux approximatif" in helper


def test_group_by_kind_option_in_the_account_views():
    """Option "Grouper par type": kept in the browser, offered on Titres, Évaluation and Rendements."""
    source = _get("/static/js/placements.js").replace("\r\n", "\n")
    assert 'GROUP_BY_KIND_KEY = "nm.placements.groupByKind"' in source
    for name in ("buildStatement(", "buildEvaluation(", "buildReturns("):
        body = source[source.index(f"function {name}"):]
        body = body[:body.index("\n    }\n")]
        assert "groupedRows(" in body, name
    assert source.count("groupByKindToggle()") == 3  # its definition, viewToolbar and the statement toolbar
    css = _get("/static/css/style.css")
    assert ".placements-group td" in css and ".placements-grouped td:first-child" in css
