import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.mcp.desktop_extension import BRIDGE_PATH


def test_index_page_serves_tab_shell():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    for tab_label in ("Tableau de bord", "Comptes", "États", "Import"):
        assert tab_label in body


def test_static_js_and_css_are_served():
    client = TestClient(app)
    assert client.get("/static/js/tabs.js").status_code == 200
    assert client.get("/static/js/api.js").status_code == 200
    assert client.get("/static/css/style.css").status_code == 200


def test_accounts_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/accounts.js").status_code == 200


def test_comptes_tab_has_containers_for_accounts_js():
    client = TestClient(app)
    response = client.get("/")
    body = response.text
    assert 'id="comptes-list"' in body
    assert 'id="account-form"' in body
    assert 'id="person-form"' in body


def test_transactions_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/transactions.js").status_code == 200


def test_transactions_js_has_create_rule_action():
    client = TestClient(app)
    source = client.get("/static/js/transactions.js").text
    assert "create-rule-btn" in source
    assert "category-source" in source


def test_transactions_js_refreshes_category_source_after_save():
    client = TestClient(app)
    source = client.get("/static/js/transactions.js").text
    save_path = source[source.index("const saveField"):]
    assert "category_source" in save_path.split("row.querySelectorAll")[0]
    assert "refreshCategorySourceMarker" in save_path.split("row.querySelectorAll")[0]


def test_transactions_tab_has_containers_for_transactions_js():
    client = TestClient(app)
    response = client.get("/")
    body = response.text
    assert 'id="transactions-account-select"' in body
    assert 'id="transactions-category-filter"' in body
    assert 'id="transactions-search"' in body
    assert 'id="transactions-date-from"' in body
    assert 'id="transactions-date-to"' in body
    assert 'id="transactions-tbody"' in body
    assert 'id="transaction-form"' in body


def test_imports_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/imports.js").status_code == 200


def test_import_tab_has_containers_for_imports_js():
    client = TestClient(app)
    response = client.get("/")
    body = response.text
    assert 'id="import-account-select"' in body
    assert 'id="import-file-input"' in body
    assert 'id="import-analyze-button"' in body
    assert 'id="import-summary"' in body
    assert 'id="import-preview-tbody"' in body
    assert 'id="import-commit-button"' in body


def test_import_history_ids_present():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in (
        "import-history",
        "import-history-account",
        "import-history-tbody",
        "import-undo-panel",
        "import-undo-text",
        "import-undo-confirm",
        "import-undo-cancel",
    ):
        assert f'id="{element_id}"' in body, element_id
    assert "(tous les comptes)" in body
    script = client.get("/static/js/api.js").text
    for name in ("listImports", "undoImportPreview", "undoImport"):
        assert name in script, name
    assert "undo-preview" in script


def test_import_tab_has_ledger_balance_container_and_accepts_ofx():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="import-ledger-balance"' in body
    assert 'accept=".ofx,.qif,.csv,.tsv"' in body


def test_chart_js_asset_is_served():
    client = TestClient(app)
    response = client.get("/static/assets/chart.js")
    assert response.status_code == 200
    assert len(response.content) > 50_000


def test_index_loads_chart_js_before_other_scripts():
    client = TestClient(app)
    body = client.get("/").text
    chart_pos = body.index("/static/assets/chart.js")
    api_pos = body.index("/static/js/api.js")
    assert chart_pos < api_pos


def test_reports_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/reports.js").status_code == 200


def test_reports_js_updates_loaded_favorite():
    client = TestClient(app)
    assert "updatePivotFavorite" in client.get("/static/js/reports.js").text


PIVOT_FORM_IDS = (
    "pivot-form",
    "pivot-period",
    "pivot-date-from",
    "pivot-date-to",
    "pivot-rows",
    "pivot-columns",
    "pivot-compare",
    "pivot-direction",
    "pivot-small-threshold",
    "pivot-text",
    "pivot-amount-min",
    "pivot-amount-max",
    "pivot-exclude-transfers",
    "pivot-include-closed",
    "pivot-accounts",
    "pivot-persons",
    "pivot-account-types",
    "pivot-availabilities",
    "pivot-categories",
    "pivot-exclude-categories",
    "pivot-container",
    "pivot-table",
    "report-favorites-list",
)


def test_pivot_form_ids_present():
    client = TestClient(app)
    body = client.get("/").text
    tab_start = body.index('id="tab-etats"')
    tab_end = body.index('id="tab-import"')
    tab_html = body[tab_start:tab_end]
    for element_id in PIVOT_FORM_IDS:
        assert f'id="{element_id}"' in tab_html, element_id


def _etats_tab_html() -> str:
    body = TestClient(app).get("/").text
    return body[body.index('id="tab-etats"') : body.index('id="tab-import"')]


def test_pivot_detail_and_export_ids_present():
    tab_html = _etats_tab_html()
    for element_id in (
        "pivot-detail",
        "pivot-detail-tbody",
        "pivot-detail-close",
        "pivot-export",
        "pivot-chart",
    ):
        assert f'id="{element_id}"' in tab_html, element_id


def test_pivot_favorite_name_field_present():
    tab_html = _etats_tab_html()
    assert 'id="pivot-favorite-name"' in tab_html
    assert 'id="pivot-save-favorite"' in tab_html


def test_networth_view_ids_present():
    tab_html = _etats_tab_html()
    for element_id in (
        "etats-view-pivot",
        "etats-view-networth",
        "pivot-view",
        "networth-view",
        "networth-date-from",
        "networth-date-to",
        "networth-group-by",
        "networth-chart",
        "networth-table",
        "networth-accounts",
        "networth-step",
        "networth-export",
        "networth-zoom-reset",
        "networth-operations",
    ):
        assert f'id="{element_id}"' in tab_html, element_id
    for group_by in ("total", "account", "person", "availability"):
        assert f'<option value="{group_by}"' in tab_html, group_by


def test_pivot_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/pivot.js").status_code == 200
    body = client.get("/").text
    assert body.index("/static/js/pivot.js") < body.index("/static/js/reports.js")


def test_old_report_form_removed():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="report-form"' not in body
    assert 'id="report-tbody"' not in body


def test_api_js_exposes_pivot_calls():
    client = TestClient(app)
    script = client.get("/static/js/api.js").text
    for name in (
        "runPivot",
        "pivotCell",
        "listPivotFavorites",
        "savePivotFavorite",
        "updatePivotFavorite",
        "exportPivot",
        "netWorth",
        "netWorthOperations",
        "exportNetWorth",
    ):
        assert name in script


def test_summary_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/summary.js").status_code == 200


def test_summary_tab_is_a_dashboard_grid():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in (
        "dashboard-grid",
        "dashboard-edit-toggle",
        "dashboard-add",
        "dashboard-add-dialog",
        "dashboard-add-source",
        "dashboard-add-display",
        "dashboard-add-width",
    ):
        assert f'id="{element_id}"' in body


