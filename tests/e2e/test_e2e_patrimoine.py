"""The Etats net worth view and the Summary show the same net worth (C-260)."""

import re
from datetime import date, timedelta

import pytest

from tests.e2e.conftest import open_tab, settled


def _amount(text: str) -> float:
    """Number of a displayed French amount ("1 234,50 €" -> 1234.5)."""
    return float(re.sub(r"[^0-9,\-]", "", text.replace("\u2212", "-")).replace(",", "."))


def _last_total(page) -> float:
    """Total of the last row of the net worth table."""
    return _amount(page.locator("#networth-table tbody tr").last.locator("td.amount").last.inner_text())


def _month_step(page) -> None:
    """Choose the month ends: the table of the tests below."""
    with page.expect_response(lambda r: "/reports/net-worth?" in r.url and "step=month" in r.url):
        page.select_option("#networth-step", "month")


def test_networth_view_matches_the_summary_until_tracked_accounts_are_included(page, server, tmp_path):
    created = server["client"].post("/accounts", json={
        "name": "E2E commun", "type": "courant", "opening_date": "2024-01-01", "opening_balance": 5000,
        "tracked_separately": True})
    assert created.status_code in (200, 201), created.text
    try:
        summary = server["client"].get("/summary").json()["total_net_worth"]
        open_tab(page, "etats")
        with page.expect_response(lambda r: "/reports/net-worth" in r.url):
            page.click("#etats-view-networth")
        _month_step(page)
        page.wait_for_selector("#networth-table tbody td.amount")
        assert abs(_last_total(page) - summary) < 0.011
        before = page.locator("#networth-table tbody tr").last.locator("td.amount").last.text_content()
        page.select_option("#networth-tracked", "with")
        page.wait_for_function(
            "before => [...document.querySelectorAll('#networth-table tbody tr:last-child td.amount')].pop().textContent !== before",
            arg=before)
        assert abs(_last_total(page) - summary - 5000) < 0.011
        page.select_option("#networth-tracked", "only")
        settled(page)
        assert _last_total(page) == 5000
        assert page.locator("#networth-counted summary").inner_text() == "1 compte compté"
        page.screenshot(path=str(tmp_path / "patrimoine.png"))
    finally:
        server["client"].delete(f"/accounts/{created.json()['id']}")


def test_the_networth_view_is_read_again_after_the_data_changed(page, server):
    """It was read once: after an import it kept the old total until a reload of the page."""
    client = server["client"]
    account = client.post("/accounts", json={"name": "E2E ajout", "type": "courant", "opening_date": "2024-01-01"}).json()
    try:
        open_tab(page, "etats")
        page.click("#etats-view-networth")
        _month_step(page)
        page.wait_for_selector("#networth-table tbody td.amount")
        before = _last_total(page)
        open_tab(page, "comptes")
        created = client.post("/transactions", json={"account_id": account["id"], "date": date.today().isoformat(),
                                                     "amount": 1234, "payee": "E2E virement"})
        assert created.status_code in (200, 201), created.text
        open_tab(page, "etats")
        settled(page)
        assert abs(_last_total(page) - before - 1234) < 0.011
    finally:
        for row in client.get(f"/accounts/{account['id']}/transactions").json():
            client.delete(f"/transactions/{row['id']}")
        client.delete(f"/accounts/{account['id']}")


# ---- Day by day ----

TODAY = date.today()


def _ago(days: int) -> date:
    return TODAY - timedelta(days=days)


@pytest.fixture
def account(server):
    """An account of 1000 with three operations 100, 50 and 10 days ago."""
    client = server["client"]
    created = client.post("/accounts", json={"name": "E2E jour", "type": "courant", "opening_balance": 1000,
                                             "opening_date": _ago(2000).isoformat()}).json()
    for days, amount, payee in ((100, -100, "Loyer"), (50, 300, "Prime"), (10, -25.5, "Courses")):
        answer = client.post("/transactions", json={"account_id": created["id"], "date": _ago(days).isoformat(),
                                                    "amount": amount, "payee": f"E2E {payee}"})
        assert answer.status_code in (200, 201), answer.text
    yield created
    for row in client.get(f"/accounts/{created['id']}/transactions").json():
        client.delete(f"/transactions/{row['id']}")
    client.delete(f"/accounts/{created['id']}")


def _show_account(page, account) -> None:
    """Open the view on this account alone, day by day."""
    open_tab(page, "etats")
    page.click("#etats-view-networth")
    if page.input_value("#networth-step") != "day":
        page.select_option("#networth-step", "day")
    settled(page)
    _open_list(page, "accounts")
    with page.expect_response(lambda r: "/net-worth/operations" in r.url and f"account_ids={account['id']}" in r.url):
        page.check(f"#networth-accounts input[value='{account['id']}']")
    settled(page)
    _open_list(page, "accounts")


def _open_list(page, name: str) -> None:
    """Open, or close, one of the filter lists."""
    page.locator(f"#networth-view details.pivot-multi:has(#networth-{name}) summary").click()


