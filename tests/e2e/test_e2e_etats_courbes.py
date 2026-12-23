"""Etats tab in a real browser: the "Depenses et revenus" choice of the curves.

On the demo base (scripts/make_demo.py, two years of operations), a report by month draws, in
the Courbe display, the income, expenses and balance curves, the balance filled down to zero.
"""

from playwright.sync_api import expect

from tests.e2e.conftest import open_tab


def chart_datasets(page) -> list[dict]:
    """Label, first values and fill of each dataset drawn on the Etats chart."""
    return page.evaluate(
        """() => Chart.getChart(document.getElementById("pivot-chart")).data.datasets.map((set) => ({
            label: set.label, data: set.data, fill: set.fill,
        }))"""
    )


def test_line_draws_income_expenses_and_balance(page):
    open_tab(page, "etats")
    page.select_option("#pivot-period", "last_12_months")
    page.select_option("#pivot-columns", "month")
    page.get_by_role("button", name="Générer").click()
    expect(page.locator("#pivot-visual")).to_be_visible()

    page.select_option("#pivot-display", "line")
    section = page.locator("#pivot-section")
    expect(section.locator("option[value='both']")).to_be_enabled()
    page.select_option("#pivot-section", "both")

    datasets = chart_datasets(page)
    assert [item["label"] for item in datasets] == ["Revenus", "Dépenses", "Solde"]
    income, expense, balance = (item["data"] for item in datasets)
    assert len(income) == 12
    assert all(value >= 0 for value in expense)
    assert balance == [round(i - e, 2) for i, e in zip(income, expense)]
    assert datasets[2]["fill"]["target"] == "origin"

    # Stacked areas cannot draw it: the choice goes away and the expenses come back.
    page.select_option("#pivot-display", "area")
    expect(section.locator("option[value='both']")).to_be_disabled()
    expect(section).to_have_value("expense")