def test_summary_js_renders_every_builtin_block():
    source = TestClient(app).get("/static/js/summary.js").text
    assert "window.summaryBuiltins" in source
    for key in ("net_worth", "alerts", "balance_history", "top_categories", "by_account", "by_person"):
        assert f"    {key}(body, summary)" in source
    assert ".innerHTML" not in source


def test_dashboard_scripts_are_served_in_dependency_order():
    client = TestClient(app)
    body = client.get("/").text
    scripts = [
        "/static/assets/chart.js",
        "/static/assets/chartjs-chart-sankey.min.js",
        "/static/js/charts.js",
        "/static/js/pivot.js",
        "/static/js/reports.js",
        "/static/js/summary.js",
        "/static/js/dashboard.js",
    ]
    positions = [body.index(f'src="{script}"') for script in scripts]
    assert positions == sorted(positions)
    for script in scripts:
        assert client.get(script).status_code == 200
    assert "https://" not in body.split("</head>")[1]


def test_dashboard_js_edit_tools_and_block_isolation():
    source = TestClient(app).get("/static/js/dashboard.js").text
    assert "Déplacer avant" in source and "Déplacer après" in source
    assert "orderDashboardBlocks" in source
    assert "Ce bloc n'a pas pu être chargé" in source  # one failing block does not hide the others
    assert "incompatible avec cet état" in source
    assert ".innerHTML" not in source


def test_charts_js_offers_every_display():
    source = TestClient(app).get("/static/js/charts.js").text
    for display in ("table", "bars", "line", "area", "donut", "kpi", "sankey"):
        assert f"    {display}: " in source or f'        {display}: "' in source
    assert "compatibleDisplays" in source and "renderSankey" in source
    assert ".innerHTML" not in source


def test_etats_tab_links_reports_to_the_dashboard():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in (
        "pivot-show-dashboard-reports",
        "pivot-send-dashboard",
        "pivot-display",
        "pivot-section",
        "pivot-sankey-direction",
        "pivot-sankey-depth",
    ):
        assert f'id="{element_id}"' in body
    source = client.get("/static/js/reports.js").text
    assert "nm.etats.showDashboardReports" in source
    assert "window.openSavedReport" in source
    assert "deleteSavedReport(favorite.id, Boolean(favorite.on_dashboard))" in source


def test_theme_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/theme.js").status_code == 200


def test_nav_has_theme_toggle_button():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="theme-toggle-button"' in body


def test_style_css_defines_dark_theme_variables():
    client = TestClient(app)
    css = client.get("/static/css/style.css").text
    assert 'data-theme="dark"' in css


def test_system_js_is_served():
    client = TestClient(app)
    assert client.get("/static/js/system.js").status_code == 200


def test_backup_restore_containers_present():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="backup-now-button"' in body
    assert 'id="backup-status"' in body
    assert 'id="backup-list"' in body
    assert 'id="backup-restore-file"' in body
    assert 'id="backup-restore-upload-button"' in body


def test_style_css_defines_component_tokens_and_classes():
    client = TestClient(app)
    css = client.get("/static/css/style.css").text
    for token in ("--panel:", "--panel2:", "--muted:", "--accent2:", "--ok:", "--warn:", "--err:", "--radius:"):
        assert token in css
    for selector in (".card", "button.primary", "button.danger", ".field", ".form-grid", ".pill", ".badge", ".toast", ".tile"):
        assert selector in css


def test_index_page_has_toast_container():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="app-toast"' in body


def test_transactions_tab_uses_card_and_toolbar_classes():
    client = TestClient(app)
    body = client.get("/").text
    tab_start = body.index('id="tab-transactions"')
    tab_end = body.index('id="tab-etats"')
    tab_html = body[tab_start:tab_end]
    assert 'class="card"' in tab_html
    assert 'class="card toolbar"' in tab_html


def test_comptes_tab_account_form_supports_edit():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="account-form-id"' in body
    assert 'id="account-form-cancel"' in body


def test_categories_list_container_present_for_transaction_link():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="categories-list"' in body


def test_summary_tab_uses_card_wrapping():
    client = TestClient(app)
    body = client.get("/").text
    tab_start = body.index('id="tab-summary"')
    tab_end = body.index('id="tab-comptes"')
    tab_html = body[tab_start:tab_end]
    # The cards are built by dashboard.js inside the grid; summary.js builds the figures row.
    assert 'class="dash-grid"' in tab_html
    assert '"card flush dash-block' in client.get("/static/js/dashboard.js").text.replace("`", '"')
    assert '"kpi-grid"' in client.get("/static/js/summary.js").text


def test_etats_tab_uses_card_wrapping():
    client = TestClient(app)
    body = client.get("/").text
    tab_start = body.index('id="tab-etats"')
    tab_end = body.index('id="tab-import"')
    tab_html = body[tab_start:tab_end]
    assert 'class="card"' in tab_html


def test_import_tab_uses_card_wrapping():
    client = TestClient(app)
    body = client.get("/").text
    tab_start = body.index('id="tab-import"')
    tab_end = body.index('<script src="/static/assets/chart.js"')
    tab_html = body[tab_start:tab_end]
    assert 'class="card"' in tab_html


def test_fonts_are_self_hosted():
    """The interface font ships with the application: nothing is fetched from the internet."""
    client = TestClient(app)
    body = client.get("/").text
    assert "fonts.googleapis.com" not in body
    assert "fonts.gstatic.com" not in body
    css = client.get("/static/css/style.css").text
    assert "/static/assets/fonts/InterVariable.woff2" in css
    for name in ("InterVariable.woff2", "InterVariable-Italic.woff2", "LICENSE.txt"):
        assert client.get(f"/static/assets/fonts/{name}").status_code == 200, name


def test_stylesheet_and_icons_are_local():
    import re

    client = TestClient(app)
    body = client.get("/").text
    for href in re.findall(r'<link[^>]*\shref="([^"]+)"', body):
        assert href.startswith("/static/"), href
    for href in re.findall(r'<use href="([^"#]+)#', body):
        assert href == "/static/assets/icons.svg", href
    sprite = client.get("/static/assets/icons.svg")
    assert sprite.status_code == 200
    for name in set(re.findall(r'<use href="/static/assets/icons.svg#([a-z0-9-]+)"', body)):
        assert f'<symbol id="{name}"' in sprite.text, name


def test_js_icons_exist_in_sprite():
    """Every icon name passed to ui.icon / ui.iconButton in the page modules is in the sprite."""
    import re

    client = TestClient(app)
    sprite = client.get("/static/assets/icons.svg").text
    names = set()
    for module in (
        "accounts", "categories", "transactions", "rules", "reports", "summary", "imports", "theme", "system",
        "bank-sync",
    ):
        script = client.get(f"/static/js/{module}.js").text
        names.update(re.findall(r'ui\.icon(?:Button)?\(\s*"([a-z0-9-]+)"', script))
        names.update(re.findall(r'icons\.svg#([a-z0-9-]+)', script))
    assert names
    for name in names:
        assert f'<symbol id="{name}"' in sprite, name


