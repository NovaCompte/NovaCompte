"""Static checks for the small interface changes taken from the backlog (night of 2026-11-18).

Like tests/test_frontend.py, these read the served files: they make sure the elements
and the wiring are present, the behaviour itself is checked by hand in the browser.
"""

from fastapi.testclient import TestClient

from backend.main import app
from tests.js_runner import run_scenario


def _page() -> str:
    return TestClient(app).get("/").text


def _js(name: str) -> str:
    return TestClient(app).get(f"/static/js/{name}").text


def test_proposed_rules_card_has_activate_all_button():
    body = _page()
    card = body[body.index('id="rules-proposed-card"'):]
    card = card[:card.index('id="rules-proposed"')]
    assert 'id="rules-activate-all"' in card
    source = _js("rules.js")
    assert "function activateAllProposed" in source
    assert 'byId("rules-activate-all").addEventListener("click", activateAllProposed)' in source


def test_etat_account_list_follows_persons_and_closed_box():
    source = _js("reports.js")
    assert 'function syncAccountChoices(uncheckHidden, view = "pivot")' in source
    # Each account box carries its owner and closed flag, read by syncAccountChoices.
    assert "personId:" in source and 'closed: a.is_closed ? "1" : "0"' in source
    assert 'pivotEl("pivot-persons").addEventListener("change", () => syncAccountChoices(true))' in source
    assert 'pivotEl("pivot-include-closed").addEventListener("change", () => syncAccountChoices(true))' in source
    # A saved report is shown as saved: no box is unticked when it is loaded.
    assert source.count("syncAccountChoices(false)") == 2


def test_etat_filters_and_groups_on_account_type_and_availability():
    body = _page()
    for select_id in ("pivot-rows", "pivot-columns"):
        select = body[body.index(f'<select id="{select_id}">'):]
        select = select[:select.index("</select>")]
        assert '<option value="account_type">Type de compte</option>' in select, select_id
        assert '<option value="availability">Disponibilité</option>' in select, select_id
    source = _js("reports.js")
    assert 'account_types: checkedValues("pivot-account-types")' in source
    assert 'availabilities: checkedValues("pivot-availabilities")' in source
    assert 'setChecked("pivot-account-types", config.account_types)' in source
    assert 'setChecked("pivot-availabilities", config.availabilities)' in source
    # Each account box carries its type and availability, so the Comptes list follows both lists.
    assert "type: accountTypeKey(a)" in source and "availability: a.availability || NO_AVAILABILITY" in source
    for container in ("pivot-account-types", "pivot-availabilities"):
        assert f'pivotEl("{container}").addEventListener("change", () => syncAccountChoices(true))' in source


def test_etat_category_lists_have_a_search_field():
    source = _js("reports.js")
    assert "function addCategorySearch" in source and "function filterCategoryChecks" in source
    assert "addCategorySearch(container, query)" in source
    assert "window.ui.fold" in source
    css = TestClient(app).get("/static/css/style.css").text
    assert ".pivot-check[hidden]" in css and ".pivot-checks-search" in css


def test_pivot_aligns_labels_and_sets_totals_apart():
    source = _js("pivot.js")
    assert '"pivot-tree"' in source and '"pivot-has-columns"' in source
    assert 'th.classList.add("pivot-sum")' in source
    assert 'totalCell.classList.add("pivot-total", "pivot-sum")' in source
    assert 'averageCell.classList.add("pivot-sum")' in source
    css = TestClient(app).get("/static/css/style.css").text
    assert "table.pivot-table.pivot-tree td.pivot-label.level-0:not(:has(> .pivot-caret))" in css
    assert "table.pivot-table.pivot-has-columns .pivot-total" in css


def test_category_form_can_leave_the_colour_empty():
    body = _page()
    form = body[body.index('id="category-form"'):]
    form = form[:form.index("</form>")]
    assert 'id="category-form-no-color" checked' in form
    # The picker starts disabled: a disabled field is left out of the form data, so color is null.
    assert 'id="category-form-color" name="color" value="#4753d9" disabled' in form
    source = _js("categories.js")
    assert "function syncCategoryColorField" in source
    assert 'getElementById("category-form-no-color").checked = !category.color' in source


