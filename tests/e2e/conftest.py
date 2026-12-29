"""Fixtures of the end-to-end tests: one offline server on a full invented base, one browser.

Once per run: the demo base is built (scripts/make_demo.py, invented household, two years of
operations), restored into a scratch data folder through the first-launch route, enriched with
securities (tests/e2e/seed.py), and served by tests/e2e/serve_offline.py (no internet: Yahoo and
Euronext answer from recorded fixtures, Enable Banking is simulated). Each test gets a fresh browser context already
unlocked (the session cookie of the restore).

Every test fails on a JavaScript error, an error logged in the console, or a server answer of
500 or more: a screen that "works" while throwing is a bug. A test that expects an error
message from the server lists it with the allow_console_errors fixture.

Skipped as a whole when Playwright or a usable browser is missing (installed Edge first, then
Playwright's own Chromium): the rest of the suite does not depend on them.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

playwright_api = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed (pip install playwright)")

from scripts.make_demo import build_demo  # noqa: E402
from tests.e2e import js_coverage  # noqa: E402
from tests.e2e.seed import seed_placements  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "e2e-mot-de-passe-de-test"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
DESKTOP = {"width": 1440, "height": 900}
FAILED = pytest.StashKey[bool]()


def _wait_for_function(page, expression: str, *, arg=None, timeout: float | None = None, polling=None) -> None:
    """Page.wait_for_function for a page whose content policy forbids eval.

    Playwright's own polls with eval from inside the page, which "script-src 'self'" refuses (and
    logs, so the test would fail). page.evaluate goes through the browser's debugging protocol,
    which the policy does not concern: the pages stay under the real policy. The condition is
    asked again until it holds, through a reload too. polling is accepted and ignored.
    """
    deadline = time.monotonic() + (60_000 if timeout is None else timeout) / 1000
    while True:
        try:
            if page.evaluate(expression, arg):
                return
        except playwright_api.Error as error:
            if "Execution context was destroyed" not in str(error):
                raise
        if time.monotonic() > deadline:
            raise playwright_api.TimeoutError(f"Condition not met in time: {expression}")
        page.wait_for_timeout(30)


playwright_api.Page.wait_for_function = _wait_for_function


def pytest_collection_modifyitems(config, items):
    """Mark every test of this folder e2e (pytest -m "not e2e" runs the suite without them).

    A test marked captures (it rewrites the screenshots of the user guide) is skipped unless the
    run selects that marker by name (pytest -m captures): a plain run, or one selecting e2e only,
    must not rewrite files of the repository.
    """
    wants_captures = "captures" in (config.getoption("markexpr", default="") or "")
    for item in items:
        if "tests/e2e/" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.e2e)
            if item.get_closest_marker("captures") and not wants_captures:
                item.add_marker(pytest.mark.skip(reason="guide screenshots: run with pytest -m captures"))


def pytest_configure(config):
    config.addinivalue_line("markers", "e2e: end-to-end test in a real browser (tests/e2e)")
    config.addinivalue_line("markers", "captures: rewrites the screenshots of the user guide (pytest -m captures)")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="package")
def server(tmp_path_factory):
    """Start the offline server on the restored demo base; yield {"url", "cookies", "ids", "client"}."""
    work = tmp_path_factory.mktemp("e2e")
    data = work / "data"
    data.mkdir()
    settings = work / "settings.json"
    settings.write_text('{"version": 1, "data_dir": %s}' % _json_string(str(data)), encoding="utf-8")
    archive = work / "demo.zip"
    build_demo(archive, PASSWORD, kdf_params=FAST_KDF)

    port = _free_port()
    env = {**os.environ, "NEWMONEY_SETTINGS": str(settings), "PYTHONIOENCODING": "utf-8"}
    log = (work / "server.log").open("w", encoding="utf-8")
    process = subprocess.Popen([sys.executable, "-m", "tests.e2e.serve_offline", str(port)],
                               cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        _wait_until_up(url, process, work / "server.log")
        client = httpx.Client(base_url=url, timeout=60)
        with archive.open("rb") as handle:
            restored = client.post("/security/restore-export", files={"file": ("demo.zip", handle, "application/zip")},
                                   data={"password": PASSWORD})
        assert restored.status_code == 200, restored.text
        # The question about new versions is answered once for all: only its own tests want it on the page.
        client.put("/settings/update_notice", json={"value": "off"}).raise_for_status()
        ids = seed_placements(client)
        yield {"url": url, "cookies": dict(client.cookies), "ids": ids, "client": client, "log": work / "server.log"}
        client.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()


def _json_string(text: str) -> str:
    import json

    return json.dumps(text)


def _wait_until_up(url: str, process: subprocess.Popen, log: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("the end-to-end server stopped:\n" + log.read_text(encoding="utf-8", errors="replace"))
        try:
            if httpx.get(url + "/security/status", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError("the end-to-end server did not start in 60 s")


@pytest.fixture(scope="package")
def browser():
    """Installed Edge when present (nothing to download), else the Chromium of Playwright.

    NEWMONEY_E2E_BROWSER=webkit runs the screens with the engine of Safari, close to the window of the
    Mac application (after: playwright install webkit). No other browser is then tried.

    Package scope, not session: sync Playwright keeps an asyncio loop running in the main thread
    while it is open, and the tests after this folder call asyncio.run(), which refuses to start
    inside a running loop. Closing it at the end of tests/e2e lets them run in the same pytest.
    """
    with playwright_api.sync_playwright() as playwright:
        chosen = os.environ.get("NEWMONEY_E2E_BROWSER")
        if chosen:
            launched = getattr(playwright, chosen).launch()
            yield launched
            launched.close()
            return
        for options in ({"channel": "msedge"}, {}):
            try:
                launched = playwright.chromium.launch(**options)
                break
            except Exception:  # noqa: BLE001 - try the next browser, skip when none starts
                launched = None
        if launched is None:
            pytest.skip("no browser for Playwright (Edge, or: playwright install chromium)")
        yield launched
        launched.close()


@pytest.fixture
def allow_console_errors():
    """Texts of console errors a test expects (an error message the server must give)."""
    return []


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Keep the outcome of the test on its item, for the page fixture (see _describe)."""
    report = yield
    if report.when == "call":
        item.stash[FAILED] = report.failed
    return report