def test_style_css_uses_red_ink_convention_not_green_positive():
    """Negative amounts are red, positive ones stay neutral: no green "positive" style."""
    client = TestClient(app)
    css = client.get("/static/css/style.css").text
    assert "input.positive" not in css
    assert ".positive" not in css
    assert "td.negative" in css and "--neg:" in css


def test_design_tokens_cover_both_themes():
    client = TestClient(app)
    css = client.get("/static/css/style.css").text
    light, dark = css.split(':root[data-theme="dark"] {', 1)
    dark = dark.split("}", 1)[0]
    for token in ("--frame:", "--bg:", "--panel:", "--border:", "--fg:", "--muted:", "--accent:", "--neg:", "--series-1:"):
        assert token in light, token
        assert token in dark, token


def test_shell_has_sidebar_dialog_and_viewport():
    client = TestClient(app)
    body = client.get("/").text
    assert 'name="viewport"' in body
    for element_id in (
        "app-sidebar", "sidebar-toggle", "sidebar-open", "sidebar-scrim", "app-main",
        "app-dialog", "app-dialog-title", "app-dialog-message", "app-dialog-confirm", "app-dialog-cancel",
    ):
        assert f'id="{element_id}"' in body, element_id
    assert 'class="tab-bar"' in body


def test_ui_js_is_served_and_loaded_before_page_modules():
    client = TestClient(app)
    script = client.get("/static/js/ui.js")
    assert script.status_code == 200
    for name in ("confirm", "iconButton", "parseAmount", "chartTheme", "showSubview", "openPanel"):
        assert name in script.text, name
    body = client.get("/").text
    assert body.index("/static/js/api.js") < body.index("/static/js/ui.js") < body.index("/static/js/tabs.js")


def test_page_modules_use_the_shared_dialog():
    """No page module falls back to the browser confirm / alert boxes."""
    import re

    client = TestClient(app)
    for module in (
        "accounts", "categories", "transactions", "suggestions", "rules", "payees", "reports", "system", "imports",
        "bank-sync",
    ):
        script = client.get(f"/static/js/{module}.js").text
        assert not re.search(r"(?<![.\w])(?:window\.)?(?:confirm|alert)\(", script), module


def test_backup_section_lives_in_options():
    client = TestClient(app)
    body = client.get("/").text
    options = body[body.index('id="tab-options"'):body.index('id="tab-aide"')]
    for element_id in (
        "backup-now-button", "backup-status", "backup-list", "backup-restore-file", "backup-restore-upload-button",
    ):
        assert f'id="{element_id}"' in options, element_id


def test_rules_page_has_sub_views():
    client = TestClient(app)
    body = client.get("/").text
    regles = body[body.index('id="tab-regles"'):body.index('id="tab-transactions"')]
    for view in ("rules-view-rules", "rules-view-diagnostic", "rules-view-payees", "rules-view-classifier"):
        assert f'id="{view}"' in regles, view
        assert f'data-subview="{view}"' in regles, view
    assert 'id="rule-editor-close"' in regles


def test_style_css_defines_focus_visible_states():
    client = TestClient(app)
    css = client.get("/static/css/style.css").text
    assert ":focus-visible" in css


def test_style_css_respects_reduced_motion():
    client = TestClient(app)
    css = client.get("/static/css/style.css").text
    assert "prefers-reduced-motion" in css


def test_style_css_has_mobile_breakpoint():
    client = TestClient(app)
    css = client.get("/static/css/style.css").text
    assert "max-width: 640px" in css


def test_comptes_tab_has_availability_select():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="account-form-availability"' in body
    assert 'name="availability"' in body
    for value in ("daily", "immediate", "locked", "invested"):
        assert f'<option value="{value}"' in body


def test_accounts_js_sends_and_shows_availability():
    client = TestClient(app)
    script = client.get("/static/js/accounts.js").text
    assert "availability" in script
    assert "account-availability" in script


OPTIONS_IDS = (
    "mcp-toggle",
    "mcp-status",
    "mcp-test-btn",
    "mcp-test-result",
    "mcp-cc-command",
    "mcp-cc-copy",
    "mcp-json-content",
    "mcp-json-copy",
    "mcp-json-download",
    "mcp-desktop-json",
    "mcp-desktop-copy",
    "mcp-desktop-full-copy",
    "mcp-desktop-script",
    "mcp-desktop-script-copy",
    "mcp-extension-download",
    "mcp-extension-token-copy",
    "mcp-test-token",
    "mcp-usage",
    "mcp-extension-open",
    "mcp-extension-path",
    "mcp-extension-command",
    "mcp-extension-command-copy",
    "mcp-desktop-other",
    "mcp-tools-note",
    "mcp-reminder",
    "mcp-desktop-token-btn",
    "mcp-desktop-token-value",
    "mcp-desktop-token-hint",
    "mcp-desktop-usage",
    "mcp-advanced",
    "mcp-cc-connect",
    "mcp-cc-remove",
    "mcp-cc-token-btn",
    "mcp-cc-token-value",
    "mcp-cc-hint",
    "mcp-cc-usage",
)


def _section(body: str, start_id: str, end_marker: str) -> str:
    """The page text from the element with id start_id up to end_marker."""
    part = body[body.index(f'id="{start_id}"'):]
    return part[:part.index(end_marker)]


def test_options_has_no_shared_token_card_any_more():
    """One token per client (C-183): the single "Jeton d'accès" card and its button are gone."""
    body = TestClient(app).get("/").text
    assert 'id="mcp-token-btn"' not in body
    assert 'id="mcp-token-value"' not in body


def test_claude_code_is_an_advanced_block_closed_by_default():
    """Claude Desktop is the default way; Claude Code (terminal, VS Code) sits in a closed advanced block."""
    body = TestClient(app).get("/").text
    opening = body[body.rindex("<details", 0, body.index('id="mcp-advanced"')):body.index('id="mcp-advanced"') + 40]
    assert " open" not in opening
    block = _section(body, "mcp-advanced", 'id="mcp-tools-note"')
    for element_id in ("mcp-cc-connect", "mcp-cc-remove", "mcp-cc-token-btn", "mcp-cc-command", "mcp-json-content"):
        assert f'id="{element_id}"' in block, element_id
    assert "Mode avancé" in block
    assert body.index('id="mcp-desktop-card"') < body.index('id="mcp-advanced"')


def test_desktop_card_has_its_own_token_and_explains_the_difference():
    body = TestClient(app).get("/").text
    card = _section(body, "mcp-desktop-card", 'id="mcp-desktop-other"')
    assert 'id="mcp-desktop-token-btn"' in card
    assert "onglet Code" in card
    assert "Mode avancé" in card


def test_options_js_keeps_one_token_per_client():
    script = TestClient(app).get("/static/js/options.js").text
    assert "claude_code: null" in script and "claude_desktop: null" in script
    assert 'window.api.createMcpToken(client)' in script
    assert "window.api.connectClaudeCode()" in script
    assert "window.api.disconnectClaudeCode()" in script
    assert "mcpInfo.claude_cli" in script