def _tick(page, name: str, value) -> None:
    """Tick a box of a filter list and wait for the curve."""
    _open_list(page, name)
    with page.expect_response(lambda r: "/reports/net-worth?" in r.url):
        page.check(f"#networth-{name} input[value='{value}']")
    settled(page)
    _open_list(page, name)


def _rows(page) -> list[list[str]]:
    """Texts of the listed operations, without the thousands spaces."""
    return page.evaluate("""() => [...document.querySelectorAll("#networth-operations-tbody tr")]
        .map((tr) => [...tr.cells].map((td) => td.textContent.replace(/[\\s\\u202f\\u00a0]+/g, " ")))""")


def _x_of(page, day: date) -> tuple[float, float]:
    """Position on the page of a day of the curve, half way up."""
    box = page.evaluate("""(ms) => {
        const canvas = document.getElementById("networth-chart");
        canvas.scrollIntoView({ block: "center" });
        const chart = Chart.getChart(canvas);
        const rect = canvas.getBoundingClientRect();
        return [rect.left + chart.scales.x.getPixelForValue(ms),
                rect.top + (chart.chartArea.top + chart.chartArea.bottom) / 2];
    }""", (day - date(1970, 1, 1)).days * 86400000)
    return box[0], box[1]


def _zoom(page, start: date, end: date) -> None:
    """Draw a zone on the curve with the mouse."""
    x1, y = _x_of(page, start)
    x2, _ = _x_of(page, end)
    page.mouse.move(x1, y)
    page.mouse.down()
    page.mouse.move((x1 + x2) / 2, y, steps=4)
    page.mouse.move(x2, y, steps=4)
    with page.expect_response(lambda r: "/net-worth/operations" in r.url):
        page.mouse.up()
    settled(page)


def test_the_change_is_the_same_by_day_and_by_month(page, account, tmp_path):
    """C-332: by month the first row is already a month end, the change starts the evening before."""
    _show_account(page, account)
    page.fill("#networth-date-from", _ago(100).isoformat())
    with page.expect_response(lambda r: "/net-worth/operations" in r.url):
        page.click("#networth-form button[type='submit']")
    settled(page)
    assert _amount(page.locator("#networth-change").inner_text()) == 174.5
    _month_step(page)
    settled(page)
    assert page.locator("#networth-month-start-label").inner_text() == f"Solde au {_ago(101):%d/%m/%Y}"
    figures = [_amount(page.locator(f"#networth-month-{name}").inner_text()) for name in ("start", "end", "change")]
    assert figures == [1000, 1174.5, 174.5]
    assert page.locator("#networth-month-change").inner_text().startswith("+")
    page.locator("#networth-table-card").scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / "mois.png"))


def test_an_account_day_by_day_lists_its_operations_with_the_balance(page, account, tmp_path):
    _show_account(page, account)
    day = lambda days: _ago(days).strftime("%d/%m/%Y")  # noqa: E731
    assert _rows(page) == [
        [day(100), "E2E Loyer", "E2E jour", "-100,00", "900,00"],
        [day(50), "E2E Prime", "E2E jour", "300,00", "1 200,00"],
        [day(10), "E2E Courses", "E2E jour", "-25,50", "1 174,50"]]
    assert _amount(page.locator("#networth-initial-balance").inner_text()) == 1000
    assert _amount(page.locator("#networth-final-balance").inner_text()) == 1174.5
    assert page.locator("#networth-table-card").is_hidden()
    drawn = page.evaluate("""() => {
        const { data, options } = Chart.getChart("networth-chart");
        const values = data.datasets[0].data;
        return [data.datasets.length, values.at(-1).y, values.at(-51).y, values.at(-52).y];
    }""")
    assert drawn == [1, 1174.5, 1200, 900]
    page.screenshot(path=str(tmp_path / "jour.png"), full_page=True)


def test_a_zone_of_the_curve_narrows_the_list_and_the_export(page, account):
    _show_account(page, account)
    assert page.locator("#networth-zoom-reset").is_hidden()
    _zoom(page, _ago(80), _ago(30))
    assert [row[1] for row in _rows(page)] == ["E2E Prime"]
    assert _amount(page.locator("#networth-initial-balance").inner_text()) == 900
    assert _amount(page.locator("#networth-final-balance").inner_text()) == 1200
    with page.expect_download() as download:
        page.click("#networth-export")
    assert re.fullmatch(r"patrimoine_\d{4}-\d\d-\d\d_\d{4}-\d\d-\d\d\.csv", download.value.suggested_filename)
    lines = download.value.path().read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "Date;Libellé;Compte;Montant;Solde"
    assert [line.split(";")[1] for line in lines[1:]] == ["Solde initial", "E2E Prime", "Solde de fin"]
    # Back from another tab: the same zone, read again.
    open_tab(page, "comptes")
    settled(page)
    open_tab(page, "etats")
    settled(page)
    assert [row[1] for row in _rows(page)] == ["E2E Prime"]
    page.click("#networth-zoom-reset")
    settled(page)
    assert len(_rows(page)) == 3
    assert page.locator("#networth-zoom-reset").is_hidden()


