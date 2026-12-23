"""Static checks for the bank connection frontend (frontend/js/bank-sync.js, the Banques tab
and the "Depuis la banque" block of the Import tab); the rendering itself is checked in the browser.
"""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app

API_FUNCTIONS = (
    "getBankSyncStatus", "saveBankSyncConfig", "deleteBankSyncConfig", "listBanks", "startBankConnection",
    "completeBankConnection", "deleteBankConnection", "setBankLink", "fetchBankLink",
)


def _get(path: str) -> str:
    """Served text with LF line ends: a Windows checkout (core.autocrlf) serves CRLF files, and
    the function bodies below are cut at "\\n    }\\n"."""
    return TestClient(app).get(path).text.replace("\r\n", "\n")


def test_import_preview_is_callable_from_another_script():
    source = _get("/static/js/imports.js")
    assert "async function showImportAnalysis(analysis, accountId)" in source
    assert "window.importsUi = { showAnalysis: showImportAnalysis }" in source
    assert "Number(accountSelect.value)" not in source.split("commitButton.addEventListener")[1]


def test_commit_uses_analysis_account_and_state_set_after_loading():
    source = _get("/static/js/imports.js")
    handler = source.split("commitButton.addEventListener")[1].split("addEventListener")[0]
    assert "importAccountId" in handler
    assert "accountSelect.value" not in handler
    body = source.split("async function showImportAnalysis(analysis, accountId)")[1].split("window.importsUi")[0]
    assigned = body.index("lastAnalysis = analysis")
    assert body.index("listCategories") < assigned
    assert body.index("listAccounts") < assigned


def _panel(page: str, panel_id: str) -> str:
    """HTML of one tab panel, from its opening tag to the next panel."""
    start = page.index(f'<section id="{panel_id}" class="tab-panel')
    end = page.index('class="tab-panel', start + 30)
    return page[start:page.rindex("<section", start, end)]


def test_banks_tab_has_its_sidebar_button_right_after_import():
    page = _get("/")
    buttons = re.findall(r'<button type="button" data-tab="(tab-[a-z]+)"', page)
    assert buttons[buttons.index("tab-import") + 1] == "tab-banques"
    button = re.search(r'<button type="button" data-tab="tab-banques"[^>]*>.*?</button>', page).group(0)
    assert 'title="Banques' in button and '<span class="nav-text">Banques</span>' in button
    assert 'icons.svg#plug"' in button and "beta-badge" in button


def test_banks_tab_holds_the_whole_card_with_its_help_and_beta_badge():
    page = _get("/")
    banks = _panel(page, "tab-banques")
    title = banks[:banks.index("</header>")]
    assert "<h1>Banques</h1>" in title and "beta-badge" in title
    assert 'data-help="guide-utilisateur#onglet-banques"' in title
    for element_id in ("bank-sync-card", "bank-sync-setup", "bank-sync-ready", "bank-sync-tiles",
                       "bank-sync-connect-panel", "bank-sync-detail", "bank-sync-forget"):
        assert f'id="{element_id}"' in banks, element_id


def test_nothing_of_the_bank_connection_is_left_in_the_options():
    options = _panel(_get("/"), "tab-options")
    assert "bank-sync" not in options and "Connexion bancaire" not in options


def test_banks_tab_name_in_the_script_and_import_button_leads_there():
    source = _get("/static/js/bank-sync.js")
    assert 'const BANKS_TAB = "tab-banques";' in source
    assert "tab-options" not in source and "Options" not in source
    row = source.split("function renderImportRow(")[1].split("\n    }\n")[0]
    assert "window.activateTab(BANKS_TAB)" in row


def test_detail_fetch_reuses_the_import_fetch_and_opens_the_import_tab():
    """"Récupérer" in a bank's detail runs the same function as the Import block, which shows
    the preview and then opens the Import tab when it is not the one on screen."""
    source = _get("/static/js/bank-sync.js")
    assert source.count("() => fetchLink(account, dateInput, button, ") == 2
    body = source.split("async function fetchLink(")[1].split("\n    }\n")[0]
    assert body.index("window.importsUi.showAnalysis") < body.index('window.activateTab("tab-import")')


