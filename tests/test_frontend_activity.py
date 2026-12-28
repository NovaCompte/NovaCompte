"""Activity indicator (frontend/js/activity.js): the bar and label that show the application works.

The behaviour is run in Node with a fake clock (no real waiting, so the suite stays stable);
the static checks make sure the page loads it first, the styles exist, the background polls
stay out of it and the long operations carry their label.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app

ACTIVITY_JS = Path(__file__).resolve().parent.parent / "frontend" / "js" / "activity.js"

# Runs activity.js in a sandbox: fake DOM nodes, fake timers driven by advance(ms), and a fake
# fetch whose answer comes after the delay given in its URL ("/slow?ms=700").
RUNNER_JS = r"""
const vm = require("vm");
const fs = require("fs");
let now = 0;
let timers = [];
let nextTimer = 1;
function setTimeout(fn, ms) { const id = nextTimer++; timers.push({ id, at: now + (ms || 0), fn }); return id; }
function clearTimeout(id) { timers = timers.filter((t) => t.id !== id); }
function setInterval(fn, ms) { const id = nextTimer++; const tick = () => { fn(); timers.push({ id, at: now + ms, fn: tick }); }; timers.push({ id, at: now + ms, fn: tick }); return id; }
const clearInterval = clearTimeout;
const flush = () => new Promise((resolve) => setImmediate(resolve));
async function advance(ms) {
    const end = now + ms;
    for (;;) {
        await flush();
        timers.sort((a, b) => a.at - b.at);
        const next = timers[0];
        if (!next || next.at > end) break;
        timers.shift();
        now = next.at;
        next.fn();
    }
    now = end;
    await flush();
}
function node() {
    const classes = new Set();
    let hides = 0;
    const children = { ".activity-text": { textContent: "" }, ".activity-elapsed": { textContent: "" } };
    return { classList: { add: (c) => classes.add(c), remove: (c) => { if (classes.delete(c)) hides += 1; }, contains: (c) => classes.has(c) },
             querySelector: (s) => children[s], hides: () => hides };
}
const bar = node();
const label = node();
const fetched = [];
const sandbox = {
    setTimeout, clearTimeout, setInterval, clearInterval,
    Date: { now: () => now },
    Map, Math, Promise, Boolean,
    document: { getElementById: (id) => (id === "activity-bar" ? bar : id === "activity-label" ? label : null) },
    fetch: (url) => new Promise((resolve) => { fetched.push(url); setTimeout(() => resolve({ ok: true }), Number(url.split("ms=")[1])); }),
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
const win = sandbox.window;
const wait = (ms, fail) => new Promise((resolve, reject) => setTimeout(() => (fail ? reject(new Error("boom")) : resolve("done")), ms));
const state = () => ({ bar: bar.classList.contains("on"), label: label.classList.contains("on"),
    text: label.querySelector(".activity-text").textContent, elapsed: label.querySelector(".activity-elapsed").textContent,
    pending: win.activity.pending() });

(async () => {
    const out = {};
    win.fetch("/quick?ms=100");
    await advance(600);
    out.quick = state();

    win.fetch("/slow?ms=1000");
    await advance(500);
    out.slowRunning = state();
    await advance(700);
    out.slowDone = state();

    win.fetch("/poll?ms=1000", { background: true });
    await advance(600);
    out.background = state();
    await advance(600);

    const hidesBefore = bar.hides();
    win.fetch("/first?ms=600").then(() => win.fetch("/second?ms=600"));
    await advance(1100);
    out.betweenTwoCalls = { ...state(), hides: bar.hides() - hidesBefore };
    await advance(1000);

    const a = win.activity.track(wait(10000), "Sauvegarde en cours...");
    const b = win.activity.track(() => wait(3000), "Calcul...");
    await advance(500);
    out.twoLabelled = state();
    await advance(3000);
    out.oneLabelled = state();
    await advance(6000);
    out.elapsed = state();
    await advance(1000);
    out.result = await Promise.all([a, b]).then(() => "ok");
    out.allDone = state();

    let error = null;
    const failing = win.activity.track(wait(800, true), "Lecture des cours en ligne...").catch((e) => { error = e.message; });
    await advance(1000);
    await failing;
    await advance(500);
    out.failed = { error, ...state() };
    process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.fixture(scope="module")
def run():
    if shutil.which("node") is None:
        pytest.skip("Node.js is not installed")
    completed = subprocess.run(["node", "-e", RUNNER_JS, str(ACTIVITY_JS)], capture_output=True, text=True, check=True)
    return json.loads(completed.stdout)


def test_a_quick_call_shows_nothing(run):
    assert run["quick"]["bar"] is False
    assert run["quick"]["pending"] == 0


def test_a_slow_call_shows_the_bar_then_hides_it(run):
    assert run["slowRunning"]["bar"] is True
    # Without a label, only the bar shows.
    assert run["slowRunning"]["label"] is False
    assert run["slowDone"]["bar"] is False
    assert run["slowDone"]["pending"] == 0


def test_a_background_call_is_not_counted(run):
    assert run["background"]["bar"] is False
    assert run["background"]["pending"] == 0


def test_the_bar_does_not_blink_between_sequential_calls(run):
    assert run["betweenTwoCalls"]["bar"] is True
    assert run["betweenTwoCalls"]["hides"] == 0


def test_the_label_names_the_oldest_operation_and_counts_the_others(run):
    assert run["twoLabelled"]["label"] is True
    assert run["twoLabelled"]["text"] == "Sauvegarde en cours... (+1)"
    assert run["twoLabelled"]["elapsed"] == ""
    assert run["oneLabelled"]["text"] == "Sauvegarde en cours..."


def test_the_label_shows_the_elapsed_time_after_eight_seconds(run):
    assert run["elapsed"]["elapsed"] == "9 s"


def test_everything_hides_once_done(run):
    assert run["result"] == "ok"
    assert run["allDone"]["bar"] is False
    assert run["allDone"]["label"] is False
    assert run["allDone"]["pending"] == 0


def test_a_failed_operation_passes_its_error_and_clears_the_indicator(run):
    assert run["failed"]["error"] == "boom"
    assert run["failed"]["bar"] is False
    assert run["failed"]["label"] is False
    assert run["failed"]["pending"] == 0


def _get(path: str) -> str:
    return TestClient(app).get(path).text


def test_page_loads_the_indicator_before_any_server_call():
    page = _get("/")
    assert '<div class="activity-bar" id="activity-bar"></div>' in page
    assert 'id="activity-label" role="status" aria-live="polite"' in page
    # activity.js wraps window.fetch: it must come before every script that calls the server.
    # boot.js (theme, in <head>) and the language (i18n) make no server call and are left aside.
    scripts = [part.split('"')[0] for part in page.split('<script src="/static/js/')[1:]]
    assert [name for name in scripts if name != "boot.js" and "i18n" not in name][0] == "activity.js"


def test_styles_of_the_indicator():
    css = _get("/static/css/style.css")
    for rule in (".activity-bar.on {", ".activity-label.on {", "@keyframes activity-slide",
                 '[aria-busy="true"]:not(button) {'):
        assert rule in css


def test_background_polls_stay_out_of_the_indicator():
    assert "background: true," in _get("/static/js/presence.js")
    lock = _get("/static/js/lock.js")
    assert 'call("/security/activity", { background: true })' in lock
    assert "const info = await readStatus(true);" in lock


@pytest.mark.parametrize("path, label", [
    ("placements.js", "Lecture des cours en ligne..."),
    ("market.js", "Lecture des cours en ligne..."),
    ("categories.js", "Fusion des catégories..."),
    ("rules.js", "Application de la règle..."),
    ("payees.js", "Renommage des libellés..."),
    ("system.js", "Sauvegarde en cours..."),
    ("system.js", "Restauration en cours..."),
    ("system.js", "Redémarrage de NovaCompte..."),
    ("imports.js", "Reprise du fichier Money..."),
    ("imports.js", "Analyse du fichier..."),
    ("imports.js", "Enregistrement des opérations..."),
    ("reports.js", "Préparation du fichier..."),
])
def test_long_operations_carry_a_label(path, label):
    source = _get(f"/static/js/{path}")
    assert f'"{label}")' in source
    assert "window.activity.track(" in source