def test_api_js_exposes_the_claude_code_connection():
    script = TestClient(app).get("/static/js/api.js").text
    assert "/mcp/claude-code/connect" in script
    assert "/mcp/claude-code/disconnect" in script
    assert "JSON.stringify({ client })" in script


def test_options_tab_and_mcp_section_present():
    client = TestClient(app)
    body = client.get("/").text
    assert 'data-tab="tab-options"' in body
    assert 'id="tab-options"' in body
    for element_id in OPTIONS_IDS:
        assert f'id="{element_id}"' in body, element_id
    assert "Claude ne supprime rien et ne catégorise rien sans votre validation." in body
    assert "start.bat" in body


def test_options_tab_is_last_before_help():
    client = TestClient(app)
    body = client.get("/").text
    tab_buttons = [
        line.split('data-tab="')[1].split('"')[0]
        for line in body.splitlines()
        if "<button" in line and 'data-tab="' in line
    ]
    assert tab_buttons[-2:] == ["tab-options", "tab-aide"]


def test_options_js_is_served_and_loaded_after_api():
    client = TestClient(app)
    assert client.get("/static/js/options.js").status_code == 200
    body = client.get("/").text
    assert body.index("/static/js/api.js") < body.index("/static/js/options.js")


def test_options_js_uses_verified_connection_syntax():
    client = TestClient(app)
    script = client.get("/static/js/options.js").text
    assert "claude mcp add --scope user --transport http ${MCP_SERVER_NAME} ${url}" in script
    assert 'MCP_SERVER_NAME = "newmoney"' in script
    assert '"type": "http"' in script or "type: \"http\"" in script
    assert "mcp-remote" in script
    assert "--allow-http" in script


def test_options_js_test_button_sends_the_bearer_token():
    """The guard of /mcp ignores the cookie: the ping (POST and the closing DELETE) must carry the token."""
    script = TestClient(app).get("/static/js/options.js").text
    ping = script[script.index("async function pingMcpEndpoint"):script.index("async function testMcpConnection")]
    assert "Authorization: `Bearer ${token}`" in ping
    assert ping.count("...authorization") == 2  # the POST headers and the DELETE headers
    assert "pingMcpEndpoint(token)" in script
    assert "const token = tokenToTest();" in script
    assert "if (!token)" in script  # no ping without a token pasted or known to the page


def test_desktop_card_shows_no_hardcoded_config_path():
    """The Desktop config location varies by version: the page sends the user to Settings > Developer instead."""
    body = TestClient(app).get("/").text
    card = body[body.index('id="mcp-desktop-card"'):]
    card = card[:card.index("Ce que Claude peut faire")]
    assert "%APPDATA%" not in card
    assert "Modifier la config" in card
    assert "Node.js" in card
    assert "nouvelle</strong> conversation" in card
    assert "connecteur personnalisé" in card


def test_desktop_snippet_is_the_entry_alone_and_script_is_safe():
    """The manual snippet is the entry alone; the script merges, writes without BOM and never stops Claude."""
    script = TestClient(app).get("/static/js/options.js").text
    assert "desktopEntryJson(url, token)" in script
    assert "mcp-desktop-json" in script
    install = script[script.index("function desktopInstallScript"):script.index("async function copyText")]
    assert r"Claude-Data\claude_*\claude_desktop_config.json" in install
    assert "New-Object Text.UTF8Encoding $false" in install
    assert "Copy-Item -LiteralPath $cfg -Destination $backup" in install
    assert "Add-Member -NotePropertyName" in install
    assert "Stop-Process" not in install
    assert "& {" in install


def test_options_js_downloads_the_desktop_extension():
    script = TestClient(app).get("/static/js/options.js").text
    assert 'MCP_EXTENSION_URL = "/mcp/extension.mcpb"' in script
    assert "downloadDesktopExtension" in script


def test_desktop_card_opens_the_shipped_extension_first():
    """The main button shows the file shipped with the installer; the download stays for another computer."""
    body = TestClient(app).get("/").text
    card = body[body.index('id="mcp-desktop-card"'):body.index('id="mcp-desktop-other"')]
    assert 'class="primary exe-only" id="mcp-extension-open"' in card
    assert card.index('id="mcp-extension-open"') < card.index('id="mcp-extension-download"')
    script = TestClient(app).get("/static/js/options.js").text
    assert "window.api.showMcpExtension()" in script
    assert "showMcpExtension" in TestClient(app).get("/static/js/api.js").text


def test_desktop_card_installs_with_the_command_not_the_removed_settings_page():
    """Claude Desktop 6 has no Extensions settings page and no .mcpb association: the card gives the command."""
    body = TestClient(app).get("/").text
    card = body[body.index('id="mcp-desktop-card"'):body.index('id="mcp-desktop-other"')]
    assert "Paramètres, Extensions" not in card
    assert "Ne double-cliquez pas" in card
    assert card.index('id="mcp-extension-download"') < card.index('id="mcp-extension-command"')
    script = TestClient(app).get("/static/js/options.js").text
    assert "Paramètres, Extensions" not in script
    assert "claude-desktop.exe" in script
    assert 'MCP_EXTENSION_DOWNLOADED = "$env:USERPROFILE\\\\Downloads\\\\newmoney.mcpb"' in script
    assert "setDesktopInstallCommand(result.path)" in script
    assert "Paramètres > Extensions" not in BRIDGE_PATH.read_text(encoding="utf-8")


def test_options_no_longer_lists_the_mcp_tools():
    """The tool list moved to the user guide; the Options tab only links to it."""
    body = TestClient(app).get("/").text
    assert 'id="mcp-tools-list"' not in body
    assert 'data-help="guide-utilisateur#ce-que-claude-peut-faire"' in body
    assert "renderMcpTools" not in TestClient(app).get("/static/js/options.js").text


def test_options_js_shows_last_use_and_refusal():
    script = TestClient(app).get("/static/js/options.js").text
    assert "renderMcpUsage(mcpInfo.last_use || null, mcpInfo.last_refusal || null)" in script


def test_api_js_exposes_create_mcp_token():
    assert "createMcpToken" in TestClient(app).get("/static/js/api.js").text


def test_api_js_exposes_get_mcp_info():
    client = TestClient(app)
    assert "getMcpInfo" in client.get("/static/js/api.js").text


def test_pending_suggestions_view_present():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in (
        "transactions-pending-btn",
        "pending-badge",
        "suggestions-view",
        "suggestions-tbody",
        "suggestions-accept-all",
    ):
        assert f'id="{element_id}"' in body, element_id
    assert "À valider" in body


def test_suggestions_js_is_served_and_loaded_after_transactions():
    client = TestClient(app)
    assert client.get("/static/js/suggestions.js").status_code == 200
    body = client.get("/").text
    assert body.index("/static/js/transactions.js") < body.index("/static/js/suggestions.js")


def test_api_js_exposes_suggestion_calls():
    client = TestClient(app)
    script = client.get("/static/js/api.js").text
    for name in (
        "listPendingSuggestions",
        "acceptSuggestion",
        "rejectSuggestion",
        "acceptAllSuggestions",
    ):
        assert name in script


