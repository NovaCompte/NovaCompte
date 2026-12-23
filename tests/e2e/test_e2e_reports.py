"""The Etats tab in a real browser: favourites, what is sent to the dashboard, CSV export, drill-down.

The base is shared by the run: each test works on its own account, payees and favourites, and
removes the favourites and dashboard blocks it created.
"""

import itertools
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, toast

_numbers = itertools.count(1)


def new_account_with_operations(server) -> tuple[dict, str]:
    """A new account holding one expense of 120,00 and one of 30,00 in October 2026, one in November.

    Returns the account and the prefix of its payees (no other operation of the base has it).
    """
    number = next(_numbers)
    client = server["client"]
    account = client.post("/accounts", json={
        "name": f"E2E etats {number}", "type": "courant", "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2026-01-01",
    }).json()
    prefix = f"E2E etat {number}"
    for day, amount, payee in (("2026-10-05", -120, "loyer"), ("2026-10-20", -30, "cantine"),
                               ("2026-11-12", -40, "cinema")):
        response = client.post("/transactions", json={
            "account_id": account["id"], "date": day, "amount": amount, "payee": f"{prefix} {payee}",
        })
        assert response.status_code in (200, 201), response.text
    return account, prefix


def favourites(server) -> dict[str, dict]:
    """Saved reports of the server, by name."""
    return {row["name"]: row for row in server["client"].get("/reports/pivot/saved").json()}


def blocks_of(server, report_id: int) -> list[dict]:
    """Dashboard blocks drawing a saved report."""
    return [row for row in server["client"].get("/dashboard/blocks").json() if row["saved_report_id"] == report_id]


@pytest.fixture
def own_name(server):
    """A favourite name of its own; the favourite and its blocks are removed after the test."""
    name = f"E2E favori {next(_numbers)}-{id(server)}"
    yield name
    for row in server["client"].get("/reports/pivot/saved").json():
        if row["name"].startswith(name):
            server["client"].delete(f"/reports/saved/{row['id']}?force=true")


def open_reports(page) -> None:
    """Show the Etats tab, once its first report is drawn."""
    open_tab(page, "etats")
    expect(page.locator("#pivot-export")).to_be_enabled()


def set_report(page, account: dict) -> None:
    """Fill the form for October and November 2026 on one account, by month, and generate."""
    page.select_option("#pivot-period", "custom")
    page.fill("#pivot-date-from", "2026-10-01")
    page.fill("#pivot-date-to", "2026-11-30")
    page.fill("#pivot-small-threshold", "0")
    page.locator("#pivot-form summary", has_text="Comptes").click()
    page.locator("#pivot-accounts label", has_text=account["name"]).locator("input").check()
    generate(page)


def generate(page) -> None:
    """Submit the form and wait for the answer to be drawn."""
    with page.expect_response(lambda response: response.url.endswith("/reports/pivot")):
        page.click('#pivot-form button[type="submit"]')


def total_line(page):
    """The "Total Dépenses" line of the pivot table."""
    return page.locator("#pivot-container tr.pivot-section-total", has_text="Total Dépenses")


def chip(page, name: str):
    """The chip of a favourite."""
    return page.locator("#report-favorites-list li.chip", has=page.locator(".chip-main", has_text=name))


def save_as(page, name: str) -> None:
    """Type a favourite name and save."""
    page.fill("#pivot-favorite-name", name)
    page.click("#pivot-save-favorite")


def test_a_favourite_comes_back_after_a_reload_and_is_overwritten_under_its_name(page, server, own_name):
    account, _prefix = new_account_with_operations(server)
    open_reports(page)

    page.click("#pivot-save-favorite")
    assert "Donnez un nom" in toast(page)

    set_report(page, account)
    save_as(page, own_name)
    expect(chip(page, own_name)).to_have_count(1)
    saved = favourites(server)[own_name]
    assert saved["config"]["account_ids"] == [account["id"]]
    assert (saved["config"]["date_from"], saved["config"]["date_to"]) == ("2026-10-01", "2026-11-30")

    page.reload()
    open_reports(page)
    chip(page, own_name).locator(".chip-main").click()
    expect(page.locator("#pivot-period")).to_have_value("custom")
    expect(page.locator("#pivot-date-from")).to_have_value("2026-10-01")
    expect(page.locator('#pivot-form [data-count-for="pivot-accounts"]')).to_have_text("1")
    expect(total_line(page).locator(".pivot-total")).to_contain_text("190,00")

    # Saving the loaded favourite under its name replaces it: no second one.
    page.fill("#pivot-date-to", "2026-10-31")
    page.click("#pivot-save-favorite")
    expect(page.locator("#app-toast")).to_contain_text("Favori mis à jour")
    assert favourites(server)[own_name]["id"] == saved["id"]
    assert favourites(server)[own_name]["config"]["date_to"] == "2026-10-31"
    assert [name for name in favourites(server) if name.startswith(own_name)] == [own_name]

    # Another name leaves the first one as it was.
    page.fill("#pivot-date-to", "2026-11-30")
    save_as(page, f"{own_name} bis")
    expect(chip(page, f"{own_name} bis")).to_have_count(1)
    assert favourites(server)[own_name]["config"]["date_to"] == "2026-10-31"