def test_tiles_are_buttons_that_control_the_detail():
    source = _get("/static/js/bank-sync.js")
    tile = source.split("function renderTile(")[1].split("\n    }\n")[0]
    assert 'make("button", "bank-tile' in tile
    assert 'setAttribute("aria-expanded"' in tile and 'setAttribute("aria-controls", "bank-sync-detail")' in tile
    # The logo is decoration next to the name, which stays as text: an empty alternative text.
    assert 'img.alt = ""' in tile
    assert "innerHTML" not in source


def test_tile_styles_are_opaque_and_have_a_visible_focus():
    css = _get("/static/css/style.css")
    rules = css[css.index("/* Banques tab"):]
    rules = rules[:rules.index("\n/* ", 10)]
    assert ".bank-tile" in rules and "object-fit: contain" in rules
    assert ".bank-tile:focus-visible" in rules
    assert "rgba" not in rules and "repeat(auto-fill" in rules


def test_import_block_is_hidden_by_default():
    assert re.search(r'id="bank-sync-import-card"[^>]*\bhidden\b', _get("/"))


def test_import_block_is_at_the_top_of_the_import_tab():
    page = _get("/")
    body = page[page.index('id="tab-import"'):page.index('id="tab-options"')]
    assert body.index('id="bank-sync-import-card"') < body.index('id="money-import-card"')


def test_script_loaded_after_imports_and_uses_the_shared_preview():
    page = _get("/")
    assert page.index("/static/js/imports.js") < page.index("/static/js/bank-sync.js")
    source = _get("/static/js/bank-sync.js")
    assert "window.importsUi.showAnalysis" in source and '"Lecture de la banque..."' in source
    assert "aria-busy" in source


def test_only_status_is_read_when_a_tab_is_shown():
    """Showing Options or Import never calls the bank: every tab handler runs one reload function
    whose body reads GET /bank-sync/status and calls no other route (ruling R8)."""
    source = _get("/static/js/bank-sync.js")
    calls = source.count("window.onTabShown(")
    handlers = re.findall(r'window\.onTabShown\((BANKS_TAB|"tab-[a-z]+"), \(\) => (\w+)\([^)]*\)\);', source)
    assert calls == len(handlers) and {tab for tab, _ in handlers} == {"BANKS_TAB", '"tab-import"'}
    names = {name for _, name in handlers}
    assert len(names) == 1
    name = names.pop()
    body = source.split(f"async function {name}(")[1].split("\n    }\n")[0]
    assert set(re.findall(r"window\.api\.(\w+)", body)) == {"getBankSyncStatus"}


def test_card_warning_text():
    assert "Une carte à débit immédiat répète les opérations de son compte courant" in _get("/static/js/bank-sync.js")


def test_api_functions_exposed():
    source = _get("/static/js/api.js")
    exported = source.split("window.api = {")[1].split("}")[0]
    entries = [entry.strip().rstrip(",") for entry in exported.splitlines()]
    for name in API_FUNCTIONS:
        assert f"async function {name}(" in source, name
        assert name in entries, name


def test_api_routes_match_the_backend():
    source = _get("/static/js/api.js")
    for route in ('"/bank-sync/status"', '"/bank-sync/config"', "/bank-sync/banks?", '"/bank-sync/sessions"',
                  '"/bank-sync/sessions/complete"', "`/bank-sync/sessions/${", "`/bank-sync/links/${"):
        assert route in source, route


def test_private_key_is_not_kept_or_logged():
    """The key leaves the page once saved: never stored in the browser, logged or put in a URL."""
    source = _get("/static/js/bank-sync.js")
    assert "localStorage" not in source
    # sessionStorage only carries the bank's return address (I-222), never anything else.
    uses = re.findall(r"sessionStorage\.(\w+)\(([^)]*)\)", source)
    assert uses and all(argument == "RETURN_KEY" for _, argument in uses)
    assert "console." not in source
    save = source.split("async function saveConfig(")[1].split("\n    }\n")[0]
    assert 'keyText.value = ""' in save and 'keyFile.value = ""' in save