def test_rules_tab_present_after_categories():
    """Sidebar order: daily pages first (Summary, Transactions, Etats, Import), then the set-up pages."""
    client = TestClient(app)
    body = client.get("/").text
    assert 'data-tab="tab-regles"' in body
    assert body.index('data-tab="tab-categories"') < body.index('data-tab="tab-regles"')
    assert body.index('data-tab="tab-transactions"') < body.index('data-tab="tab-comptes"')
    assert 'id="tab-regles"' in body
    assert 'id="rules-proposed-badge"' in body


def test_rules_tab_ids_present():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in (
        "rules-proposed",
        "rules-filter-text",
        "rules-filter-category",
        "rules-table",
        "rules-tbody",
        "rule-editor",
        "rule-form",
        "rule-conditions",
        "rule-add-condition",
        "rule-direction",
        "rule-amount-min",
        "rule-amount-max",
        "rule-account",
        "rule-category",
        "rule-priority",
        "rule-name",
        "rule-note",
        "rule-preview",
        "rule-save",
        "rule-apply-uncategorized",
        "rule-apply-all",
        "rules-conflicts",
        "rules-unrecognized",
        "classifier-auto-threshold",
        "classifier-suggest-threshold",
        "classifier-evaluate",
        "classifier-evaluation",
    ):
        assert f'id="{element_id}"' in body, element_id


def test_rules_js_is_served_and_loaded_after_api():
    client = TestClient(app)
    assert client.get("/static/js/rules.js").status_code == 200
    body = client.get("/").text
    assert body.index("/static/js/api.js") < body.index("/static/js/rules.js")
    assert body.index("/static/js/transactions.js") < body.index("/static/js/rules.js")
    script = client.get("/static/js/api.js").text
    for name in ("listRules", "previewRule", "activateRule", "getRuleConflicts", "evaluateClassifier"):
        assert name in script


def test_help_tab_present():
    body = TestClient(app).get("/").text
    assert 'data-tab="tab-aide"' in body
    assert 'id="tab-aide"' in body
    for element_id in ("help-search", "help-doc-list", "help-toc", "help-results", "help-content"):
        assert f'id="{element_id}"' in body


def test_help_assets_served():
    client = TestClient(app)
    for path in (
        "/static/assets/marked.umd.js",
        "/static/assets/purify.min.js",
        "/static/assets/mermaid.min.js",
        "/static/js/help.js",
    ):
        assert client.get(path).status_code == 200, path


def test_help_scripts_are_local():
    import re

    body = TestClient(app).get("/").text
    sources = re.findall(r'<script[^>]*\ssrc="([^"]+)"', body)
    assert sources
    for source in sources:
        assert source.startswith("/static/"), source


RECONCILE_IDS = (
    "reconcile-start",
    "reconcile-panel",
    "reconcile-statement-date",
    "reconcile-statement-balance",
    "reconcile-last",
    "reconcile-tbody",
    "reconcile-cleared-total",
    "reconcile-difference",
    "reconcile-finish",
    "reconcile-cancel",
)


def test_reconcile_ids_present():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in RECONCILE_IDS:
        assert f'id="{element_id}"' in body, element_id
    assert "Rapprocher" in body
    script = client.get("/static/js/api.js").text
    for name in ("setCleared", "reconcileState", "finishReconciliation"):
        assert name in script, name
    assert "/cleared" in script
    assert "/reconcile" in script
    transactions_js = client.get("/static/js/transactions.js").text
    assert "cleared-pill" in transactions_js
    assert "aria-label" in transactions_js
    reconcile_js = client.get("/static/js/reconcile.js").text
    assert "transactions:rendered" in reconcile_js
    assert "selectedAccountId() !== state.accountId" in reconcile_js


def test_reconcile_js_is_served():
    client = TestClient(app)
    response = client.get("/static/js/reconcile.js")
    assert response.status_code == 200
    body = client.get("/").text
    assert body.index("/static/js/transactions.js") < body.index("/static/js/reconcile.js")


PAYEES_IDS = (
    "payees-section",
    "payees-search",
    "payees-tbody",
    "payees-merge-name",
    "payees-merge-button",
)


def test_payees_section_ids_present():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in PAYEES_IDS:
        assert f'id="{element_id}"' in body, element_id
    regles = body[body.index('id="tab-regles"'):body.index('id="tab-transactions"')]
    assert 'id="payees-section"' in regles
    script = client.get("/static/js/api.js").text
    for name in ("listPayees", "previewPayeeRename", "renamePayees", "searchTransactions"):
        assert name in script, name
    assert "/payees/rename-preview" in script
    assert "/transactions/search" in script


def test_transactions_amount_filter_present():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="transactions-amount"' in body
    assert 'id="transactions-account-col"' in body
    script = client.get("/static/js/transactions.js").text
    assert '"all"' in script
    assert "searchTransactions" in script


def test_payees_js_is_served():
    client = TestClient(app)
    response = client.get("/static/js/payees.js")
    assert response.status_code == 200
    body = client.get("/").text
    assert body.index("/static/js/rules.js") < body.index("/static/js/payees.js")
    assert "innerHTML" not in response.text


def _lf(text: str) -> str:
    """Return text with Windows line endings turned into "\\n".

    Git checkouts with core.autocrlf=true serve the scripts with CRLF, which breaks the
    tests that cut a function body at a "\\n    }\\n" boundary.
    """
    return text.replace("\r\n", "\n")


def _function_body(source: str, signature: str) -> str:
    start = source.index(signature)
    return source[start : source.index("\n}", start)]


def test_import_preview_does_not_use_inner_html():
    client = TestClient(app)
    script = client.get("/static/js/imports.js").text
    assert "innerHTML" not in _function_body(script, "function renderPreview(")
    assert "innerHTML" not in script


def test_reconcile_check_all_toggle_present():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="reconcile-check-all"' in body
    script = client.get("/static/js/reconcile.js").text
    assert "reconcile-check-all" in script
    assert "indeterminate" in script


def test_import_undo_panel_mentions_reconciled_and_import_name():
    client = TestClient(app)
    script = client.get("/static/js/imports.js").text
    assert "preview.reconciled" in script
    assert "déjà rapprochées" in script
    assert "batch.filename" in script


def test_cross_account_amount_filter_is_exact_and_payees_hint_present():
    client = TestClient(app)
    transactions_js = client.get("/static/js/transactions.js").text
    assert "tolerance: 0" in transactions_js
    assert "tolerance" in client.get("/static/js/api.js").text
    payees_js = client.get("/static/js/payees.js").text
    assert "affinez la recherche" in payees_js
    assert "innerHTML" not in payees_js


def test_api_js_exposes_transfer_calls():
    body = TestClient(app).get("/static/js/api.js").text
    assert "assignTransfer" in body
    assert "unlinkTransfer" in body
    assert "/transfers/assign" in body


def test_transactions_js_has_transfer_group():
    body = TestClient(app).get("/static/js/transactions.js").text
    assert "transfer:" in body
    assert "Virements" in body
    assert "transferOptionsHtml" in body


