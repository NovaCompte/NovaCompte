"""Card "Lecture du fichier CSV" (frontend/js/csv-import.js) run in Node with the Import tab."""

from tests.js_runner import run_scenario

SETUP = r"""
const columns = ["Date", "Libellé", "Montant", "Solde"].map((name, index) => ({ index, name, samples: index === 3 ? [] : [`x${index}`] }));
const csv = (more) => ({ origin: "guessed", columns, accounts: [], balance_check: null, unread_count: 0, unread: [],
    mapping: { date: 0, label: 1, amount: 2, debit: null, credit: null, balance: null, memo: null, account: null,
        account_value: null, date_order: null, invert: false }, ...more });
const analysis = (part, lines = [{ date: "2026-12-01", payee: "CAFE", amount: -5, is_uncategorized: true, memo: "" }]) => ({
    token: "t1", summary: { total: lines.length, new: lines.length, duplicates: 0, uncategorized: 0, transfers: 0 }, lines, csv: part });
const sent = [];
const discarded = [];
let answer = null;
const page = makePage({
    activity: { track: (work) => work },
    api: {
        listAccounts: async () => [{ id: 1, name: "Courant" }],
        listAccountFreshness: async () => [],
        listCategories: async () => [],
        listImports: async () => [],
        loadPreference() {},
        getMoneyImportAvailability: async () => ({ available: false, java: true, running: false }),
        takeMoneyImportResult: async () => null,
        discardImportAnalysis: async (token) => { discarded.push(token); },
        rereadCsv: async (token, mapping) => { sent.push([token, mapping]); return answer; },
    },
});
page.load(`${JS}/ui.js`);
page.load(`${JS}/csv-import.js`);
page.load(`${JS}/imports.js`);
page.start();
await flush();
const show = (part, lines) => page.window.importsUi.showAnalysis(analysis(part, lines), 1);
const state = () => ({
    card: !page.byId("csv-card").hidden, open: page.byId("csv-card").open, preview: !page.byId("import-preview-card").hidden,
    cancel: !page.byId("csv-cancel").hidden, notices: page.byId("csv-notices").children.map((n) => [n.className, n.textContent]),
});
"""


def test_a_proven_reading_folds_the_card_and_shows_the_preview():
    out = run_scenario(SETUP + r"""
    await show(csv({ balance_check: { steps: 9, matched: 9, proven: true, gaps: [] } }));
    return state();
    """)
    assert (out["card"], out["open"], out["preview"], out["cancel"]) == (True, False, True, False)
    assert out["notices"][0][0] == "notice ok" and "se recalculent" in out["notices"][0][1]


def test_gaps_and_unread_lines_are_shown():
    out = run_scenario(SETUP + r"""
    await show(csv({ balance_check: { steps: 9, matched: 8, proven: true, gaps: ["2026-06-15"] }, unread_count: 25,
        unread: [{ line: 4, text: "15/06;BAR" }] }));
    return state();
    """)
    assert "15/06/2026" in out["notices"][0][1]
    assert "25 lignes n'ont pas pu être lues" in out["notices"][1][1] and "Ligne 4 : 15/06;BAR..." in out["notices"][1][1]


def test_a_doubtful_reading_opens_the_card_and_a_file_of_another_format_hides_it():
    out = run_scenario(SETUP + r"""
    await show(csv({ origin: "doubtful" }));
    const doubtful = state();
    await show(undefined);
    return { doubtful, other: state() };
    """)
    assert out["doubtful"]["open"] and out["doubtful"]["preview"] and out["doubtful"]["notices"][0][0] == "notice warn"
    assert not out["other"]["card"] and out["other"]["preview"] and out["other"]["notices"] == []


def test_unknown_columns_wait_for_the_choice_then_show_the_preview():
    out = run_scenario(SETUP + r"""
    await show(csv({ origin: "missing", mapping: null }), []);
    const waiting = state();
    page.byId("csv-reread").fire("click");
    await flush();
    const refused = [...page.toasts];
    page.byId("csv-date").value = "0"; page.byId("csv-label").value = "1";
    page.byId("csv-mode").value = "two"; page.byId("csv-mode").fire("change");
    page.byId("csv-amount").value = "2"; page.byId("csv-debit").value = "2"; page.byId("csv-credit").value = "3";
    page.byId("csv-invert").checked = true;
    answer = analysis(csv({ origin: "chosen" }));
    page.byId("csv-reread").fire("click");
    await flush();
    return { waiting, refused: refused.map((toast) => toast.message), sent, after: state(), discarded, amountHidden: page.byId("csv-amount-field").hidden };
    """)
    assert out["waiting"]["open"] and out["waiting"]["cancel"] and not out["waiting"]["preview"]
    assert out["refused"] == ["Choisir la colonne de la date"]
    assert out["sent"] == [["t1", {"invert": True, "date_order": None, "date": 0, "label": 1, "amount": None, "debit": 2, "credit": 3, "direction": None,
                                   "balance": None, "memo": None, "account": None, "account_value": None}]]
    assert out["after"]["preview"] and out["discarded"] == []


def test_two_accounts_wait_for_the_choice_and_cancel_forgets_the_file():
    out = run_scenario(SETUP + r"""
    const mapping = { ...csv({}).mapping, account: 3 };
    await show(csv({ accounts: ["A", "B"], mapping }), []);
    const waiting = { ...state(), field: page.byId("csv-account-value-field").hidden, options: page.byId("csv-account-value").children.map((o) => o.value) };
    page.byId("csv-cancel").fire("click");
    await flush();
    return { waiting, after: state(), discarded };
    """)
    assert out["waiting"]["options"] == ["", "A", "B"] and out["waiting"]["field"] is False
    assert not out["waiting"]["preview"] and "plusieurs comptes" in out["waiting"]["notices"][0][1]
    assert not out["after"]["card"] and out["discarded"] == ["t1"]


