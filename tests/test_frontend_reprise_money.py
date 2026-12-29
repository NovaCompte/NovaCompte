"""Static checks for the "Importer depuis Microsoft Money" card of the Import tab.

Like tests/test_frontend_freshness.py, these read the source files: they make sure the elements
and the wiring are present; the behaviour itself is checked in the browser.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _card() -> str:
    page = _read("frontend/index.html")
    start = page.index('id="money-import-card"')
    return page[start : page.index('id="import-account-select"', start)]


def _function(source: str, name: str) -> str:
    """Body of a top-level (possibly async) function, up to the next top-level closing brace."""
    match = re.search(rf"^(?:async )?function {name}\(.*?^}}", source, re.S | re.M)
    assert match, f"function {name} not found"
    return match.group(0)


def test_card_takes_a_mny_file_and_a_password_field():
    card = _card()
    assert re.search(r'<input[^>]*id="money-import-file"[^>]*accept="\.mny"', card)
    password = re.search(r'<input[^>]*id="money-import-password"[^>]*>', card)
    assert password, "password field missing"
    assert 'type="password"' in password.group(0) and 'autocomplete="off"' in password.group(0)
    assert re.search(r'<label[^>]*for="money-import-password"', card)
    assert "Mot de passe du fichier Money" in card
    assert 'id="money-import-button"' in card and "Reprendre mon historique" in card
    assert ".nmx" not in _read("frontend/index.html")


def test_card_warns_that_the_whole_base_is_replaced():
    """The import builds a new database: what was set up on the empty base (persons, rules, settings, tokens) goes."""
    card = _card()
    form = card[card.index('id="money-import-form"') : card.index('id="money-import-unavailable"')]
    assert "Toute la base de ce dossier est remplacée" in form
    assert "personnes, règles, réglages, jetons de Claude" in form
    assert "sauvegarde est faite juste avant" in form


def test_card_has_the_three_states():
    card = _card()
    assert 'id="money-import-form"' in card
    assert 'id="money-import-unavailable"' in card and "Dossiers de comptes" in card
    assert 'id="money-import-open-options"' in card
    assert 'id="money-import-no-java"' in card


def test_delete_reminder_and_old_export_notice_are_gone():
    card = _card()
    assert "money-import-delete-reminder" not in card
    assert "money-import-file-name" not in card
    assert "money-import-warning" not in card
    source = _read("frontend/js/imports.js")
    assert "ancienne Reprise Money" not in source
    assert "money-import-warning" not in source and "result.warning" not in source
    assert ".nmx" not in source and "Reprise Money" not in source


def test_api_sends_file_and_password_in_the_body():
    api = _read("frontend/js/api.js")
    body = _function(api, "importMoneyFile")
    assert 'formData.set("file", file)' in body and 'formData.set("password", password)' in body
    for url in re.findall(r"`[^`]*`|\"[^\"\n]*\"", body):
        if "/imports/" in url:
            assert "password" not in url
    assert "localStorage" not in body and "sessionStorage" not in body
    assert "async function takeMoneyImportResult" in api and "/imports/money/last-result" in api
    assert "takeMoneyImportResult," in api and "importMoneyFile," in api


def test_api_marks_a_lost_answer():
    body = _function(_read("frontend/js/api.js"), "importMoneyFile")
    assert "lostAnswer = true" in body
    assert "502" in body and "503" in body and "504" in body
    assert "catch" in body


_API_DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const source = fs.readFileSync(process.argv[2], "utf8");
const status = Number(process.argv[3]);
const m = source.match(/^async function importMoneyFile\(.*?^}\r?\n/ms);
const sandbox = {
    window: { t: (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]), i18n: { fromServer: (body) => body } },
    API_BASE: "", lockIfRefused: () => {},
    FormData: class { set() {} },
    fetch: async () => {
        if (status === 0) throw new TypeError("Failed to fetch");
        return { ok: false, status, json: async () => { throw new SyntaxError("<html>"); } };
    },
};
vm.createContext(sandbox);
vm.runInContext(m[0], sandbox);
sandbox.importMoneyFile({ name: "a.mny" }, "x").catch((error) =>
    console.log(JSON.stringify({ message: error.message, lostAnswer: Boolean(error.lostAnswer) })));
"""