def test_rules_js_handles_transfer_target():
    body = TestClient(app).get("/static/js/rules.js").text
    assert "transfer_account_id" in body
    assert "Virements" in body


def test_summary_js_sorts_the_accounts_block():
    """The "Par compte" block has sort headers (name, type, balance) and remembers the choice."""
    body = TestClient(app).get("/static/js/summary.js").text
    for mode in ("name-desc", "type-desc", "amount-asc", "amount-desc"):
        assert f'"{mode}"' in body
    assert "ui.summary_accounts_sort" in body
    assert "account_type" in body
    # The type labels come from accounts.js, which must be loaded first.
    page = TestClient(app).get("/").text
    assert page.index("/static/js/accounts.js") < page.index("/static/js/summary.js")


def test_summary_js_shows_pending_transfers():
    body = TestClient(app).get("/static/js/summary.js").text
    assert "pending_transfers_count" in body


def test_transactions_pager_has_first_last_and_page_size():
    client = TestClient(app)
    source = client.get("/static/js/transactions.js").text
    for element_id in (
        "transactions-page-first",
        "transactions-page-prev",
        "transactions-page-next",
        "transactions-page-last",
        "transactions-page-size",
    ):
        assert f'"{element_id}"' in source
    assert "const TRANSACTIONS_PAGE_SIZES = [100, 200, 500];" in source
    assert "nm.transactions.pageSize" in source
    sprite = client.get("/static/assets/icons.svg").text
    assert '<symbol id="chevrons-left"' in sprite
    assert '<symbol id="chevrons-right"' in sprite


def test_options_can_export_the_database():
    client = TestClient(app)
    body = client.get("/").text
    assert 'id="backup-export-button"' in body
    assert 'id="backup-location"' in body
    source = client.get("/static/js/system.js").text
    assert "backupDownloadUrl" in source
    assert "getBackupLocation" in source


SECURITY_IDS = (
    "options-security-title",
    "security-password-form",
    "security-current-password",
    "security-new-password",
    "security-confirm-password",
    "security-password-message",
    "security-password-submit",
    "security-idle-minutes",
    "security-idle-message",
    "security-lock-now",
    "security-location",
    "security-plaintext-card",
    "security-plaintext-list",
    "security-plaintext-purge",
    "security-plaintext-purge-all",
    "security-plaintext-message",
)


def test_options_has_a_security_section_with_its_help_button():
    body = TestClient(app).get("/").text
    options = body[body.index('id="tab-options"'):body.index('id="tab-aide"')]
    for element_id in SECURITY_IDS:
        assert f'id="{element_id}"' in options, element_id
    section = options[options.index('aria-labelledby="options-security-title"'):]
    section = section[:section.index("</section>")]
    assert 'data-help="guide-utilisateur#securite-et-mot-de-passe"' in section
    assert "<h2 id=\"options-security-title\">Sécurité</h2>" in section
    assert "Verrouiller maintenant" in section
    assert 'min="5"' in section and 'max="120"' in section
    # The key file reminder is a server-filled place: the folder is never written in the page.
    assert "Sauvegardez ce dossier en entier : la base et ce fichier vont ensemble." in section
    assert "data/" not in section and "data\\" not in section
    assert "les copies déjà envoyées sur un NAS, un disque externe ou un cloud restent lisibles ; supprimez-les là-bas" in section
    # The plaintext copies card stays hidden until the server reports some, and its button starts disabled.
    assert 'id="security-plaintext-card" hidden' in section
    assert 'id="security-plaintext-purge" disabled' in section


def test_security_js_is_loaded_after_api_and_lock():
    client = TestClient(app)
    assert client.get("/static/js/security.js").status_code == 200
    body = client.get("/").text
    assert body.index("/static/js/lock.js") < body.index("/static/js/security.js")
    assert body.index("/static/js/system.js") < body.index("/static/js/security.js")


def test_security_js_uses_the_routes_and_the_fixed_texts():
    source = TestClient(app).get("/static/js/security.js").text
    for route in ("/security/password", "/security/settings", "/security/plaintext-backups",
                  "/security/purge-plaintext-backups"):
        assert route in source, route
    assert "window.api.getBackupLocation()" in source
    for text in (
        "Mot de passe actuel incorrect",
        "Le délai doit être compris entre 5 et 120 minutes",
    ):
        assert text in source, text
    # The folder shown comes from the server, never from a name written in the script.
    assert "location.data_dir" in source and "location.keyfile_path" in source
    assert "window.lock.lockNow" in source
    # Nothing is ticked by default in the purge list.
    assert "checked = true" not in source and ".checked=true" not in source
    assert "—" not in source and "–" not in source


def test_security_js_keeps_a_wrong_current_password_off_the_lock_screen():
    """POST /security/password answers 401 for a wrong current password: it must not open the lock screen."""
    source = _lf(TestClient(app).get("/static/js/security.js").text)
    assert "window.api.request" not in source  # request() would call window.lock.show() on every 401
    refused = source[source.index("function lockIfSessionRefused"):]
    refused = refused[:refused.index("\n    }\n")]
    assert "WRONG_PASSWORD_MESSAGE" in refused and "window.lock.show()" in refused


def test_security_js_shows_the_notice_of_a_move_and_lets_the_user_read_it():
    """The move answer may list files in clear: shown with the outcome, and no automatic reload hides it."""
    source = _lf(TestClient(app).get("/static/js/security.js").text)
    finish = source[source.index("async function finishMove"):]
    finish = finish[:finish.index("\n    }\n")]
    assert "answer.notice" in finish
    assert "waitForRestart(message, !notice)" in finish
    wait = source[source.index("async function waitForRestart"):]
    wait = wait[:wait.index("\n    }\n")]
    assert "if (reload)" in wait


def test_security_js_documents_every_function():
    import re

    lines = TestClient(app).get("/static/js/security.js").text.splitlines()
    functions = 0
    for index, line in enumerate(lines):
        if re.match(r"\s*(async )?function \w+", line):
            functions += 1
            assert lines[index - 1].strip().endswith("*/"), f"line {index + 1}: {line.strip()}"
    assert functions > 5


def test_lock_js_exposes_lock_now_for_the_options_button():
    source = TestClient(app).get("/static/js/lock.js").text
    assert "window.lock = { show, init, lockNow, reloadUnlessTyping }" in source


def test_transactions_period_filter_and_reset():
    client = TestClient(app)
    body = client.get("/").text
    start = body.index('id="transactions-period"')
    select = body[start:body.index("</select>", start)]
    for value in ("current_month", "previous_month", "current_quarter", "previous_quarter",
                  "year", "previous_year", "last_12_months", "custom"):
        assert f'value="{value}"' in select
    assert 'id="transactions-reset-filters"' in body
    assert body.index('src="/static/js/periods.js"') < body.index('src="/static/js/transactions.js"')
    source = client.get("/static/js/transactions.js").text
    assert "window.periods.range(period)" in source
    assert "clearTransactionsFilters" in source