def test_person_form_edits_a_person_and_its_accounts():
    body = _page()
    form = body[body.index('id="person-form"'):]
    form = form[:form.index("</form>")]
    for element_id in ("person-form-id", "person-form-accounts", "person-form-submit", "person-form-cancel"):
        assert f'id="{element_id}"' in form, element_id
    source = _js("accounts.js")
    for name in ("function startEditPerson", "function resetPersonForm", "function savePersonAccounts",
                 "function renderPersonAccountChoices", "window.api.updatePerson", '"person-edit"'):
        assert name in source, name
    # Only the accounts whose box changed are sent, with their full body.
    assert "if (account.person_id === wanted) continue;" in source


def test_import_page_offers_to_show_the_imported_lines():
    imports = _js("imports.js")
    assert "import-show-imported" in imports and "window.selectTransactionsImport(" in imports
    transactions = _js("transactions.js")
    assert "window.selectTransactionsImport = function selectTransactionsImport" in transactions
    assert "importBatchId: transactionsImportFilter ? transactionsImportFilter.id : null" in transactions
    assert 'params.set("import_batch_id", filters.importBatchId)' in _js("api.js")
    body = _page()
    for element_id in ("transactions-import-filter", "transactions-import-filter-label", "transactions-import-filter-clear"):
        assert f'id="{element_id}"' in body, element_id


def test_transactions_rows_have_the_flag_marker_and_filter():
    source = _js("transactions.js")
    assert "function buildFlagButton(row, transaction)" in source
    assert "actions.appendChild(buildFlagButton(row, transaction))" in source
    assert 'flaggedOnly: Boolean(document.getElementById("transactions-flagged-only")?.checked)' in source
    api = _js("api.js")
    assert "async function setFlag(id, flagged, note = null)" in api
    assert api.count('params.set("flagged_only", "true")') == 2
    ui = _js("ui.js")
    assert "async function promptText(options)" in ui and "promptText," in ui
    # Enter in the note field confirms: the form's first button is "Annuler".
    assert 'dialog.close("confirm")' in ui
    body = _page()
    assert 'id="transactions-flagged-only"' in body and 'id="app-dialog-input"' in body


def test_networth_view_has_period_shortcuts_and_folds_small_series():
    body = _page()
    form = body[body.index('id="networth-form"'):]
    form = form[:form.index("</form>")]
    assert 'id="networth-period"' in form
    for value in ("last_24_months", "last_5_years", "year", "previous_year", "custom"):
        assert f'value="{value}"' in form, value
    source = _js("reports.js")
    assert "function networthPeriodRange(period)" in source and "window.periods.range(period)" in source
    assert "const NETWORTH_MAX_SERIES = 8;" in source and "function networthChartSeries(result)" in source
    assert "theme.other" in source


def test_transactions_filters_fit_one_line_and_phone_date_is_whole():
    css = TestClient(app).get("/static/css/style.css").text
    assert ".toolbar > .combo {" in css and "flex: 0 1 260px;" in css
    assert "#transactions-table td.date-cell input[type=\"date\"]::-webkit-calendar-picker-indicator" in css


def test_favorite_accounts_lead_every_account_list():
    ui = _js("ui.js")
    assert "function accountsMenuOrder(accounts)" in ui and "accountsMenuOrder," in ui
    for name in ("imports.js", "rules.js", "transactions.js", "reports.js"):
        assert "window.ui.accountsMenuOrder(" in _js(name), name
    accounts = _js("accounts.js")
    assert "async function toggleFavorite(account)" in accounts
    assert '"favorite-btn"' in accounts
    css = TestClient(app).get("/static/css/style.css").text
    assert ".row-actions button.favorite-btn.is-favorite .icon" in css


def test_summary_alerts_open_the_lines_they_count():
    summary = _js("summary.js")
    assert 'window.selectTransactionsAccount("all", { uncategorizedOnly: true })' in summary
    assert 'window.selectTransactionsAccount("all", { pendingOnly: true })' in summary
    transactions = _js("transactions.js")
    assert 'const PENDING_FILTER = "pending-transfers";' in transactions
    assert "skipExcludedAccounts: filters.uncategorizedOnly" in transactions
    api = _js("api.js")
    assert api.count('params.set("pending_only", "true")') == 2
    assert 'params.set("skip_excluded_accounts", "true")' in api