def test_a_favourite_on_the_dashboard_asks_before_it_changes_or_goes(page, server, own_name):
    account, _prefix = new_account_with_operations(server)
    open_reports(page)
    set_report(page, account)
    page.select_option("#pivot-display", "donut")
    page.fill("#pivot-favorite-name", own_name)
    page.click("#pivot-send-dashboard")
    expect(page.locator("#app-toast")).to_contain_text("masqué dans cette liste")

    saved = favourites(server)[own_name]
    [block] = blocks_of(server, saved["id"])
    assert (block["display"], block["width"]) == ("donut", "half")
    # Hidden so that it is not changed by accident.
    expect(chip(page, own_name)).to_have_count(0)
    page.check("#pivot-show-dashboard-reports")
    expect(chip(page, own_name)).to_contain_text("Tableau de bord")

    chip(page, own_name).locator(".chip-main").click()
    page.fill("#pivot-date-to", "2026-10-31")
    page.click("#pivot-save-favorite")
    expect(page.locator("#app-dialog")).to_be_visible()
    page.click("#app-dialog-cancel")
    assert favourites(server)[own_name]["config"]["date_to"] == "2026-11-30"
    page.click("#pivot-save-favorite")
    page.click("#app-dialog-confirm")
    expect(page.locator("#app-toast")).to_contain_text("Favori mis à jour")
    assert favourites(server)[own_name]["config"]["date_to"] == "2026-10-31"

    chip(page, own_name).locator(".chip-remove").click()
    expect(page.locator("#app-dialog-message")).to_contain_text("son bloc sera retiré aussi")
    page.click("#app-dialog-cancel")
    assert own_name in favourites(server)
    chip(page, own_name).locator(".chip-remove").click()
    page.click("#app-dialog-confirm")
    expect(chip(page, own_name)).to_have_count(0)
    assert own_name not in favourites(server)
    assert blocks_of(server, saved["id"]) == []
    page.uncheck("#pivot-show-dashboard-reports")


def test_a_loaded_favourite_put_on_the_dashboard_elsewhere_still_asks(page, server, own_name):
    account, _prefix = new_account_with_operations(server)
    open_reports(page)
    set_report(page, account)
    save_as(page, own_name)
    chip(page, own_name).locator(".chip-main").click()
    saved = favourites(server)[own_name]

    # The block is added from somewhere else (the dashboard dialog, or Claude) while loaded here.
    assert server["client"].post("/dashboard/blocks", json={"saved_report_id": saved["id"]}).status_code == 201
    open_tab(page, "summary")
    open_tab(page, "etats")
    page.check("#pivot-show-dashboard-reports")
    expect(chip(page, own_name)).to_contain_text("Tableau de bord")

    page.fill("#pivot-date-to", "2026-10-31")
    page.click("#pivot-save-favorite")

    expect(page.locator("#app-dialog")).to_be_visible()
    page.click("#app-dialog-cancel")
    assert favourites(server)[own_name]["config"]["date_to"] == "2026-11-30"
    page.uncheck("#pivot-show-dashboard-reports")


def test_a_favourite_deleted_elsewhere_can_be_saved_again(page, server, own_name):
    open_reports(page)
    save_as(page, own_name)
    chip(page, own_name).locator(".chip-main").click()
    assert server["client"].delete(f"/reports/saved/{favourites(server)[own_name]['id']}").status_code == 204
    open_tab(page, "summary")
    open_tab(page, "etats")
    expect(chip(page, own_name)).to_have_count(0)

    page.click("#pivot-save-favorite")

    # The list is redrawn once the save is done.
    expect(chip(page, own_name)).to_have_count(1)
    assert own_name in favourites(server)


def test_the_csv_export_holds_the_report_on_screen(page, server):
    account, _prefix = new_account_with_operations(server)
    open_reports(page)
    set_report(page, account)
    expect(total_line(page).locator(".pivot-total")).to_contain_text("190,00")
    # Changed but not generated: the file is the report shown, not the form.
    page.fill("#pivot-date-to", "2026-10-31")

    with page.expect_download() as download:
        page.click("#pivot-export")

    assert download.value.suggested_filename == "etat.csv"
    text = Path(download.value.path()).read_text(encoding="utf-8-sig")
    lines = {line.split(";")[0]: line.split(";")[1:] for line in text.splitlines()}
    assert lines["Libellé"][:3] == ["10/2026", "11/2026", "Total"], text
    assert lines["Total Dépenses"][:3] == ["150,00", "40,00", "190,00"], text
    assert lines["Solde"][:3] == ["-150,00", "-40,00", "-190,00"], text


def test_a_cell_lists_the_operations_behind_its_amount(page, server):
    account, prefix = new_account_with_operations(server)
    open_reports(page)
    set_report(page, account)
    october = total_line(page).locator("td.pivot-cell").first
    expect(october).to_contain_text("150,00")

    october.click()

    rows = page.locator("#pivot-detail-tbody tr")
    expect(rows).to_have_count(2)
    expect(page.locator("#pivot-detail-summary")).to_contain_text("2 lignes, total -150,00")
    expect(rows.filter(has_text=f"{prefix} loyer")).to_contain_text("-120,00")
    expect(rows.filter(has_text=f"{prefix} cinema")).to_have_count(0)
    page.click("#pivot-detail-close")
    expect(page.locator("#pivot-detail")).to_be_hidden()

    # By keyboard too, on the Total column.
    total_line(page).locator("td.pivot-total").press("Enter")
    expect(rows).to_have_count(3)
    expect(page.locator("#pivot-detail-title")).to_have_text("Total Dépenses / Total")
    # A new report closes the list of the old one.
    generate(page)
    expect(page.locator("#pivot-detail")).to_be_hidden()
