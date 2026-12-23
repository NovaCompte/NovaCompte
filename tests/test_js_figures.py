"""Amounts and percentages read or written by the screens (frontend/js), run with Node."""

from tests.jsdom_mini import run


def test_statement_balance_accepts_the_typographic_minus():
    """A negative balance pasted from a bank page left "Terminer" disabled."""
    result = run(r"""
    const env = makeEnv({
        api: { reconcileState: async () => ({ reconciled_balance: -1234.5, items: [], last_reconciliation: null }) },
        ui: {}, transactionsUi: { formatAmount: (value) => value.toFixed(2) },
    });
    env.loadPage(js("../index.html"));
    env.load(js("reconcile.js"));
    env.ready();
    env.load(js("ui.js"));
    const get = (id) => env.document.getElementById(id);
    const account = get("transactions-account-select");
    account.innerHTML = '<option value="1">Courant</option>';
    get("reconcile-start").click();
    await settle();
    get("reconcile-statement-balance").value = "\u22121\u202f234,50";
    get("reconcile-statement-balance").fire("input");
    return [get("reconcile-difference").textContent, get("reconcile-finish").disabled];
    """)
    assert result == ["0.00", False]


def test_percentage_changes_use_the_french_decimal_comma():
    texts = run(r"""
    const env = makeEnv();
    env.load(js("pivot.js"));
    return [12.5, -3, null].map((value) => env.window.pivotPercentCell(value).textContent);
    """)
    assert texts == ["+12,5 %", "-3,0 %", "-"]


def test_key_figure_change_of_a_balance_and_from_a_zero_period():
    """A balance report computes its change on the client: no percentage out of a zero period."""
    texts = run(r"""
    const env = makeEnv({ ui: { money: (value) => `${value}`, date: String } });
    env.load(js("charts.js"));
    const draw = (total, previous) => {
        const box = env.document.createElement("div");
        env.window.charts.renderKpi(box, { grand_total: total, compare: { grand_total: previous, start: "a", end: "b" } },
            { section: "balance" });
        const delta = box.querySelector(".kpi-delta");
        return [delta.textContent, delta.classList.contains("negative")];
    };
    return [draw(-50, -40), draw(25, 0), draw(30.3, 20.1)];
    """)
    assert texts == [["-10 (-25,0 %)", True], ["+25", False], ["+10.2 (+50,7 %)", False]]


def test_reconciliation_adds_cents_without_float_drift():
    """0,10 + 0,20 ticked against a statement of 0,30 must close the reconciliation."""
    result = run(r"""
    const items = [1, 2].map((id) => ({ id, amount: id / 10, date: "d", payee: "p", cleared_status: "cleared" }));
    const env = makeEnv({
        api: { reconcileState: async () => ({ reconciled_balance: 0, items, last_reconciliation: null }) },
        ui: {}, transactionsUi: { formatAmount: (value) => value.toFixed(2) },
    });
    env.loadPage(js("../index.html"));
    env.load(js("reconcile.js"));
    env.ready();
    env.load(js("ui.js"));
    const get = (id) => env.document.getElementById(id);
    get("transactions-account-select").innerHTML = '<option value="1">Courant</option>';
    get("reconcile-start").click();
    await settle();
    get("reconcile-statement-balance").value = "0,30";
    get("reconcile-statement-balance").fire("input");
    return [get("reconcile-cleared-total").textContent, get("reconcile-finish").disabled];
    """)
    assert result == ["0.30", False]