def test_bank_page_opens_in_a_new_tab_and_the_link_stays_available():
    source = _get("/static/js/bank-sync.js")
    assert 'window.open(started.url, "_blank", "noopener")' in source
    assert "Collez ici l'adresse de la page où la banque vous a renvoyé" in _get("/")


def test_enter_on_the_pasted_address_keeps_the_busy_guard():
    """Enter does nothing while "Terminer" is disabled or a completion is running, as a click."""
    source = _get("/static/js/bank-sync.js")
    handler = source.split('el("bank-sync-returned-url").addEventListener("keydown"')[1].split("});")[0]
    guard = handler.index('getAttribute("aria-busy") === "true"')
    assert "button.disabled" in handler and guard < handler.index("completeConnection()")


def test_guide_has_the_section():
    # The title is exactly "Connexion bancaire" so that the help anchor is #connexion-bancaire.
    assert "# Connexion bancaire\n" in Path("docs/guide-utilisateur.md").read_text(encoding="utf-8")


def test_guide_section_is_under_the_banks_tab_and_never_sends_to_the_options():
    text = Path("docs/guide-utilisateur.md").read_text(encoding="utf-8")
    tab = text.split("\n## Onglet Banques\n")[1].split("\n## ")[0]
    assert "\n### Connexion bancaire\n" in tab
    assert "Options" not in tab
    assert text.index("\n## Onglet Import\n") < text.index("\n## Onglet Banques\n") < text.index("\n## Onglet Options\n")
    options = text.split("\n## Onglet Options\n")[1].split("\n## ")[0]
    assert "connexion bancaire" not in options.lower()


def test_guide_says_the_logo_comes_from_enable_banking():
    text = Path("docs/guide-utilisateur.md").read_text(encoding="utf-8")
    leaving = next(line for line in text.splitlines() if line.startswith("- **Ce qui sort de votre machine.**"))
    assert "logo" in leaving and "enablebanking.com" in leaving


def test_guide_subsections_in_order():
    text = Path("docs/guide-utilisateur.md").read_text(encoding="utf-8")
    section = text.split("### Connexion bancaire\n")[1].split("\n### ")[0]
    titles = re.findall(r"^#### (.+)$", section, flags=re.MULTILINE)
    assert titles == [
        "À quoi ça sert", "Créer son application Enable Banking", "Déclarer l'application dans NovaCompte",
        "Connecter une banque", "Rattacher les comptes", "Récupérer les opérations",
        "Renouveler, déconnecter, tout effacer", "En cas de problème",
    ]
    assert "beta" in section.strip().split("\n")[0]


def test_return_page_hands_its_address_to_the_application():
    """retour-banque.js keeps the address under the key bank-sync.js reads, then opens NovaCompte."""
    page = _get("/static/js/retour-banque.js")
    assert 'const RETURN_KEY = "newmoney-bank-return";' in page
    assert 'const RETURN_KEY = "newmoney-bank-return";' in _get("/static/js/bank-sync.js")
    assert "sessionStorage.setItem(RETURN_KEY, window.location.href)" in page
    assert 'window.location.replace("/")' in page
    assert "fetch(" not in page and "localStorage" not in page


def test_link_first_reminder_points_to_the_enable_banking_panel():
    """C-231: the panel address is written once in the script and once in the connect panel."""
    url = "https://enablebanking.com/cp/applications"
    assert f'const CONTROL_PANEL_URL = "{url}";' in _get("/static/js/bank-sync.js")
    page = _get("/")
    reminder = page.split('id="bank-sync-link-reminder"')[1].split("</p>")[0]
    assert 'id="bank-sync-panel-link" href="#" target="_blank" rel="noopener"' in reminder and "Link accounts" in reminder
    assert 'el("bank-sync-panel-link").href = CONTROL_PANEL_URL;' in _get("/static/js/bank-sync.js")