def test_filter_fields_have_a_clear_cross():
    client = TestClient(app)
    body = client.get("/").text
    for element_id in ("accounts-filter", "categories-filter", "rules-filter-text", "payees-search",
                       "help-search", "transactions-search"):
        start = body.index(f'id="{element_id}"')
        assert "data-clear" in body[start:body.index(">", start)], element_id
    assert "initClearButtons" in client.get("/static/js/ui.js").text
    assert ":placeholder-shown + .clear-btn" in client.get("/static/css/style.css").text


def test_index_has_lock_screen_and_lock_button_and_loads_lock_js_first():
    body = TestClient(app).get("/").text
    assert 'id="lock-screen"' in body
    # The lock screen sits outside the application shell so it can cover it entirely.
    assert body.index('id="lock-screen"') > body.index('</main>')
    assert 'id="lock-button"' in body
    nav = body[body.index('<nav class="tab-bar"'):body.index("</nav>")]
    assert nav.index('data-tab="tab-aide"') < nav.index('id="lock-button"')
    assert body.index('src="/static/js/lock.js"') < body.index('src="/static/js/tabs.js"')
    assert body.index('src="/static/js/api.js"') < body.index('src="/static/js/lock.js"')


def test_lock_js_is_served_with_the_fixed_texts():
    client = TestClient(app)
    response = client.get("/static/js/lock.js")
    assert response.status_code == 200
    source = response.text
    for text in (
        "Déverrouiller",
        "Mot de passe oublié ?",
        "Sans votre clé de secours, vos données ne peuvent pas être récupérées.",
        "J'ai mis ma clé de secours en lieu sûr",
        "J'ai déjà une base",
        "Télécharger en .txt",
        "Imprimer",
        "Supprimer la sélection",
        "Garder pour l'instant",
        "les copies déjà envoyées sur un NAS, un disque externe ou un cloud restent lisibles ; supprimez-les là-bas",
    ):
        assert text in source, text
    for call in ("/security/status", "/security/setup", "/security/unlock", "/security/recover",
                 "/security/lock", "/security/activity", "/security/purge-plaintext-backups",
                 "/security/import-existing"):
        assert call in source, call
    assert "window.print()" in source
    assert "new Blob(" in source
    assert "location.reload()" in source
    assert "window.lock = " in source
    for event_name in ("keydown", "pointerdown", "wheel"):
        assert f'"{event_name}"' in source
    # No dash used as punctuation and no emoji in the interface texts.
    assert "\u2014" not in source and "\u2013" not in source


def test_lock_js_keeps_the_wizard_session_alive_and_handles_a_lock_on_the_purge_step():
    """After a successful setup the wizard steps send the activity signal (inputs too); a 423 on the purge shows the unlock screen."""
    source = _lf(TestClient(app).get("/static/js/lock.js").text)
    assert '["keydown", "pointerdown", "wheel", "input"].forEach' in source
    note = source[source.index("async function noteActivity("):]
    note = note[:note.index("\n    }\n")]
    assert "wizardSession" in note
    password_step = source[source.index("function renderWizardPassword("):]
    password_step = password_step[:password_step.index("\n    }\n")]
    assert "wizardSession = true" in password_step
    purge = source[source.index("function renderPurgeStep("):]
    purge = purge[:purge.index("\n    }\n")]
    assert "result.status === 423" in purge and "renderUnlock(" in purge and "PURGE_LOCKED_MESSAGE" in purge
    assert "NovaCompte s'est verrouillé pendant l'assistant" in source


def test_lock_js_tells_when_the_old_key_file_was_kept():
    """The wizard reads previous_keyfile from the setup answer (200 and 500) and shows the note on the key step."""
    source = _lf(TestClient(app).get("/static/js/lock.js").text)
    assert source.count("result.body.previous_keyfile") >= 2
    key_step = source[source.index("function renderKeyStep("):]
    key_step = key_step[:key_step.index("\n    }\n")]
    assert "wizard.previousKeyfile" in key_step and "PREVIOUS_KEYFILE_NOTE" in key_step
    assert "Un ancien fichier de clés a été trouvé" in source
    assert "ancienne clé de secours" in source


def test_lock_js_reads_zero_and_eight_like_the_server_in_the_key_control():
    """The key control entry reads 0 as O and 8 as B, as keys.parse_recovery_key does."""
    source = _lf(TestClient(app).get("/static/js/lock.js").text)
    normalize = source[source.index("function normalizeKey("):]
    normalize = normalize[:normalize.index("\n    }\n")]
    assert '.replace(/0/g, "O")' in normalize and '.replace(/8/g, "B")' in normalize


def test_lock_js_offers_to_choose_the_data_folder():
    """choose_folder: suggested folder in an editable field, the move box with the full source path, network confirmation."""
    source = _lf(TestClient(app).get("/static/js/lock.js").text)
    route = source[source.index("async function renderState("):]
    route = route[:route.index("\n    }\n")]
    assert 'case "choose_folder":' in route and 'case "data_dir_missing":' in route
    choose = source[source.index("function renderChooseFolder("):]
    choose = choose[:choose.index("\n    }\n")]
    assert "info.default_data_dir" in choose
    assert "info.legacy_data" in choose and "info.legacy_path" in choose
    assert "Déplacer ma base actuelle" in choose
    assert "lock-path" in choose
    for text in ("/security/data-dir", "migrate_legacy", "confirm_network", "result.body.network"):
        assert text in source, text
    assert "Utiliser ce dossier quand même" in source


def test_lock_js_reports_a_missing_data_folder():
    """data_dir_missing: the fixed message with the path, retry, and "Choisir un autre dossier" that forgets the setting."""
    source = _lf(TestClient(app).get("/static/js/lock.js").text)
    missing = source[source.index("function renderDataDirMissing("):]
    missing = missing[:missing.index("\n    }\n")]
    assert "Le dossier de données est introuvable : {data_dir}. Branchez le disque ou choisissez un autre dossier." in missing
    assert "Choisir un autre dossier" in missing and "/security/data-dir/reset" in missing
    assert "Réessayer" in missing


def test_lock_js_waits_for_the_restart_after_a_folder_change():
    """With a message (start.bat) the page asks to relaunch; without one (launcher) it waits for the new server."""
    source = _lf(TestClient(app).get("/static/js/lock.js").text)
    restart = source[source.index("function renderRestart("):]
    restart = restart[:restart.index("\n    }\n")]
    assert "answer.message" in restart and "waitForRestart(" in restart
    assert "Redémarrage de NovaCompte" in source
    assert "answer.notice" in restart and "waitForRestart(previousStatus, body, Boolean(notice))" in restart
    wait = source[source.index("async function waitForRestart("):]
    wait = wait[:wait.index("\n    }\n")]
    assert "keepOpen" in wait and "Continuer" in wait


def test_lock_js_groups_the_move_box_with_its_source_path():
    source = _lf(TestClient(app).get("/static/js/lock.js").text)
    choose = source[source.index("function renderChooseFolder("):]
    choose = choose[:choose.index("\n    }\n")]
    assert '"lock-move"' in choose
    css = TestClient(app).get("/static/css/style.css").text
    assert ".lock-move {" in css and ".lock-move .check {" in css


