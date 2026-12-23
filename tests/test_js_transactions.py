"""Behaviour of the Transactions tab (frontend/js/transactions.js), run with Node."""

from tests.jsdom_mini import run

# The page elements the module reads, and a fake REST client that records the writes.
SETUP = r"""
const writes = [];
const waiting = [];
let rows = [];
let total = 0;
const offsets = [];
const api = {
    loadPreference() {}, savePreference() {},
    updateTransaction: (id, body) => new Promise((resolve, reject) => {
        writes.push(body);
        waiting.push({ resolve: () => resolve({ ...body, id, category_source: null }), reject });
    }),
    createTransaction: (body) => new Promise((resolve) => { writes.push(body); waiting.push({ resolve: () => resolve(body) }); }),
    listAccountTransactions: async (id, filters, page) => {
        offsets.push(page.offset);
        return { items: rows.slice(page.offset, page.offset + page.limit), total: rows.length };
    },
    listTransactionSplits: async () => { await new Promise((r) => setImmediate(r)); return []; },
    listAccounts: async () => [], listCategories: async () => [],
};
const ui = {
    amount: (value) => Number(value).toFixed(2),
    date: (value) => value,
    orderCategories: (list) => list.map((category) => ({ category, depth: 0 })),
    accountsMenuOrder: (list) => list,
    iconButton: (icon, label) => { const b = env.document.createElement("button"); b.title = label; return b; },
    parseAmount: (text) => Number(text),
    busy: async (button, action) => {
        if (button.getAttribute("aria-busy") === "true") return undefined;
        button.setAttribute("aria-busy", "true");
        try { return await action(); } finally { button.removeAttribute("aria-busy"); }
    },
};
const env = makeEnv({
    api, ui, periods: { range: () => null }, onTabShown() {}, activateTab() {},
    FormData: class { constructor(form) { this.form = form; } get(name) { return this.form.values[name] ?? ""; } },
});
for (const id of ["transactions-category-filter", "transactions-account-select", "transactions-period"]) env.add("select", id);
for (const id of ["transactions-search", "transactions-date-from", "transactions-date-to", "transactions-amount"]) env.add("input", id);
env.add("button", "transactions-reset-filters");
env.add("div", "transactions-pager");
const tbody = env.add("tbody", "transactions-tbody");
const chip = env.add("div", "transactions-import-filter");
env.add("span", "transactions-import-filter-label", chip);
env.load(js("transactions.js"));
const operation = { id: 7, account_id: 1, date: "2026-01-05", amount: -12, payee: "Ancien", memo: null,
    category_id: null, is_split: false, is_transfer: false, transfer_state: "none" };
const show = () => {
    const row = env.window.buildTransactionRow(operation, '<option value="">(sans catégorie)</option><option value="3">Courses</option>', false);
    tbody.appendChild(row);
    return row;
};
const field = (row, name) => row.querySelector(`[data-field="${name}"]`).tagName === "TD"
    ? row.querySelector(`input[data-field="${name}"]`) : row.querySelector(`[data-field="${name}"]`);
"""


def test_second_save_of_a_row_waits_and_keeps_the_first_value():
    """Each PUT sends every field: sent before the first answer, it put the old label back."""
    writes = run(SETUP + r"""
    const row = show();
    const payee = row.querySelector('input[data-field="payee"]');
    payee.value = "Nouveau";
    payee.fire("blur");
    const category = row.querySelector('select[data-field="category_id"]');
    category.value = "3";
    category.fire("change");
    await settle();
    while (waiting.length) { waiting.shift().resolve(); await settle(); }
    return writes;
    """)
    assert [(w["payee"], w["category_id"]) for w in writes] == [("Nouveau", None), ("Nouveau", 3)]


def test_refused_category_goes_back_to_the_saved_one():
    result = run(SETUP + r"""
    const row = show();
    const category = row.querySelector('select[data-field="category_id"]');
    category.value = "3";
    category.fire("change");
    await settle();
    waiting.shift().reject(new Error("Refusé"));
    await settle();
    return { shown: category.value, toast: env.toasts.at(-1) };
    """)
    assert result == {"shown": "", "toast": {"message": "Refusé", "isError": True}}