@pytest.mark.parametrize("status", [0, 500, 502, 503, 504])
def test_api_error_without_detail_is_french(tmp_path, status):
    """A proxy answers 502/503/504 with an HTML page: the user must never see "POST /imports/money failed: 504"."""
    if shutil.which("node") is None:
        pytest.skip("node is not available")
    driver = tmp_path / "api_driver.js"
    driver.write_text(_API_DRIVER, encoding="utf-8")
    done = subprocess.run(
        ["node", str(driver), str(ROOT / "frontend/js/api.js"), str(status)],
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
    )
    out = json.loads(done.stdout)
    assert "failed" not in out["message"] and "POST" not in out["message"]
    assert out["lostAnswer"] is (status != 500)
    if status != 500:
        assert out["message"] == "La connexion avec NovaCompte a été interrompue pendant la reprise."
    else:
        assert "500" in out["message"]


def test_import_is_tracked_and_the_password_field_is_cleared():
    source = _read("frontend/js/imports.js")
    handler = _function(source, "initMoneyImport")
    assert "window.activity.track(" in handler and '"Reprise du fichier Money..."' in handler
    # The password goes into a local variable and the field is emptied before the request starts.
    read = re.search(r'const password = passwordInput\.value;\s*passwordInput\.value = "";', handler)
    assert read, "password must be read then cleared at once"
    assert read.start() < handler.index("importMoneyFile(")
    assert "importMoneyFile(file, password)" in handler
    for name in ("initMoneyImport", "handleMoneyImportError", "renderMoneyImportResult"):
        body = _function(source, name)
        assert "localStorage" not in body and "sessionStorage" not in body


def test_lost_answer_branch_is_guarded_by_the_availability_check():
    source = _read("frontend/js/imports.js")
    handler = _function(source, "handleMoneyImportError")
    block = handler[handler.index("// Imported:") :]
    assert "takeMoneyImportResult" in block and "La reprise a abouti" in block and "onglet Comptes" in block
    assert handler.index("waitForMoneyImport()") < handler.index("if (state === null || state.running)")
    assert handler.index("if (state === null || state.running)") < handler.index("if (state.available)") < handler.index("// Imported:")
    assert 'window.activity.track(waitForMoneyImport(), window.t("Reprise du fichier Money..."))' in handler
    assert "fileInput.value" in block
    wait = _function(source, "waitForMoneyImport")
    assert "getMoneyImportAvailability({ background: true })" in wait
    assert "MONEY_POLL_MS" in wait and "MONEY_WAIT_MS" in wait


def test_card_says_when_an_import_is_running():
    card = _card()
    running = re.search(r'<p[^>]*id="money-import-running"[^>]*hidden[^>]*>(.*?)</p>', card, re.S)
    assert running, "running notice missing"
    assert "en cours" in running.group(1)
    refresh = _function(_read("frontend/js/imports.js"), "refreshMoneyImportCard")
    assert "money-import-running" in refresh
    assert "form.hidden = hasResult || java === false || !available || running" in refresh
    assert "unavailable.hidden = hasResult || java === false || available || running" in refresh
    assert "runningNotice.hidden = hasResult || !running" in refresh


def test_api_availability_can_be_asked_in_the_background():
    body = _function(_read("frontend/js/api.js"), "getMoneyImportAvailability")
    assert 'request("/imports/money/available", { background: Boolean(options.background) })' in body


def test_result_waiting_on_the_server_is_shown_at_start():
    init = _function(_read("frontend/js/imports.js"), "initMoneyImport")
    assert "showPendingMoneyResult(afterSuccess, true)" in init
    # Retried each time the tab is shown: at startup the app may still be locked.
    assert re.search(r'onTabShown\("tab-import", \(\) => showPendingMoneyResult\(afterSuccess, false\)\)', init)
    shared = _function(_read("frontend/js/imports.js"), "showPendingMoneyResult")
    assert "takeMoneyImportResult" in shared and 'activateTab("tab-import")' in shared
    assert "renderMoneyImportResult(" in shared
    assert shared.index("money-import-result") < shared.index("takeMoneyImportResult")