def test_bars_offer_expenses_and_income_together():
    charts = _js("charts.js")
    assert "function bothBarsConfig(result, columns, temporal, theme)" in charts
    assert '(display === "bars" || display === "line") && options.section === "both"' in charts
    assert 'const BOTH_DISPLAYS = ["bars", "line"];' in charts
    assert '["both", window.t("Dépenses et revenus")]' in _js("dashboard.js")
    assert "window.charts.BOTH_DISPLAYS.includes(display)" in _js("dashboard.js")
    assert "bothOption.hidden = !bothAllowed" in _js("reports.js")
    assert '<option value="both">Dépenses et revenus</option>' in _page()


def test_line_offers_expenses_income_and_balance_curves():
    """The curves can show income, expenses and the balance, filled green above zero and red below."""
    charts = _js("charts.js")
    start = charts.index("function bothLineConfig(")
    body = charts[start:charts.index("\n    function ", start + 1)]
    assert 'curve(window.t("Revenus"), income, theme.income)' in body
    assert 'curve(window.t("Dépenses"), expense, theme.expense)' in body
    assert 'fill = { target: "origin", above: `${theme.income}33`, below: `${theme.expense}33` }' in body
    assert "beginAtZero = true" in body



def test_expense_and_income_bars_use_red_and_green():
    """Income is green and expenses red, whatever the series palette order."""
    charts = _js("charts.js")
    start = charts.index("function bothBarsConfig(")
    body = charts[start:charts.index("function ", start + 1)]
    assert "backgroundColor: theme.income" in body
    assert "backgroundColor: theme.expense" in body
    assert "theme.series" not in body
    ui = _js("ui.js")
    assert 'income: cssVar("--ok")' in ui
    assert 'expense: cssVar("--err")' in ui

def test_sankey_leaves_tiny_nodes_without_label():
    charts = _js("charts.js")
    assert "function sankeyUnlabeledNodes(nodes, height)" in charts
    assert "const SANKEY_MIN_LABEL_HEIGHT = 6;" in charts
    assert 'unlabeled.has(node.key) ? ""' in charts



def test_import_preview_shows_the_date_notice():
    """The analysis date_notice (month first, or ambiguous dates) is shown above the preview."""
    page = _page()
    assert 'id="import-date-notice"' in page
    assert 'id="import-date-notice-text"' in page
    imports = _js("imports.js")
    assert "function renderDateNotice(analysis)" in imports
    assert "renderDateNotice(analysis);" in imports
    assert "notice.hidden = !analysis.date_notice;" in imports


def test_networth_view_leaves_the_tracked_accounts_out_unless_asked():
    """C-260: the net worth view matches the Tableau de bord as long as nothing is chosen."""
    body = _page()
    form = body[body.index('id="networth-form"'):]
    form = form[:form.index("</form>")]
    assert '<select id="networth-tracked"' in form
    assert '<option value="without" selected>Sans</option>' in form
    assert 'tracked: pivotEl("networth-tracked").value' in _js("reports.js")


def test_networth_view_has_the_account_filters_of_the_pivot():
    """Same lists, in the same order, and the same groupings."""
    body = _page()
    networth = body[body.index('id="networth-form"'):]
    networth = networth[:networth.index("</form>")]
    pivot = body[body.index('id="pivot-form"'):body.index('id="networth-form"')]
    lists = ("Comptes", "Personnes", "Types de compte", "Disponibilités")
    for form in (pivot, networth):
        places = [form.index(f"<summary>{name} <span") for name in lists]
        assert places == sorted(places)
    assert '<option value="account_type">Type de compte</option>' in networth


def test_the_categories_export_is_named_with_the_local_day():
    """Just after midnight in France the file was named with the day before (UTC)."""
    out = run_scenario(r"""
    let link;
    const page = makePage({
        // 00:30 on 1 January, local time: still 31 December in UTC.
        Date: class extends Date {
            constructor() { super(2026, 0, 1, 0, 30); }
            toISOString() { return "2025-12-31T23:30:00.000Z"; }
        },
        URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} },
        api: { exportCategories: async () => ({}), loadPreference() {}, savePreference() {} },
        activity: { track: (promise) => promise },
    });
    const create = page.document.createElement;
    page.document.createElement = (tag) => { const node = create(tag); if (tag === "a") link = node; return node; };
    page.load(`${JS}/categories.js`);
    await page.window.exportCategoriesFile();
    return link.download;
    """)
    assert out == "categories-2026-01-01.csv"
