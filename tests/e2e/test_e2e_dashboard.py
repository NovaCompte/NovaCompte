"""The dashboard in a real browser: edit mode, adding, moving, configuring and removing blocks.

The base is shared by the run: each test adds blocks and reports of its own and removes them, so
the demo layout is left as it was.
"""

import itertools

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, settled, toast

_numbers = itertools.count(1)


def blocks(server) -> list[dict]:
    """Blocks of the dashboard, in reading order."""
    return server["client"].get("/dashboard/blocks").json()


def reports(server) -> dict[str, dict]:
    """Saved reports, by name."""
    return {row["name"]: row for row in server["client"].get("/reports/pivot/saved").json()}


@pytest.fixture
def own_name(server):
    """A report name of its own; the report, and any block drawing it, is removed after the test."""
    name = f"E2E bloc {next(_numbers)}-{id(server)}"
    yield name
    for report_name, row in reports(server).items():
        if report_name.startswith(name):
            server["client"].delete(f"/reports/saved/{row['id']}?force=true")


def card(page, name: str):
    """The card of a block, by its title."""
    return page.locator("#dashboard-grid .dash-block", has=page.locator("h2", has_text=name))


def edit_dashboard(page) -> None:
    """Switch the Summary to edit mode."""
    open_tab(page, "summary")
    page.click("#dashboard-edit-toggle")
    expect(page.locator("#dashboard-add")).to_be_visible()


def add_new_report(page, name: str, display: str = "bars") -> None:
    """Add a block with a new report through the dialog."""
    page.click("#dashboard-add")
    page.select_option("#dashboard-add-source", "new")
    page.fill("#dashboard-add-name", name)
    page.select_option("#dashboard-add-display", display)
    page.click("#dashboard-add-submit")
    expect(card(page, name)).to_have_count(1)


def test_a_block_is_added_configured_moved_and_kept_after_a_reload(page, server, own_name):
    before = [block["id"] for block in blocks(server)]
    edit_dashboard(page)

    # Cancelled: nothing is created.
    page.click("#dashboard-add")
    page.select_option("#dashboard-add-source", "new")
    page.fill("#dashboard-add-name", own_name)
    page.click("#dashboard-add-cancel")
    expect(page.locator("#dashboard-add-dialog")).to_be_hidden()
    # Without a name: refused, the dialog stays open.
    page.click("#dashboard-add")
    page.select_option("#dashboard-add-source", "new")
    page.click("#dashboard-add-submit")
    assert "Donnez un nom" in toast(page)
    expect(page.locator("#dashboard-add-dialog")).to_be_visible()
    page.click("#dashboard-add-cancel")
    assert own_name not in reports(server) and [block["id"] for block in blocks(server)] == before

    add_new_report(page, own_name)
    added = blocks(server)[-1]
    assert (added["label"], added["display"], added["width"]) == (own_name, "bars", "half")
    mine = card(page, own_name)

    mine.get_by_role("combobox", name="Largeur").select_option("full")
    expect(mine).to_have_class("card flush dash-block w-full")
    mine.get_by_role("combobox", name="Partie de l'état").select_option("both")
    mine.get_by_role("checkbox").check()
    expect(mine.locator(".dash-period-total")).to_contain_text("Solde de la période")
    expect(mine.get_by_role("button", name="Déplacer après")).to_be_disabled()
    mine.get_by_role("button", name="Déplacer avant").click()
    expect(mine.get_by_role("button", name="Déplacer après")).to_be_enabled()

    saved = blocks(server)
    assert [block["id"] for block in saved] == before[:-1] + [added["id"], before[-1]]
    stored = next(block for block in saved if block["id"] == added["id"])
    assert stored["width"] == "full"
    assert stored["options"]["section"] == "both" and stored["options"]["show_period_total"] is True

    page.reload()
    open_tab(page, "summary")
    cards = page.locator("#dashboard-grid .dash-block")
    expect(cards).to_have_count(len(saved))
    expect(cards.nth(len(saved) - 2).locator("h2")).to_contain_text(own_name)
    expect(mine.locator(".dash-period-total")).to_be_visible()


def test_removing_a_block_keeps_or_deletes_its_report_as_asked(page, server, own_name):
    edit_dashboard(page)
    add_new_report(page, own_name, "table")

    card(page, own_name).get_by_role("button", name="Retirer ce bloc").click()
    page.click("#app-dialog-cancel")  # "Garder l'état"
    expect(card(page, own_name)).to_have_count(0)
    kept = reports(server)[own_name]
    assert all(block["saved_report_id"] != kept["id"] for block in blocks(server))

    # The report kept is offered again, this time as a saved one.
    page.click("#dashboard-add")
    page.select_option("#dashboard-add-source", "report")
    page.select_option("#dashboard-add-report", label=own_name)
    page.click("#dashboard-add-submit")
    expect(card(page, own_name)).to_have_count(1)
    card(page, own_name).get_by_role("button", name="Retirer ce bloc").click()
    page.click("#app-dialog-confirm")  # "Supprimer l'état"

    expect(card(page, own_name)).to_have_count(0)
    assert own_name not in reports(server)