def test_card_state_priority_and_options_button():
    source = _read("frontend/js/imports.js")
    refresh = _function(source, "refreshMoneyImportCard")
    assert "money-import-no-java" in refresh and "money-import-unavailable" in refresh
    # Order of the checks: a result on screen, then Java missing, then a non empty database.
    assert "form.hidden = hasResult || java === false || !available" in refresh
    assert "unavailable.hidden = hasResult || java === false || available" in refresh
    assert "noJava.hidden = hasResult || java !== false" in refresh
    opener = _function(source, "openDataFolderOptions")
    assert 'activateTab("tab-options")' in opener
    assert "security-folders-card" in opener and "scrollIntoView" in opener
    assert "money-import-open-options" in source


def test_unavailable_text_names_the_folders_card_and_the_server_alternative():
    card = _card()
    block = card[card.index('id="money-import-unavailable"') : card.index('id="money-import-no-java"')]
    assert "Dossiers de comptes" in block and "Nouveau dossier" in block
    assert "Je viens de Microsoft Money" in block
    assert "Ouvrir un autre dossier" not in card
    # Windows application: text and button are flagged exe-only (hidden in server mode).
    assert re.search(r'<p[^>]*class="[^"]*exe-only[^"]*"[^>]*id="money-import-unavailable-exe"', block) or re.search(
        r'<p[^>]*id="money-import-unavailable-exe"[^>]*class="[^"]*exe-only', block
    )
    assert re.search(r'<div class="toolbar exe-only">\s*<button[^>]*id="money-import-open-options"', block)
    # Server mode: a text for a new installation, shown by the server-mode body class only.
    server = re.search(r'<p[^>]*id="money-import-unavailable-server"[^>]*>(.*?)</p>', block, re.S)
    assert server, "server-mode text missing"
    assert "nouvelle installation" in server.group(1)
    assert "server-only" in server.group(0)
    css = _read("frontend/css/style.css")
    assert re.search(r"\.server-only\s*\{\s*display:\s*none", css)
    assert re.search(r"\.server-mode \.server-only\s*\{\s*display:\s*(block|revert)", css)


def test_user_guide_describes_the_built_in_import():
    guide = _read("docs/guide-utilisateur.md")
    start = guide.index("### Reprendre votre historique Microsoft Money")
    section = guide[start : guide.index("### Fraîcheur des comptes")]
    assert ".nmx" not in guide and "Reprise Money.bat" not in guide
    assert "mot de passe du fichier Money" in section
    assert "Dossiers de comptes" in section and "Nouveau dossier" in section
    assert "Ouvrir un autre dossier" not in section
    assert "(#plusieurs-dossiers-de-comptes)" in section and "Sur un serveur" in section
    assert "copie temporaire" in section
    step = section[section.index("4. Cliquez sur") : section.index("5. Le résultat")]
    assert "Toute la base de ce dossier est remplacée" in step
    assert "personnes, règles, réglages, jetons de Claude" in step and "sauvegarde" in step


_NODE_DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const source = fs.readFileSync(process.argv[2], "utf8");
const scenario = JSON.parse(process.argv[3]);
function grab(name) {
    const m = source.match(new RegExp("^(?:async )?function " + name + "\\(.*?^}\r?\n", "ms"));
    return m[0];
}
for (const m of source.matchAll(/^const MONEY_\w+ = .*;\r?$/gm)) eval(m[0].replace("const ", "globalThis."));
const log = [];
const elements = {};
const element = (id) => (elements[id] ??= { id, value: "", hidden: true, files: [], handlers: {},
    addEventListener(name, fn) { this.handlers[name] = fn; } });