def test_lock_js_documents_every_function():
    import re

    response = TestClient(app).get("/static/js/lock.js")
    assert response.status_code == 200
    lines = response.text.splitlines()
    for index, line in enumerate(lines):
        if re.match(r"\s*(async )?function \w+", line):
            assert lines[index - 1].strip().endswith("*/"), f"line {index + 1}: {line.strip()}"


def test_lock_icon_and_screen_styles_exist():
    client = TestClient(app)
    assert '<symbol id="lock"' in client.get("/static/assets/icons.svg").text
    css = client.get("/static/css/style.css").text
    assert ".lock-screen" in css
    assert "@media print" in css
    assert ".lock-print-sheet" in css


def test_print_rules_only_apply_while_the_key_sheet_is_mounted():
    css = TestClient(app).get("/static/css/style.css").text
    block = css[css.index("@media print"):]
    block = block[:block.index("/* ---- Motion")]
    selectors = [line.strip() for line in block.splitlines() if line.strip().endswith(("{", ","))][1:]
    assert selectors
    for selector in selectors:
        assert "body:has(.lock-print-sheet)" in selector, selector


def test_options_has_a_data_folder_card_in_the_security_section():
    body = TestClient(app).get("/").text
    options = body[body.index('id="tab-options"'):body.index('id="tab-aide"')]
    for element_id in ("security-datadir-card", "security-datadir-current", "security-datadir-change",
                       "security-datadir-form", "security-datadir-path", "security-datadir-message",
                       "security-datadir-submit", "security-datadir-old", "security-datadir-old-path",
                       "security-datadir-old-check", "security-datadir-old-delete", "security-datadir-old-message"):
        assert f'id="{element_id}"' in options, element_id
    section = options[options.index('aria-labelledby="options-security-title"'):]
    section = section[:section.index("</section>")]
    assert "Emplacement des données" in section
    assert "Déplacer mes données" in section
    # Opening another folder moved to the "Dossiers de comptes" card (tests/test_frontend_folders.py).
    assert "Ouvrir un autre dossier" not in section
    assert 'id="security-datadir-open"' not in section and 'id="security-datadir-recent"' not in section
    assert "Supprimer l'ancien dossier" in section
    # The old folder block stays hidden until the server reports one, and its box is never ticked by default.
    assert 'id="security-datadir-old" hidden' in section
    check = section[section.index('id="security-datadir-old-check"'):]
    assert "checked" not in check[:check.index(">")]
    assert 'id="security-datadir-old-delete" disabled' in section
    assert "data/" not in section and "data\\" not in section


def test_security_js_changes_and_cleans_the_data_folder():
    source = _lf(TestClient(app).get("/static/js/security.js").text)
    for text in ("/security/data-dir/move", "/security/data-dir/delete-old", "/security/data-dir/info",
                 "confirm_network", "body.network", "old_root", "previous_data_dir", "waitForRestart",
                 "Utiliser ce dossier quand même", "Supprimer l'ancien dossier"):
        assert text in source, text
    # The restart is awaited like the lock screen does; the old folder box is never ticked by default.
    assert "RESTART_POLL_ATTEMPTS" in source and "window.location.reload()" in source
    assert "checked = true" not in source
    assert "—" not in source and "–" not in source


def test_pivot_form_has_the_gains_box():
    tab_html = _etats_tab_html()
    assert 'id="pivot-securities-gains"' in tab_html and "Plus et moins-values des titres" in tab_html
    assert 'id="pivot-detail-journal"' in tab_html
    source = TestClient(app).get("/static/js/reports.js").text
    assert 'include_securities_gains: pivotEl("pivot-securities-gains").checked' in source
    assert 'pivotEl("pivot-securities-gains").checked = Boolean(config.include_securities_gains)' in source


def test_pivot_detail_shows_events_and_opens_the_journal():
    source = _lf(TestClient(app).get("/static/js/reports.js").text)
    body = _function_body(source, "function renderPivotDetail(")
    assert "item.gain" in body and "gainDetailCells(item)" in body
    cells = _function_body(source, "function gainDetailCells(")
    assert "window.openPlacementsInstrument(gain.instrument_id, () => {" in cells and "runPivotReport();" in cells
    assert "gain.price_source === \"trade\"" in cells
    # A buy valued by a price entered the same day reads "Achat + cours" (I-191).
    assert 'gain.entered_price ? ` ${window.t("+ cours")}` : ""' in cells
    assert "window.openPlacementsGains(" in source and "detail.gains_journal" in body
    assert "innerHTML" not in body


def test_other_assistant_card_has_its_token_and_three_formats():
    """An assistant that is not Claude gets a card: own token, delete button, text to copy, warnings (I-242)."""
    body = TestClient(app).get("/").text
    card = _section(body, "mcp-other-card", 'id="mcp-tools-note"')
    for element_id in (
        "mcp-other-token-btn", "mcp-other-token-delete", "mcp-other-token-value", "mcp-other-token-hint",
        "mcp-other-format", "mcp-other-config", "mcp-other-copy", "mcp-other-format-hint", "mcp-other-usage",
    ):
        assert f'id="{element_id}"' in card, element_id
    assert [part.split('"')[0] for part in card.split('name="mcp-other-format" value="')[1:]] == ["generic", "vscode", "manual"]
    assert "envoie à son éditeur" in card
    assert 'data-help="guide-utilisateur#autre-assistant"' in card
    # The automatic connections of Claude stay.
    assert 'id="mcp-extension-open"' in body and 'id="mcp-cc-connect"' in body


def test_other_assistant_config_formats(tmp_path):
    """The three formats, run in Node: what LM Studio and Cursor read, what VS Code reads, and plain lines."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js absent")
    script = (Path(__file__).parent.parent / "frontend" / "js" / "options.js").read_text(encoding="utf-8")
    function = script[script.index("function otherAssistantConfig"):]
    function = function[:function.index("\n}\n") + 3]
    program = tmp_path / "formats.js"
    program.write_text(
        'const MCP_SERVER_NAME = "newmoney"; const window = { t: (text, values) => text.replace(/\\{(\\w+)\\}/g, (_, key) => values[key]) };\n' + function
        + 'console.log(JSON.stringify(["generic", "vscode", "manual"].map((f) => otherAssistantConfig(f, "http://127.0.0.1:8000/mcp", "T"))));',
        encoding="utf-8",
    )
    output = subprocess.run([node, str(program)], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    generic, vscode, manual = json.loads(output)
    url, headers = "http://127.0.0.1:8000/mcp", {"Authorization": "Bearer T"}
    assert json.loads(generic) == {"mcpServers": {"newmoney": {"url": url, "headers": headers}}}
    assert json.loads(vscode) == {"servers": {"newmoney": {"type": "http", "url": url, "headers": headers}}}
    assert manual.splitlines() == [f"Adresse : {url}", "En-tête : Authorization: Bearer T"]