@pytest.fixture
def person_block(server):
    """Put the built-in block "Par personne" back at its place and width after the test."""
    layout = blocks(server)
    person = next(block for block in layout if block["builtin_key"] == "by_person")
    yield person
    back = next((block for block in blocks(server) if block["builtin_key"] == "by_person"), None)
    if back is None:
        back = server["client"].post("/dashboard/blocks", json={"builtin_key": "by_person"}).json()
    server["client"].patch(f"/dashboard/blocks/{back['id']}", json={"width": person["width"]})
    order = [back["id"] if block["id"] == person["id"] else block["id"] for block in layout]
    assert server["client"].put("/dashboard/blocks/order", json={"block_ids": order}).status_code < 300


@pytest.mark.parametrize("reload_ends", ["during the removal", "after the removal"])
def test_a_block_removed_while_the_dashboard_reloads_can_be_put_back(page, person_block, reload_ends):
    """The reload read the blocks before the removal: its answer must not bring the block back."""
    edit_dashboard(page)
    page.evaluate("""() => {
        const { listDashboardBlocks, removeDashboardBlock } = window.api;
        window.api.listDashboardBlocks = async () => {
            window.api.listDashboardBlocks = listDashboardBlocks;
            const rows = await listDashboardBlocks();
            await new Promise((resolve) => { window.endReload = resolve; });
            return rows;
        };
        window.api.removeDashboardBlock = async (...args) => {
            await new Promise((resolve) => { window.endRemoval = resolve; });
            return removeDashboardBlock(...args);
        };
    }""")
    open_tab(page, "comptes")
    open_tab(page, "summary")
    page.wait_for_function("Boolean(window.endReload)")
    card(page, "Par personne").get_by_role("button", name="Retirer ce bloc").click()
    page.wait_for_function("Boolean(window.endRemoval)")

    if reload_ends == "during the removal":
        page.evaluate("document.getElementById('dashboard-grid').firstElementChild.dataset.old = '1'")
        page.evaluate("window.endReload()")
        expect(page.locator("#dashboard-grid [data-old]")).to_have_count(0)
        page.evaluate("window.endRemoval()")
        expect(card(page, "Par personne")).to_have_count(0)
    else:
        page.evaluate("window.endRemoval()")
        expect(card(page, "Par personne")).to_have_count(0)
        page.evaluate("window.endReload()")
    settled(page)
    expect(card(page, "Par personne")).to_have_count(0)
    page.click("#dashboard-add")
    page.select_option("#dashboard-add-source", "builtin", timeout=3000)
    page.select_option("#dashboard-add-builtin", "by_person", timeout=3000)


def test_a_built_in_block_is_removed_and_put_back(page, server, person_block):
    edit_dashboard(page)
    card(page, "Par personne").get_by_role("button", name="Retirer ce bloc").click()
    expect(card(page, "Par personne")).to_have_count(0)
    assert all(block["builtin_key"] != "by_person" for block in blocks(server))

    page.click("#dashboard-add")
    page.select_option("#dashboard-add-source", "builtin")
    page.select_option("#dashboard-add-builtin", "by_person")
    page.click("#dashboard-add-submit")

    expect(card(page, "Par personne")).to_have_count(1)
    assert blocks(server)[-1]["builtin_key"] == "by_person"


def test_the_title_of_a_block_opens_its_report(page, server, own_name):
    config = {"period": "year", "rows": "category", "columns": "none", "direction": "expense"}
    created = server["client"].post("/dashboard/blocks", json={"report": {"name": own_name, "config": config},
                                                              "display": "table"})
    assert created.status_code == 201, created.text
    open_tab(page, "summary")

    card(page, own_name).locator(".dash-title-link").click()

    page.wait_for_selector("#tab-etats.active")
    expect(page.locator("#pivot-favorite-name")).to_have_value(own_name)
    expect(page.locator("#pivot-rows")).to_have_value("category")
    expect(page.locator("#pivot-direction")).to_have_value("expense")
    # Listed although dashboard reports are hidden by default.
    expect(page.locator("#report-favorites-list")).to_contain_text(own_name)
    page.uncheck("#pivot-show-dashboard-reports")