def test_emptied_label_is_sent_as_text_and_emptied_date_is_refused():
    """The server takes "" for a label but refuses null with an English 422 message."""
    result = run(SETUP + r"""
    const row = show();
    const payee = row.querySelector('input[data-field="payee"]');
    payee.value = "";
    payee.fire("blur");
    await settle();
    waiting.shift().resolve();
    await settle();
    const date = row.querySelector('input[data-field="date"]');
    date.value = "";
    date.fire("blur");
    await settle();
    return { writes, date: date.value, toast: env.toasts.at(-1) };
    """)
    assert [w["payee"] for w in result["writes"]] == [""]
    assert result["date"] == "2026-01-05"
    assert result["toast"]["isError"] is True


def test_page_emptied_by_a_deletion_falls_back_to_the_last_page():
    """Deleting the only row of the last page showed "no operation" though 100 remained."""
    result = run(SETUP + r"""
    rows = Array.from({ length: 101 }, (_, i) => ({ ...operation, id: i + 1 }));
    env.run("currentAccountId = 1; currentPage = 1;");
    await env.window.renderTransactionsTable();
    rows.pop();
    offsets.length = 0;
    await env.window.renderTransactionsTable();
    return { offsets, drawn: tbody.children.length, page: env.run("currentPage") };
    """)
    assert result == {"offsets": [100, 0], "drawn": 100, "page": 0}


def test_double_click_on_add_creates_one_operation():
    writes = run(SETUP + r"""
    const form = env.add("form", "transaction-form");
    env.add("button", null, form).setAttribute("type", "submit");
    form.values = { date: "2026-01-05", amount: "-4.5", payee: "Pain", category_id: "" };
    form.reset = () => {};
    env.run("currentAccountId = 1;");
    env.window.initTransactionsTab();
    form.fire("submit");
    form.fire("submit");
    await settle();
    return writes;
    """)
    assert len(writes) == 1


def test_categories_page_link_drops_the_import_filter():
    """The list opened from Categories stayed limited to the lines of the last import."""
    result = run(SETUP + r"""
    env.window.selectTransactionsImport(1, 9, "Import : 2 opérations");
    await settle();
    env.window.selectTransactionsCategory(3);
    await settle();
    return { filter: env.run("currentFilters().importBatchId"), chipHidden: chip.hidden };
    """)
    assert result == {"filter": None, "chipHidden": True}


def test_double_click_on_split_button_opens_one_editor():
    editors = run(SETUP + r"""
    const row = show();
    const split = { ...operation, is_split: true };
    env.window.toggleSplitEditor(row, split);
    env.window.toggleSplitEditor(row, split);
    await settle();
    return tbody.querySelectorAll(".split-editor-row").length;
    """)
    assert editors <= 1


def test_amount_filter_accepts_the_typographic_minus():
    """A figure pasted from a bank page carries U+2212 and narrow no-break spaces."""
    parsed = run(SETUP + r"""return env.window.parseAmountFilter("\u22121\u202f234,50");""")
    assert parsed == {"amount": 1234.5, "direction": "expense"}


def test_inline_amount_takes_the_sign_of_its_column():
    """Money: a figure typed in "Débit" is an expense, French writing included."""
    amounts = run(SETUP + r"""
    env.window.ui.parseAmount = (text) => Number(text.replace(/\s/g, "").replace(",", "."));
    env.window.ui.confirm = async () => true;
    const row = show();
    const debit = row.querySelector(".debit-cell input");
    debit.value = "1\u202f234,56";
    debit.fire("blur");
    await settle();
    waiting.shift().resolve();
    await settle();
    return writes.map((write) => write.amount);
    """)
    assert amounts == [-1234.56]


def test_names_are_escaped_in_the_category_options():
    html = run(SETUP + r"""
    api.listCategories = async () => [{ id: 3, name: '"><img src=x onerror=alert(1)>', parent_id: null }];
    await env.window.transactionsUi.loadCategories();
    return env.window.transactionsUi.categoryOptionsHtml(null);
    """)
    assert "<img" not in html
    assert 'data-name="&quot;&gt;&lt;img' in html
