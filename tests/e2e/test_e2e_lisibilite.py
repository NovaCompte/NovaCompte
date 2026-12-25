"""Table readability rules in a real browser.

Computed styles are compared with the colour a probe element gets from the same CSS value, so
the tests follow the tokens of the current theme instead of hard-coding colours.
"""

import pytest

from tests.e2e.conftest import open_tab

CONTRAST_JS = """(selector) => {
    const element = document.querySelector(selector);
    const style = getComputedStyle(element);
    const channels = (value) => {
        const numbers = value.match(/[\\d.]+/g).map(Number);
        // "color(srgb r g b)" gives 0..1 channels, "rgb(r, g, b)" gives 0..255.
        return value.startsWith("color(") ? numbers.slice(0, 3) : numbers.slice(0, 3).map((n) => n / 255);
    };
    const luminance = (value) => {
        const [r, g, b] = channels(value).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const a = luminance(style.color);
    const b = luminance(style.backgroundColor);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}"""


def resolved(page, color: str) -> str:
    """Computed background colour of a probe painted with `color` (a CSS value such as var(--panel3))."""
    return page.evaluate(
        """(color) => {
            const probe = document.createElement("div");
            probe.style.background = color;
            document.body.appendChild(probe);
            const value = getComputedStyle(probe).backgroundColor;
            probe.remove();
            return value;
        }""",
        color,
    )


def contrast(page, selector: str) -> float:
    """WCAG contrast ratio between the text and the background of the first element matching selector."""
    return page.evaluate(CONTRAST_JS, selector)


def style(locator, prop: str) -> str:
    """One computed style property of the first element of a locator."""
    return locator.first.evaluate(f"(e) => getComputedStyle(e).{prop}")


def run_report(page, columns: str) -> None:
    """Etats tab: income and expenses of the last 12 months by category, with the given columns."""
    open_tab(page, "etats")
    page.select_option("#pivot-period", "last_12_months")
    page.select_option("#pivot-direction", "all")
    page.select_option("#pivot-rows", "category_tree")
    page.select_option("#pivot-columns", columns)
    page.get_by_role("button", name="Générer").click()
    # The tab runs a report of its own when it opens. The click sets #pivot-meta to
    # "Calcul en cours..." until this run is drawn; the header then has Libelle, Total,
    # Moy. mensuelle and Nombre, plus the period columns when there are some.
    wanted = "=== 4" if columns == "none" else "> 4"
    page.wait_for_function("() => document.getElementById('pivot-meta').textContent !== 'Calcul en cours...'"
                           f" && document.querySelectorAll('#pivot-table thead th').length {wanted}"
                           " && document.querySelector('#pivot-table tfoot td')")


def test_etats_table_follows_the_reading_rules(page):
    run_report(page, "month")
    t = "#pivot-table"
    texts = page.locator(f"{t} tbody td.amount").all_inner_texts()
    assert texts and "0,00" not in [text.strip() for text in texts]
    assert style(page.locator(f"{t} thead th"), "borderBottomWidth") == "2px"
    first_label = page.locator(f"{t} tbody.pivot-section-income tr.pivot-row td.pivot-label")
    assert style(first_label, "borderLeftWidth") == "4px"
    assert style(first_label, "borderLeftColor") == resolved(page, "var(--zone-inc)")
    total_row = page.locator(f"{t} tr.pivot-section-total")
    assert style(total_row.locator("td"), "backgroundColor") == resolved(page, "var(--panel3)")
    assert style(total_row.locator("td.pivot-total"), "fontWeight") == "700"
    assert style(page.locator(f"{t} tfoot td"), "borderTopWidth") == "18px"


def test_table_is_as_wide_as_its_columns(page):
    run_report(page, "none")
    table, box = page.locator("#pivot-table").evaluate(
        "(e) => [e.getBoundingClientRect().width, e.parentElement.getBoundingClientRect().width]")
    assert table < 0.8 * box


def test_tinted_rows_stay_readable_and_opaque_in_both_themes(page):
    run_report(page, "month")
    even = "#pivot-table tbody.pivot-section-expense tr.pivot-row:nth-child(even)"
    for theme in ("light", "dark"):
        page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        assert contrast(page, f"{even} td.pivot-label") >= 4.5, theme
        assert contrast(page, f"{even} td.amount") >= 4.5, theme
        background = style(page.locator(f"{even} td.pivot-label"), "backgroundColor")
        assert "/ 0." not in background and not background.startswith("rgba"), (theme, background)


