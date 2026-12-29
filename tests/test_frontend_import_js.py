"""Import tab (frontend/js/imports.js) run in Node: what happens while "Importer" is working."""

from tests.js_runner import run_scenario

# A page with one account; commitImport answers only when the scenario says so.
SETUP = r"""
const commit = deferred();
const discarded = [];
const analysis = (token) => ({ token, summary: { total: 1, new: 1, duplicates: 0, uncategorized: 1, transfers: 0 },
    lines: [{ date: "2026-12-01", payee: token, amount: -5, is_uncategorized: true, memo: "" }] });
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
        commitImport: () => commit.promise,
        discardImportAnalysis: async (token) => { discarded.push(token); },
    },
});
page.load(`${JS}/ui.js`);
page.load(`${JS}/csv-import.js`);
page.load(`${JS}/imports.js`);
page.start();
await flush();
await page.window.importsUi.showAnalysis(analysis("first"), 1);
page.byId("import-commit-button").fire("click");
await flush();
const done = () => commit.resolve({ import_batch_id: 7, summary: { new: 1 } });
"""


def test_cancel_cannot_claim_that_nothing_was_written_while_the_import_is_running():
    """Cancel clicked during a commit used to say "rien n'a été écrit" while the lines were being written."""
    out = run_scenario(SETUP + r"""
    const cancel = page.byId("import-cancel-button");
    const during = cancel.disabled;
    cancel.click();
    await flush();
    done();
    await flush();
    return { during, after: cancel.disabled, discarded, messages: page.toasts.map((toast) => toast.message) };
    """)
    assert out == {"during": True, "after": False, "discarded": [], "messages": []}


def test_a_preview_opened_during_a_commit_is_not_wiped_by_its_end():
    """A file analyzed (or a bank read) while the previous one is being written stays on screen."""
    out = run_scenario(SETUP + r"""
    await page.window.importsUi.showAnalysis(analysis("second"), 1);
    done();
    await flush();
    return {
        rows: page.byId("import-preview-tbody").children.length,
        card: page.byId("import-preview-card").hidden,
        button: page.byId("import-commit-button").textContent,
        discarded,
        messages: page.toasts.map((toast) => toast.message),
    };
    """)
    assert out == {"rows": 1, "card": False, "button": "Importer (1)", "discarded": [],
                   "messages": ["Import précédent terminé."]}


def test_one_imported_operation_is_named_in_the_singular():
    """C-238: "Voir les 1 opération importée"."""
    out = run_scenario(SETUP + r"""
    done();
    await flush();
    const notice = page.byId("import-summary").children[0];
    return notice.descendants().filter((node) => node.tagName === "BUTTON").map((node) => node.textContent);
    """)
    assert out == ["Voir l'opération importée"]