// Answers of GET /imports/money/available after the lost answer: the list given, the last one repeated;
// "error" makes the call throw. Without a list: one answer, not running.
const states = scenario.states ?? [{ available: scenario.available, java: true, running: false }];
let polls = 0;
const sandbox = {
    document: { getElementById: element },
    setTimeout: (fn) => setImmediate(fn),
    MONEY_POLL_MS: globalThis.MONEY_POLL_MS, MONEY_WAIT_MS: globalThis.MONEY_WAIT_MS,
    window: {
        t: (text) => text,
        api: {
            getMoneyImportAvailability: async (options) => {
                polls += 1;
                log.push(["poll", Boolean(options && options.background)]);
                const state = states.length > 1 ? states.shift() : states[0];
                if (state === "error") throw new Error("Erreur réseau");
                return state;
            },
            takeMoneyImportResult: async () => {
                log.push(["take"]);
                return log.some((e) => e[0] === "import") ? scenario.result : null;
            },
            importMoneyFile: async (file, password) => {
                log.push(["import", element("money-import-password").value, password]);
                if (scenario.success) return scenario.result;
                const error = new Error("boom");
                error.lostAnswer = scenario.lostAnswer;
                throw error;
            },
        },
        showToast: (message, isError) => log.push(["toast", message, !!isError]),
        ui: { busy: async (button, fn) => fn() },
        activity: { track: (promise, label) => { log.push(["track", label]); return promise; } },
        activateTab: (id) => log.push(["tab", id]),
        onTabShown: () => {},
    },
    renderMoneyImportResult: (result) => log.push(["render", result.accounts]),
    refreshMoneyImportCard: () => log.push(["refresh"]),
    refreshImportHistory: () => log.push(["history"]),
    openDataFolderOptions: () => {},
};
vm.createContext(sandbox);
vm.runInContext(grab("waitForMoneyImport") + grab("handleMoneyImportError") + grab("showPendingMoneyResult") + grab("initMoneyImport"), sandbox);
// The page has nothing left to do: no new event for 50 ms. A fixed delay was too short on a slow Mac.
const quiet = async () => {
    for (let before = -1; before !== log.length + polls;) {
        before = log.length + polls;
        await new Promise((r) => setTimeout(r, 50));
    }
};
(async () => {
    element("money-import-button");
    element("money-import-open-options");
    element("money-import-file").files = [{ name: "a.mny" }];
    element("money-import-file").value = "a.mny";
    element("money-import-password").value = "secret";
    sandbox.initMoneyImport(async () => log.push(["reload"]));
    await quiet();
    log.length = 0;
    await elements["money-import-button"].handlers.click();
    await quiet();
    console.log(JSON.stringify({ log, polls, bound: globalThis.MONEY_WAIT_MS / globalThis.MONEY_POLL_MS,
        file: element("money-import-file").value, password: element("money-import-password").value }));
})();
"""


def _run_scenario(tmp_path, **scenario) -> dict:
    """Run the real handlers of imports.js under node against stubs; returns the recorded calls."""
    if shutil.which("node") is None:
        pytest.skip("node is not available")
    driver = tmp_path / "driver.js"
    driver.write_text(_NODE_DRIVER, encoding="utf-8")
    scenario.setdefault("result", None)
    done = subprocess.run(
        ["node", str(driver), str(ROOT / "frontend/js/imports.js"), json.dumps(scenario)],
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
    )
    return json.loads(done.stdout)


def test_lost_answer_with_result_on_the_server_shows_it(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=True, available=False, result={"accounts": 7})
    assert ["render", 7] in out["log"] and ["reload"] in out["log"]
    assert not any(entry[0] == "toast" for entry in out["log"])
    assert out["file"] == "" and out["password"] == ""


def test_lost_answer_without_result_tells_to_check_the_accounts(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=True, available=False, result=None)
    toasts = [entry for entry in out["log"] if entry[0] == "toast"]
    assert len(toasts) == 1 and toasts[0][1].startswith("La reprise a abouti") and toasts[0][2] is False
    assert ["reload"] in out["log"] and not any(entry[0] == "render" for entry in out["log"])


def test_lost_answer_with_database_still_empty_says_it_did_not_happen(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=True, available=True, result={"accounts": 7})
    toasts = [entry for entry in out["log"] if entry[0] == "toast"]
    assert len(toasts) == 1 and toasts[0][2] is True
    assert toasts[0][1].startswith("La reprise n'a pas abouti") and "toujours vide" in toasts[0][1]
    assert not any(entry[0] == "render" for entry in out["log"]) and ["reload"] not in out["log"]
    assert out["file"] == "a.mny"


def _running(available=False):
    return {"available": available, "java": True, "running": True}


def _done(available):
    return {"available": available, "java": True, "running": False}


def test_lost_answer_waits_while_the_import_runs_then_shows_the_result(tmp_path):
    """A proxy timeout during the rebuild: the page polls in the background until the import ends."""
    out = _run_scenario(tmp_path, lostAnswer=True, states=[_running(), _running(), _done(False)], result={"accounts": 7})
    assert out["polls"] == 3
    assert all(entry[1] is True for entry in out["log"] if entry[0] == "poll")
    assert ["track", "Reprise du fichier Money..."] in out["log"]
    assert ["render", 7] in out["log"] and ["reload"] in out["log"]
    assert not any(entry[0] == "toast" for entry in out["log"])


def test_lost_answer_import_ended_without_data_says_it_did_not_happen(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=True, states=[_running(), _done(True)])
    toasts = [entry for entry in out["log"] if entry[0] == "toast"]
    assert len(toasts) == 1 and toasts[0][1].startswith("La reprise n'a pas abouti")
    assert ["reload"] not in out["log"]


def test_lost_answer_still_running_at_the_bound_never_claims_a_failure(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=True, states=[_running()])
    assert out["polls"] == out["bound"] + 1
    toasts = [entry for entry in out["log"] if entry[0] == "toast"]
    assert len(toasts) == 1 and toasts[0][2] is False
    assert "n'a pas abouti" not in toasts[0][1] and "échoué" not in toasts[0][1]
    assert "onglet Import" in toasts[0][1] and "Rechargez la page" in toasts[0][1]
    assert ["reload"] not in out["log"] and not any(entry[0] == "render" for entry in out["log"])


def test_lost_answer_when_the_state_cannot_be_read_says_it_is_unknown(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=True, states=[_running(), "error"])
    assert out["polls"] == 2
    toasts = [entry for entry in out["log"] if entry[0] == "toast"]
    assert len(toasts) == 1 and toasts[0][2] is False and "n'a pas abouti" not in toasts[0][1]


def test_direct_success_discards_the_result_kept_by_the_server(tmp_path):
    """Seen here, the summary must not come back at the next page load."""
    out = _run_scenario(tmp_path, lostAnswer=False, success=True, result={"accounts": 7})
    render = out["log"].index(["render", 7])
    assert ["take"] in out["log"][render:] and ["reload"] in out["log"]
    assert out["file"] == ""


def test_server_error_is_not_mistaken_for_a_lost_answer(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=False, available=False, result={"accounts": 7})
    assert [entry for entry in out["log"] if entry[0] == "toast"] == [["toast", "boom", True]]


def test_password_is_cleared_before_the_request_and_still_sent(tmp_path):
    out = _run_scenario(tmp_path, lostAnswer=False, available=True)
    assert ["import", "", "secret"] in out["log"]


# ---- First-run wizard: Microsoft Money step (frontend/js/lock.js) ----


def _lock_function(name: str) -> str:
    """Body of a function of lock.js (indented by four spaces inside the closure)."""
    match = re.search(rf"^    (?:async )?function {name}\(.*?^    }}", _read("frontend/js/lock.js"), re.S | re.M)
    assert match, f"function {name} not found in lock.js"
    return match.group(0)


def test_intro_offers_the_money_checkbox_only_when_creating():
    intro = _lock_function("renderWizardIntro")
    assert "wizard.money = false;" in intro
    assert "Je viens de Microsoft Money" in intro
    start = intro.index('if (mode === "setup") {')
    open_brace = intro.index("{", start)
    depth, end = 0, open_brace
    for end in range(open_brace, len(intro)):
        depth += {"{": 1, "}": -1}.get(intro[end], 0)
        if depth == 0:
            break
    setup_branch = intro[start : end + 1]
    outside = intro[:start] + intro[end + 1 :]
    assert "Je viens de Microsoft Money" in setup_branch and "Je viens de Microsoft Money" not in outside
    assert "wizard.money = moneyBox.checked" in setup_branch
    assert "Vous pourrez reprendre votre fichier Money (.mny) à la fin de l'assistant." in setup_branch
    assert 'type = "checkbox"' in setup_branch


def test_step_counter_counts_the_money_step():
    label = _lock_function("stepLabel")
    assert "wizard.money" in label and 'wizard.mode === "convert"' in label
    assert re.search(r"wizard\s*=\s*\{[^}]*money: false", _read("frontend/js/lock.js"))


def test_key_step_goes_to_the_money_step_before_finishing():
    key = _lock_function("renderKeyStep")
    branch = key[key.index("if (wizard.backups.length) {") :]
    purge = branch.index("renderPurgeStep();")
    money = branch.index("renderMoneyStep();")
    done = branch.index("finish();")
    assert purge < branch.index("else if (wizard.money)") < money < done


def test_money_step_posts_file_and_password_and_can_be_skipped():
    step = _lock_function("renderMoneyStep")
    assert 'call("/imports/money", { form: data })' in step
    assert 'data.set("file"' in step and 'data.set("password", password)' in step
    assert 'fileInput.accept = ".mny"' in step
    assert 'type: "password"' in step and 'autocomplete: "off"' in step
    assert "Laissez vide s'il n'y en a pas" in step
    assert "Fermez Money avant de continuer. Votre fichier n'est pas modifié." in step
    assert "Reprendre mon historique" in step
    assert re.search(r'makeLink\(window\.t\("Passer cette étape"\), \(\) => finish\(\)\)', step)
    assert "setupHeaders" not in step, "POST /imports/money is a normal route, it takes no setup token"
    assert "window.activity.track(" in step and '"Reprise du fichier Money..."' in step
    assert "setBusy(submit, true)" in step and "setBusy(submit, false)" in step
    assert "stepLabel(4)" in step


def test_money_step_stays_on_an_error_and_clears_the_password():
    step = _lock_function("renderMoneyStep")
    read = re.search(r'const password = passwordField\.input\.value;\s*passwordField\.input\.value = "";', step)
    assert read, "password must be read then cleared at once"
    assert read.start() < step.index('call("/imports/money"')
    assert "showFailure(result, message, submit)" in step
    assert "fileInput.value" not in step, "the chosen file stays after an error"
    assert "localStorage" not in step and "sessionStorage" not in step
    # Lost answer: ask again whether the database is still empty before concluding.
    lost = step[step.index("[0, 502, 503, 504]") :]
    assert lost.index("/imports/money/available") < lost.index("finish();") < lost.index("La reprise n'a pas abouti")
    # Locked meanwhile: same handling as the purge step.
    assert "wizardSession = false;" in step and "renderUnlock(" in step


def test_money_step_says_when_java_is_missing():
    step = _lock_function("renderMoneyStep")
    assert 'call("/imports/money/available", { method: "GET" })' in step
    assert "La reprise Money n'est pas disponible dans cette installation." in step
    assert "Cette base contient déjà des données : la reprise Money se fait dans un dossier neuf." in step
    assert step.index("info.java") < step.index("info.available") < step.index("Reprendre mon historique")
    assert 'makeButton(window.t("Continuer"), "primary")' in step



def _submit_handler(step: str) -> str:
    """Body of the submit listener of renderMoneyStep, up to the end of the function."""
    start = step.index('form.addEventListener("submit"')
    return step[start:]


def test_money_step_lost_answer_recheck_handles_a_lock():
    handler = _submit_handler(_lock_function("renderMoneyStep"))
    lost = handler[handler.index("[0, 502, 503, 504]") :]
    recheck = lost.index('call("/imports/money/available", { method: "GET", background: true })')
    assert recheck < lost.index("lockedMeanwhile(again, ") < lost.index("state.available === false")
    assert 'window.activity.track(waiting, window.t("Reprise du fichier Money..."))' in lost


def test_money_step_every_failure_branch_ends_somewhere_visible():
    handler = _submit_handler(_lock_function("renderMoneyStep"))
    # Server error branch: re-enable the button, then show the server message.
    server = handler[handler.index("setBusy(submit, false);\n            setMessage(message, \"\", \"info\");") :]
    assert server.index("setBusy(submit, false)") < server.index("showFailure(result, message, submit)")
    # Lost answer not settled by an import: re-enable the button, then say it did not happen or is unknown.
    lost = handler[handler.index("[0, 502, 503, 504]") : handler.index("setBusy(submit, false);\n            setMessage(message, \"\", \"info\");")]
    tail = lost[lost.index("finish();") :]
    assert tail.index("setBusy(submit, false)") < tail.index("setMessage(\n") < tail.index("Impossible de savoir")
    # Every return of the handler is preceded, in its own block, by finish(), the lock handling,
    # a message or the re-enabled button.
    for match in re.finditer(r"^\s*return;", handler, re.M):
        block = handler[: match.start()].rsplit("\n            if ", 1)[-1].rsplit("\n                if ", 1)[-1]
        assert re.search(r"finish\(\)|lockedMeanwhile|setBusy\(submit, false\)|setMessage\(message", block), block


_STEP_DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const source = fs.readFileSync(process.argv[2], "utf8");
const scenario = JSON.parse(process.argv[3]);
function grab(name) {
    const m = source.match(new RegExp("^    (?:async )?function " + name + "\\(.*?^    }(?=\r?\n)", "ms"));
    return m[0];
}
const made = [];
const asked = [];
const notices = [];
function node(tag, className, text) {
    const n = { tag, className: className || "", textContent: text || "", children: [], handlers: {}, value: "", files: [], disabled: false, attrs: {},
        append(...c) { this.children.push(...c); }, appendChild(c) { this.children.push(c); return c; },
        insertBefore(c) { this.children.push(c); }, addEventListener(e, f) { this.handlers[e] = f; },
        setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, focus() {} };
    made.push(n);
    return n;
}
const log = [];
const sandbox = {
    document: { createElement: (t) => node(t), createTextNode: (t) => node("#text", "", t) },
    window: { t: (text) => text, activity: { track: (p) => p } },
    FormData: class { constructor() { this.d = {}; } set(k, v) { this.d[k] = v; } },
    el: node, nextId: () => "id1",
    buildPanel: () => ({ panel: node("div"), body: node("div") }),
    mount: () => {}, makeMessage: () => node("p", "lock-message"),
    makeButton: (t, c, type) => { const b = node("button", c, t); b.type = type || "button"; return b; },
    makeLink: (t) => node("button", "lock-link", t),
    makeField: () => ({ field: node("div"), input: node("input") }),
    stepLabel: () => "Étape 4 sur 4", finish: () => log.push("finish"),
    renderUnlock: (o) => { log.push("unlock"); notices.push(o.notice); }, NETWORK_MESSAGE: "RESEAU",
    wizardSession: true,
    setTimeout: (fn) => setImmediate(fn),
    call: async (path, options) => {
        if (path === "/imports/money/available") {
            asked.push(Boolean(options && options.background));
            // The list given, its last answer repeated.
            return scenario.availability.length > 1 ? scenario.availability.shift() : scenario.availability[0];
        }
        log.push("post");
        return scenario.post;
    },
    showFailure: (r, m) => sandbox.setMessage(m, sandbox.errorText(r)),
};
vm.createContext(sandbox);
vm.runInContext(grab("setMessage") + grab("setBusy") + grab("errorText") + grab("renderMoneyStep"), sandbox);
(async () => {
    await sandbox.renderMoneyStep();
    const form = made.find((n) => n.tag === "form");
    const file = made.find((n) => n.tag === "input" && n.type === "file");
    const submit = made.find((n) => n.tag === "button" && n.type === "submit");
    const password = made.find((n) => n.tag === "input" && n.type !== "file");
    const message = made.find((n) => n.className.startsWith("lock-message") && n.tag === "p");
    file.files = [{ name: "a.mny" }]; file.value = "a.mny"; password.value = "secret";
    await form.handlers.submit({ preventDefault() {} });
    console.log(JSON.stringify({ log, asked, notices, message: message.textContent, kind: message.className,
        disabled: submit.disabled, password: password.value, file: file.value }));
})();
"""