def test_rows_alternate_after_expanding_a_category(page):
    run_report(page, "month")
    page.locator("#pivot-table tbody.pivot-section-expense .pivot-caret").first.click()
    page.wait_for_selector("#pivot-table tbody.pivot-section-expense tr.pivot-row.level-1")
    rows = page.locator("#pivot-table tbody.pivot-section-expense tr.pivot-row")
    levels = rows.evaluate_all("(rows) => rows.slice(0, 4).map((r) => r.classList.contains('level-1'))")
    assert any(levels), "the expanded sub-categories must be among the checked lines"
    page.mouse.move(0, 0)  # the caret click leaves the pointer on a line, which hover repaints
    cells = page.locator("#pivot-table tbody.pivot-section-expense tr.pivot-row td.pivot-label")
    colors = cells.evaluate_all("(cells) => cells.slice(0, 4).map((c) => getComputedStyle(c).backgroundColor)")
    assert colors[0] != colors[1] and colors[0] == colors[2] and colors[1] == colors[3], colors


def test_blank_zero_cell_still_opens_the_detail(page):
    run_report(page, "month")
    blank = page.locator("#pivot-table tbody td.pivot-zero").first
    assert blank.inner_text() == ""
    blank.click()
    page.wait_for_selector("#pivot-detail:not([hidden])")


def test_dashboard_table_block_has_the_same_marks(page, server):
    created = server["client"].post("/dashboard/blocks", json={
        "report": {"name": "E2E lisibilite", "config": {"period": "last_12_months", "direction": "all",
                                                         "rows": "category_tree", "columns": "month"}},
        "display": "table", "width": "full"})
    assert created.status_code == 201, created.text
    block = created.json()["id"]
    try:
        open_tab(page, "summary")
        t = f".dash-block[data-block-id='{block}'] table"
        page.wait_for_selector(f"{t} tfoot td")
        assert style(page.locator(f"{t} tfoot td"), "borderTopWidth") == "18px"
        assert style(page.locator(f"{t} tr.pivot-section-total td"), "backgroundColor") == resolved(page, "var(--panel3)")
    finally:
        server["client"].delete(f"/dashboard/blocks/{block}")


def test_networth_total_column_is_tinted(page):
    open_tab(page, "etats")
    page.click("#etats-view-networth")
    page.select_option("#networth-step", "month")
    page.select_option("#networth-group-by", "account")
    page.locator("#networth-form").get_by_role("button", name="Afficher").click()
    page.wait_for_selector("#networth-table td.networth-total")
    cell = page.locator("#networth-table td.networth-total")
    assert style(cell, "backgroundColor") == resolved(page, "var(--accent-soft-solid)")
    assert style(cell, "borderLeftWidth") == "2px"
    texts = page.locator("#networth-table tbody td.amount").all_inner_texts()
    assert texts and "0,00" not in [text.strip() for text in texts]


def test_placements_total_row_is_marked(page):
    open_tab(page, "placements")
    page.locator("#tab-placements").get_by_role("button", name="Rendements", exact=True).click()
    page.wait_for_selector(".placements-total td")
    row = page.locator(".placements-total td")
    assert style(row, "backgroundColor") == resolved(page, "var(--panel3)")
    assert style(row, "fontWeight") == "700"


@pytest.mark.parametrize("tab, table", [("transactions", "#transactions-table"), ("regles", "#rules-table"),
                                        ("regles", "#payees-table")])
def test_lists_follow_the_reading_rules(page, tab, table):
    open_tab(page, tab)
    page.wait_for_selector(f"{table} tbody tr:nth-child(2)", state="attached")
    assert style(page.locator(f"{table} thead th"), "borderBottomWidth") == "2px"
    first_cells = page.locator(f"{table} tbody tr td:first-child")
    assert style(first_cells.nth(0), "backgroundColor") != style(first_cells.nth(1), "backgroundColor")
    for theme in ("light", "dark"):
        page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        assert contrast(page, f"{table} tbody tr:nth-child(2) td:first-child") >= 4.5, theme


def test_side_figures_of_total_lines_stay_readable(page):
    """Moy. mensuelle and Nombre on Total and Solde lines: on the grey band, not in muted grey."""
    run_report(page, "month")
    page.evaluate("document.documentElement.dataset.theme = 'light'")
    side = "#pivot-table tr.pivot-section-total td.pivot-sum:not(.pivot-total)"
    assert contrast(page, side) >= 4.5
    assert contrast(page, "#pivot-table tfoot td.count") >= 4.5