def test_the_wheel_zooms_with_ctrl_only(page, account):
    _show_account(page, account)
    span = "() => { const { x } = Chart.getChart('networth-chart').scales; return x.max - x.min; }"
    whole = page.evaluate(span)
    page.mouse.move(*_x_of(page, _ago(50)))
    page.mouse.wheel(0, -200)
    page.wait_for_timeout(300)
    assert page.evaluate(span) == whole
    page.mouse.move(*_x_of(page, _ago(50)))
    page.keyboard.down("Control")
    page.mouse.wheel(0, -200)
    page.keyboard.up("Control")
    page.wait_for_function(f"whole => ({span})() < whole", arg=whole)
    page.locator("#networth-zoom-reset").wait_for(state="visible")


def test_a_click_on_a_day_shows_its_operations(page, account):
    _show_account(page, account)
    x, y = _x_of(page, _ago(50))
    with page.expect_response(lambda r: "/net-worth/operations" in r.url and "day=" in r.url):
        page.mouse.click(x, y)
    settled(page)
    assert "E2E Prime" in page.locator("#networth-operations tr.networth-operations-day").inner_text()
    assert page.locator("#networth-zoom-reset").is_hidden()


def test_the_step_is_remembered_and_the_months_keep_their_table(page, server, account):
    try:
        _show_account(page, account)
        _month_step(page)
        page.wait_for_selector("#networth-table tbody td.amount")
        assert _last_total(page) == 1174.5
        assert page.locator("#networth-operations-card").is_hidden()
        page.reload()
        open_tab(page, "etats")
        page.click("#etats-view-networth")
        page.wait_for_selector("#networth-table tbody td.amount")
        assert page.input_value("#networth-step") == "month"
    finally:
        server["client"].put("/settings/ui.networth_step", json={"value": "day"})


def test_the_filters_of_the_pivot_choose_the_accounts(page, server, tmp_path):
    """A child whose accounts are all tracked separately: a person, then a type, then all cleared."""
    client = server["client"]
    person = client.post("/persons", json={"name": "E2E enfant"}).json()
    accounts = [client.post("/accounts", json={
        "name": f"E2E {kind}", "type": kind, "opening_date": "2024-01-01", "opening_balance": balance,
        "person_id": person["id"], "tracked_separately": True}).json()
        for kind, balance in (("epargne", 100), ("assurance_vie", 7000))]
    counted = lambda: page.locator("#networth-counted summary").inner_text()  # noqa: E731
    final = lambda: _amount(page.locator("#networth-final-balance").inner_text())  # noqa: E731
    try:
        open_tab(page, "etats")
        page.click("#etats-view-networth")
        if page.input_value("#networth-step") != "day":
            page.select_option("#networth-step", "day")
        settled(page)
        everyone, whole = counted(), final()
        assert page.locator("#networth-clear").is_hidden()
        _tick(page, "persons", person["id"])
        assert (counted(), final()) == ("2 comptes comptés", 7100)
        assert page.locator("#networth-tracked").is_disabled()
        page.locator("#networth-counted summary").click()
        assert page.locator("#networth-counted li").all_inner_texts() == ["E2E epargne", "E2E assurance_vie"]
        page.locator("#networth-counted summary").click()
        # The Comptes list only offers the accounts of the person.
        shown = page.evaluate("""() => [...document.querySelectorAll("#networth-accounts label.pivot-check")]
            .filter((label) => !label.hidden).map((label) => label.textContent.trim()).sort()""")
        assert shown == ["E2E assurance_vie", "E2E epargne"]
        # Grouping chosen by hand: the lists of types and persons leave it alone.
        page.select_option("#networth-group-by", "account_type")
        settled(page)
        labels = page.evaluate("() => Chart.getChart('networth-chart').data.datasets.map((d) => d.label)")
        assert labels == ["Assurance vie", "Livret / épargne disponible", "Total"]
        _tick(page, "account-types", "epargne")
        assert (counted(), final()) == ("1 compte compté", 100)
        assert page.input_value("#networth-group-by") == "account_type"
        page.screenshot(path=str(tmp_path / "filtres.png"))
        _tick(page, "availabilities", "debt")
        assert (counted(), final()) == ("Aucun compte compté", 0)
        with page.expect_response(lambda r: "/reports/net-worth?" in r.url):
            page.click("#networth-clear")
        settled(page)
        assert (counted(), final()) == (everyone, whole)
        assert page.locator("#networth-clear").is_hidden() and page.locator("#networth-tracked").is_enabled()
        assert page.input_value("#networth-group-by") == "total"
    finally:
        for account in accounts:
            client.delete(f"/accounts/{account['id']}")
        client.delete(f"/persons/{person['id']}")
