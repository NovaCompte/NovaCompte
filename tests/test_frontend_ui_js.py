"""Shared helpers (frontend/js/ui.js, sortable.js) run in Node: what every screen relies on."""

from tests.js_runner import run_scenario


def test_an_amount_typed_the_french_way_is_read_and_anything_else_is_refused():
    """Spaces of every kind (narrow no-break included), comma, signs; never a wrong number."""
    out = run_scenario(r"""
    const page = makePage();
    page.load(`${JS}/ui.js`);
    const typed = ["1 234,56", "1\u202f234,56", "1\u00a0234.5", "\u221212,3", "-12,30", "+5", ",5", "12,",
        "", "  ", "1.234,56", "12,3,4", "12 \u20ac", "1e3", "0x10", "Infinity"];
    return typed.map((text) => page.window.ui.parseAmount(text));
    """)
    assert out == [1234.56, 1234.56, 1234.5, -12.3, -12.3, 5, 0.5, 12] + [None] * 8


def test_the_age_of_an_account_is_counted_in_calendar_days():
    """Levels change after 7 and 30 days; a date after today reads as today."""
    out = run_scenario(r"""
    const page = makePage({ Date: class extends Date {
        constructor(...args) { super(...(args.length ? args : [2026, 2, 30, 23, 59])); }
    } });
    page.load(`${JS}/ui.js`);
    const dates = ["2026-04-02", "2026-03-30", "2026-03-29", "2026-03-23", "2026-03-22", "2026-02-28",
        "2026-02-27", "2025-12-30", "2024-03-01", null];
    return dates.map((date) => { const info = page.window.ui.freshness(date); return [info.age, info.level]; });
    """)
    assert out == [
        ["aujourd'hui", "ok"], ["aujourd'hui", "ok"], ["hier", "ok"], ["il y a 7 j", "ok"],
        ["il y a 8 j", "warn"], ["il y a 30 j", "warn"], ["il y a 31 j", "err"], ["il y a 3 mois", "err"],
        ["il y a 2 ans", "err"], ["aucune opération", None],
    ]


def test_a_clicked_column_sorts_amounts_and_dates_by_value_not_by_text():
    """Largest and newest first at the first click, then reversed; "-1 234,50 €" is a number."""
    out = run_scenario(r"""
    const { Element } = require(JS + "/../../tests/frontend_dom.js");
    const page = makePage();
    page.load(`${JS}/ui.js`);
    page.load(`${JS}/sortable.js`);
    const cell = (tag, text) => { const node = new Element(tag); node.textContent = text; return node; };
    const headers = [["Date", "date"], ["Montant", "number"]].map(([label, type]) => {
        const th = cell("th", label);
        th.dataset.sortType = type;
        th.querySelector = () => th.children[0] ?? null;
        return th;
    });
    const rows = [["02/01/2026", "9,00 \u20ac"], ["01/02/2026", "-1\u202f234,50 \u20ac"], ["31/12/2025", "100,00 \u20ac"]]
        .map((values) => { const row = new Element("tr"); row.cells = values.map((value) => cell("td", value)); return row; });
    const body = { rows, append(...sorted) { this.rows = sorted; } };
    const table = { tBodies: [body], tHead: { rows: [{ cells: headers }], querySelectorAll: () => headers } };
    page.window.sortableTable(table);
    const column = (index) => body.rows.map((row) => row.cells[index].textContent.replace(/[\u00a0\u202f]/g, " "));
    const out = [];
    headers[1].children[0].click(); out.push(column(1));
    headers[1].children[0].click(); out.push(column(1));
    headers[0].children[0].click(); out.push(column(0));
    out.push(headers.map((th) => th.getAttribute("aria-sort")));
    return out;
    """)
    assert out == [
        ["100,00 €", "9,00 €", "-1 234,50 €"],
        ["-1 234,50 €", "9,00 €", "100,00 €"],
        ["01/02/2026", "02/01/2026", "31/12/2025"],
        ["descending", "none"],
    ]