def _run_step(tmp_path, post, availability=None) -> dict:
    """Run the real renderMoneyStep and its submit handler under node against small stubs."""
    if shutil.which("node") is None:
        pytest.skip("node is not available")
    driver = tmp_path / "step_driver.js"
    driver.write_text(_STEP_DRIVER, encoding="utf-8")
    scenario = {"post": post, "availability": availability or [{"ok": True, "status": 200, "body": {"available": True, "java": True}}]}
    done = subprocess.run(
        ["node", str(driver), str(ROOT / "frontend/js/lock.js"), json.dumps(scenario)],
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
    )
    return json.loads(done.stdout)


def test_money_step_success_finishes(tmp_path):
    out = _run_step(tmp_path, {"ok": True, "status": 200, "body": {}})
    assert out["log"] == ["post", "finish"] and out["password"] == ""


def test_money_step_server_error_stays_with_message_and_enabled_button(tmp_path):
    out = _run_step(tmp_path, {"ok": False, "status": 422, "body": {"detail": "Mot de passe incorrect"}})
    assert out["log"] == ["post"]
    assert out["message"] == "Mot de passe incorrect" and out["disabled"] is False
    assert out["password"] == "" and out["file"] == "a.mny"


def test_money_step_lost_answer_with_data_imported_finishes(tmp_path):
    again = {"ok": True, "status": 200, "body": {"available": False, "java": True}}
    first = {"ok": True, "status": 200, "body": {"available": True, "java": True}}
    out = _run_step(tmp_path, {"ok": False, "status": 0, "body": None}, [first, again])
    assert out["log"] == ["post", "finish"]


