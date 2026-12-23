"""Error messages of the REST client (frontend/js/api.js), run in Node.

The server explains a refusal in French in `detail`: the page must show that text, and a French
sentence of its own when there is none, never "POST /... failed: 422" or "Failed to fetch".
"""

from tests.js_runner import run_scenario

SCENARIO = r"""
let answer;
const page = makePage({ fetch: async () => answer() });
page.load(`${JS}/api.js`);
const api = page.window.api;
const respond = (status, body) => () => ({
    ok: status < 400, status, headers: { get: () => null },
    json: async () => { if (body === undefined) throw new SyntaxError("not JSON"); return body; },
    blob: async () => null,
});
const messageOf = async (call) => { try { await call(); return null; } catch (error) { return [error.message, error.status ?? null]; } };
const file = new Blob(["x"]);
const calls = {
    analyze: () => api.analyzeImport(1, file),
    restoreUpload: () => api.restoreBackupUpload(file),
    transactions: () => api.listAccountTransactions(1),
    categoriesExport: () => api.exportCategories("csv"),
    plain: () => api.listAccounts(),
};
const out = {};
for (const [name, call] of Object.entries(calls)) {
    answer = respond(422, { detail: `Raison ${name}` });
    out[name] = await messageOf(call);
}
answer = respond(422, { detail: [{ loc: ["body", "name"], msg: "String too long" }] });
out.validation = await messageOf(() => api.saveBankSyncConfig("x", "y"));
answer = respond(500, undefined);
out.crash = await messageOf(() => api.analyzeImport(1, file));
answer = () => { throw new TypeError("Failed to fetch"); };
out.offline = await messageOf(() => api.listAccounts());
out.offlineUpload = await messageOf(() => api.analyzeImport(1, file));
return out;
"""


def test_the_server_reason_reaches_the_user_on_every_call():
    """An unreadable import file, a refused restore...: the French reason of the server is shown."""
    out = run_scenario(SCENARIO)
    for name in ("analyze", "restoreUpload", "transactions", "categoriesExport", "plain"):
        assert out[name] == [f"Raison {name}", 422], name


def test_an_error_without_reason_is_still_said_in_french():
    """C-226: a validation list, a crash or a stopped server gives a French sentence."""
    out = run_scenario(SCENARIO)
    assert out["validation"] == ["Saisie refusée : vérifiez les champs et réessayez", 422]
    assert out["crash"] == ["Erreur inattendue (code 500)", 500]
    offline = "NovaCompte ne répond pas : vérifiez que l'application est lancée"
    assert out["offline"] == [offline, None]
    assert out["offlineUpload"] == [offline, None]


def test_a_refused_session_shows_the_lock_screen_on_every_kind_of_call():
    """401 and 423 cover the page, for JSON calls, uploads and downloads alike; other errors do not."""
    out = run_scenario(r"""
    let status;
    let shown = 0;
    const page = makePage({ fetch: async () => ({ ok: false, status, headers: { get: () => null }, json: async () => null }) });
    page.window.lock = { show: () => { shown += 1; } };
    page.load(`${JS}/api.js`);
    const api = page.window.api;
    const file = new Blob(["x"]);
    const calls = [() => api.listAccounts(), () => api.analyzeImport(1, file), () => api.restoreBackupUpload(file),
        () => api.listAccountTransactions(1), () => api.exportCategories("csv"), () => api.exportPivot({})];
    const out = {};
    for (status of [401, 423, 409]) {
        shown = 0;
        for (const call of calls) await call().catch(() => {});
        out[status] = shown;
    }
    return out;
    """)
    assert out == {"401": 6, "423": 6, "409": 0}
