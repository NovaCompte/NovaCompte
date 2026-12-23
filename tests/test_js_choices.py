"""Choices the user made in a list must not change on their own (combo, suggestions, rules)."""

from tests.jsdom_mini import run

COMBO = r"""
const env = makeEnv({ ui: { fold: (text) => String(text).toLowerCase() }, Node: { ELEMENT_NODE: 1 } });
const select = env.add("select", "category");
select.setAttribute("data-combo", "");
select.innerHTML = '<option value="">(sans catégorie)</option><option value="3">Courses</option><option value="4">Loyer</option>';
select.value = "3";
env.load(js("combo.js"));
env.window.combo.enhance(select);
const input = env.document.querySelector("input.combo-input");
let changes = 0;
select.addEventListener("change", () => { changes += 1; });
const erase = () => { input.fire("focus"); input.fire("mousedown"); input.value = ""; input.fire("input"); };
"""


def test_field_emptied_then_left_keeps_the_category():
    """Erasing the text and pressing Tab silently set "(sans catégorie)"."""
    result = run(COMBO + r"""
    erase();
    input.fire("keydown", { key: "Tab" });
    const afterTab = [select.value, input.value, changes];
    erase();
    input.fire("keydown", { key: "Enter" });
    return [afterTab, [select.value, changes]];
    """)
    assert result == [["3", "Courses", 0], ["3", 0]]


def test_typed_filter_then_tab_still_picks_the_first_match():
    result = run(COMBO + r"""
    erase();
    input.value = "loy";
    input.fire("input");
    input.fire("keydown", { key: "Tab" });
    return [select.value, changes];
    """)
    assert result == ["4", 1]


SUGGESTIONS = r"""
let pending = [
    { id: 1, transaction_id: 11, account_id: 1, category_id: 3, date: "2026-01-01", amount: -5, source: "claude" },
    { id: 2, transaction_id: 12, account_id: 1, category_id: 3, date: "2026-01-02", amount: -6, source: "claude" },
];
const accepted = [];
const api = {
    listPendingSuggestions: async () => [...pending],
    acceptSuggestion: async (id, categoryId) => { accepted.push([id, categoryId]); pending = pending.filter((s) => s.id !== id); },
};
const env = makeEnv({
    api, ui: { amount: String, date: String },
    transactionsUi: {
        categoryOptionsHtml: () => '<option value="3">Courses</option><option value="4">Loyer</option>',
        transferOptionsHtml: () => "", TRANSFER_VALUE_PREFIX: "transfer:",
        loadCategories: async () => {}, refreshTable: async () => {},
    },
});
env.add("div", "suggestions-view");
env.add("tbody", "suggestions-tbody");
env.add("button", "transactions-pending-btn");
env.load(js("suggestions.js"));
env.ready();
const rows = () => env.document.querySelectorAll("tr");
const select = (row) => row.querySelector("select");
const accept = (row) => row.querySelector("button.primary").click();
"""


def test_category_picked_on_another_row_survives_an_acceptance():
    """Accepting a line reset the others to the proposal, then "Accepter" applied that one."""
    accepted = run(SUGGESTIONS + r"""
    env.run("toggleSuggestionsView()");
    env.document.getElementById("suggestions-view").hidden = true;
    await env.run("toggleSuggestionsView()");
    await settle();
    select(rows()[1]).value = "4";
    select(rows()[1]).fire("change");
    accept(rows()[0]);
    await settle();
    accept(rows()[0]);
    await settle();
    return accepted;
    """)
    assert accepted == [[1, 3], [2, 4]]


RULES = r"""
const api = {
    listCategories: async () => [{ id: 3, name: "Courses", kind: "depense", parent_id: null }],
    listAccounts: async () => [{ id: 1, name: "Courant" }, { id: 2, name: "Livret" }],
    listRules: async () => [], getRuleConflicts: async () => [], listUnrecognizedPayees: async () => [],
    getRuleThresholds: async () => ({}), getClassifierSettings: async () => ({}), getSettings: async () => ({}),
    previewRule: async () => ({ match_count: 0, uncategorized_count: 0, would_change_count: 0, samples: [] }),
};
let shown;
const env = makeEnv({
    api,
    ui: { orderCategories: (list) => list.map((category) => ({ category, depth: 0 })), accountsMenuOrder: (list) => list,
          amount: String, date: String, iconButton: () => env.document.createElement("button"), showSubview() {} },
    onTabShown: (tab, callback) => { shown = callback; },
});
env.loadPage(js("../index.html"));
env.load(js("rules.js"));
env.ready();
"""


def test_transfer_target_of_the_rule_editor_survives_a_tab_change():
    values = run(RULES + r"""
    await env.window.openRuleEditor({ transfer_account_id: 2 });
    const select = env.document.getElementById("rule-category");
    const before = select.value;
    shown();
    await settle();
    shown();
    await settle();
    return [before, select.value];
    """)
    assert values == ["transfer:2", "transfer:2"]


def test_editing_the_child_of_an_archived_parent_keeps_the_parent():
    """The parent was missing from the list: saving a new name moved the child to the top level."""
    parent = run(r"""
    const categories = [
        { id: 1, name: "Ancien", kind: "depense", parent_id: null, is_archived: true },
        { id: 2, name: "Enfant", kind: "depense", parent_id: 1, is_archived: false },
    ];
    const env = makeEnv({
        api: { listCategories: async () => categories },
        ui: { iconButton: () => env.document.createElement("button"), icon: () => env.document.createElement("span"), fold: (text) => text.toLowerCase(), filterList() {} },
    });
    env.loadPage(js("../index.html"));
    env.load(js("categories.js"));
    await env.window.renderCategoriesTab();
    env.window.startEditCategory(categories[1]);
    const select = env.document.getElementById("category-form-parent");
    const edited = select.value;
    // A redraw of the page while the form is open must not lose it either.
    await env.window.renderCategoriesTab();
    const redrawn = select.value;
    env.window.resetCategoryForm();
    await env.window.renderCategoriesTab();
    return { edited, redrawn, offered: select.options.map((option) => option.value) };
    """)
    assert parent == {"edited": "1", "redrawn": "1", "offered": [""]}