def test_money_step_lost_answer_with_empty_database_says_it_did_not_happen(tmp_path):
    first = {"ok": True, "status": 200, "body": {"available": True, "java": True}}
    out = _run_step(tmp_path, {"ok": False, "status": 504, "body": None}, [first, first])
    assert out["log"] == ["post"] and out["disabled"] is False
    assert out["message"].startswith("La reprise n'a pas abouti") and "toujours vide" in out["message"]


def test_money_step_lock_during_recheck_goes_to_the_lock_screen(tmp_path):
    first = {"ok": True, "status": 200, "body": {"available": True, "java": True}}
    locked = {"ok": False, "status": 423, "body": {"detail": "x"}}
    out = _run_step(tmp_path, {"ok": False, "status": 0, "body": None}, [first, locked])
    assert out["log"] == ["post", "unlock"]
    # The import may have finished before the lock: the notice must not say it did not happen.
    assert "n'a pas eu lieu" not in out["notices"][0] and "pendant la reprise" in out["notices"][0]


def _available(available, running=False):
    return {"ok": True, "status": 200, "body": {"available": available, "java": True, "running": running}}


def test_money_step_waits_while_the_import_runs_then_finishes(tmp_path):
    """A proxy timeout during the rebuild: the step polls in the background until the import ends."""
    running = _available(False, running=True)
    out = _run_step(tmp_path, {"ok": False, "status": 504, "body": None}, [_available(True), running, running, _available(False)])
    assert out["log"] == ["post", "finish"]
    assert out["asked"] == [False, True, True, True]