def _describe(page, problems: list[str]) -> None:
    """Print what the page shows, after a failed test: pytest adds it to the failure.

    A test that fails once in a hundred on a computer of GitHub cannot be watched: without this, a
    click that was lost, a refused call and a slow server all read "Timeout exceeded".
    """
    try:
        print("Page :", page.evaluate("""() => {
            const panel = document.querySelector(".tab-panel.active");
            return { hash: location.hash, tab: panel?.id, pending: window.activity?.pending(),
                privacy: document.documentElement.dataset.privacy, text: (panel ?? document.body).innerText.slice(0, 600) };
        }"""))
    except playwright_api.Error as error:
        print("Page : illisible,", error)
    print("Problemes :", problems)


@pytest.fixture
def page(request, browser, server, allow_console_errors):
    """A fresh page, already unlocked, on the Summary; fails the test on any JS or server error."""
    context = browser.new_context(base_url=server["url"], viewport=DESKTOP, locale="fr-FR")
    context.add_cookies([{"name": name, "value": value, "url": server["url"]} for name, value in server["cookies"].items()])
    context.set_default_timeout(10_000)
    problems: list[str] = []
    current = context.new_page()
    js_coverage.watch(current)
    current.on("pageerror", lambda error: problems.append(f"JavaScript: {error}"))
    current.on("console", lambda message: problems.append(f"console: {message.text}")
               if message.type == "error" and not any(text in message.text for text in allow_console_errors) else None)
    current.on("response", lambda response: problems.append(f"HTTP {response.status} {response.url}")
               if response.status >= 500 else None)
    current.goto("/")
    current.wait_for_selector("#app-main")
    _unlock_if_locked(current, server)
    yield current
    if request.node.stash.get(FAILED, False):
        _describe(current, problems)
    context.close()
    # Resource errors of expected 4xx answers are logged by the browser as console errors too.
    real = [problem for problem in problems
            if not (problem.startswith("console: Failed to load resource") and "status of 4" in problem)
            # The engine of Safari calls a request cut by a reload an access control error.
            and not (os.environ.get("NEWMONEY_E2E_BROWSER") == "webkit"
                     and server["url"].split("//")[1] in problem and problem.endswith("due to access control checks."))]
    assert not real, "\n".join(real)


def _unlock_if_locked(page, server) -> None:
    """Unlock with the test password when a previous test locked NovaCompte, and share the new session.

    Locking ends every session on the server: the cookie of the restore stops working for the
    pages and for the API client of the tests alike.
    """
    page.wait_for_timeout(300)
    if not page.locator("#lock-screen input[type=password]").is_visible():
        return
    page.fill("#lock-screen input[type=password]", PASSWORD)
    page.keyboard.press("Enter")
    page.wait_for_selector("#lock-screen", state="hidden")
    cookies = {cookie["name"]: cookie["value"] for cookie in page.context.cookies()}
    server["cookies"].update(cookies)
    for name, value in cookies.items():
        server["client"].cookies.set(name, value)


def open_tab(page, name: str) -> None:
    """Show a tab by its sidebar button (name: summary, placements, ...)."""
    page.click(f'.tab-bar button[data-tab="tab-{name}"]')
    page.wait_for_selector(f"#tab-{name}.active")


def settled(page) -> None:
    """Wait until the page has had no call to the server for 200 ms.

    For a list that already shows the expected rows and is about to be drawn again: waiting for
    the rows would succeed on the old ones, which are replaced a moment later.
    """
    page.wait_for_function("""() => {
        const now = performance.now();
        if (window.activity.pending() > 0) window.lastPendingAt = now;
        window.lastPendingAt ??= now;
        const quiet = now - window.lastPendingAt > 200;
        if (quiet) delete window.lastPendingAt;
        return quiet;
    }""")


def toast(page) -> str:
    """Text of the toast shown last (waits for it)."""
    page.wait_for_selector("#app-toast.show")
    return page.inner_text("#app-toast")