def test_money_step_import_ended_without_data_offers_a_new_try(tmp_path):
    out = _run_step(tmp_path, {"ok": False, "status": 502, "body": None}, [_available(True), _available(False, running=True), _available(True)])
    assert out["log"] == ["post"] and out["disabled"] is False
    assert out["message"].startswith("La reprise n'a pas abouti")


def test_money_step_still_running_at_the_bound_never_claims_a_failure(tmp_path):
    out = _run_step(tmp_path, {"ok": False, "status": 504, "body": None}, [_available(True), _available(False, running=True)])
    assert out["log"] == ["post"]
    assert 2 < len(out["asked"]) < 1000  # bounded
    assert "n'a pas abouti" not in out["message"] and "échoué" not in out["message"]
    assert "onglet Import" in out["message"] and "Passer cette étape" in out["message"]
    assert "info" in out["kind"]


def test_money_step_unreadable_state_says_it_is_unknown(tmp_path):
    gateway = {"ok": False, "status": 502, "body": None}
    out = _run_step(tmp_path, {"ok": False, "status": 504, "body": None}, [_available(True), _available(False, running=True), gateway])
    assert out["log"] == ["post"]
    assert "n'a pas abouti" not in out["message"] and "onglet Import" in out["message"]


_SCROLL_DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const source = fs.readFileSync(process.argv[2], "utf8");
const delay = Number(process.argv[3]);
const m = source.match(/^function openDataFolderOptions\(.*?^}\r?\n/ms);
const card = { hidden: true, scrolled: 0, scrollIntoView() { this.scrolled++; } };
if (delay >= 0) setTimeout(() => { card.hidden = false; }, delay);
const sandbox = { document: { getElementById: () => card }, window: { activateTab: () => {} }, setTimeout };
vm.createContext(sandbox);
vm.runInContext(m[0], sandbox);
sandbox.openDataFolderOptions();
setTimeout(() => console.log(JSON.stringify({ scrolled: card.scrolled })), delay >= 0 ? delay + 400 : 2600);
"""


def _run_scroll(tmp_path, delay_ms: int) -> int:
    if shutil.which("node") is None:
        pytest.skip("node is not available")
    driver = tmp_path / "scroll.js"
    driver.write_text(_SCROLL_DRIVER, encoding="utf-8")
    done = subprocess.run(
        ["node", str(driver), str(ROOT / "frontend/js/imports.js"), str(delay_ms)],
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
    )
    return json.loads(done.stdout)["scrolled"]


def test_options_button_scrolls_to_the_folders_card_once_it_is_shown(tmp_path):
    assert _run_scroll(tmp_path, 350) == 1


def test_options_button_gives_up_silently_when_the_card_stays_hidden(tmp_path):
    assert _run_scroll(tmp_path, -1) == 0
