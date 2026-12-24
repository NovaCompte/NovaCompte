"""Stop the server when no NovaCompte page is open: the decision, the routes, the guard and the watcher."""

import asyncio
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.main as main_module
from backend import app_lifecycle, database, runtime
from backend.main import app
from backend.security import guard, keys
from backend.security.mcp_token import hash_token
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY


FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}


class FakeClock:
    """Manually advanced clock, injected in place of time.monotonic."""

    def __init__(self) -> None:
        """Start at an arbitrary non-zero time."""
        self.now = 5000.0

    def __call__(self) -> float:
        """Return the simulated time in seconds."""
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the simulated time forward."""
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    """A fake clock."""
    return FakeClock()


@pytest.fixture
def lifecycle(clock) -> app_lifecycle.AppLifecycle:
    """A fresh lifecycle on the fake clock, in launcher mode (the only mode where it can stop the server)."""
    return app_lifecycle.AppLifecycle(clock)


@pytest.fixture(autouse=True)
def launcher_environment(monkeypatch):
    """Run as under the launcher unless a test removes the variable."""
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")


@pytest.fixture(autouse=True)
def fresh_shared_lifecycle():
    """Give each test the shared instance in its initial state, and leave it so."""
    app_lifecycle.reset()
    yield
    app_lifecycle.reset()


# --- The decision, with a simulated clock ---------------------------------------------------


def test_stops_after_three_minutes_without_a_signal(lifecycle, clock):
    """No heartbeat for 180 s stops the server; 179 s does not."""
    clock.advance(179)
    assert lifecycle.should_stop() is False
    clock.advance(1)
    assert lifecycle.should_stop() is True


def test_nothing_stops_by_itself_once_asked_to_stay_open(lifecycle, clock):
    """Mac application: its window belongs to the process, only the user ends it."""
    lifecycle.stay_open()
    clock.advance(600)
    assert lifecycle.should_stop() is False
    lifecycle.note_heartbeat("page")
    lifecycle.note_closing("page")
    clock.advance(600)
    assert lifecycle.should_stop() is False and lifecycle.take_close_prompt() is False
    lifecycle.reset()
    clock.advance(600)
    assert lifecycle.should_stop() is True


def test_a_heartbeat_restarts_the_three_minute_wait(lifecycle, clock):
    """Each heartbeat pushes the 3 minute stop back."""
    clock.advance(170)
    lifecycle.note_heartbeat("a")
    clock.advance(170)
    assert lifecycle.should_stop() is False
    clock.advance(10)
    assert lifecycle.should_stop() is True


def test_stops_ten_seconds_after_closing_without_a_new_page(lifecycle, clock):
    """After a closing signal and no heartbeat, the server stops at 10 s, not before."""
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(9.9)
    assert lifecycle.should_stop() is False
    clock.advance(0.1)
    assert lifecycle.should_stop() is True


def test_a_reload_within_ten_seconds_cancels_the_stop(lifecycle, clock):
    """The old page id closes, the reloaded page (new id) heartbeats within 10 s: no stop."""
    lifecycle.note_heartbeat("old")
    clock.advance(20)
    lifecycle.note_closing("old")
    clock.advance(4)
    lifecycle.note_heartbeat("new")
    clock.advance(60)
    assert lifecycle.should_stop() is False
    clock.advance(120)
    assert lifecycle.should_stop() is True  # only the 3 minute rule remains


def test_with_the_close_prompt_the_last_window_closed_asks_instead_of_stopping(lifecycle, clock):
    """3 s after the last closing the prompt is due, once; nothing stops while it is open."""
    lifecycle.enable_close_prompt()
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(2.9)
    assert lifecycle.take_close_prompt() is False
    clock.advance(0.1)
    assert lifecycle.take_close_prompt() is True
    assert lifecycle.take_close_prompt() is False  # asked once
    clock.advance(3600)
    assert lifecycle.should_stop() is False  # the question is still on screen


def test_with_the_close_prompt_the_ten_second_stop_never_happens(lifecycle, clock):
    """The launcher asks the user: the closing alone no longer stops the server."""
    lifecycle.enable_close_prompt()
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(10)
    assert lifecycle.should_stop() is False


def test_a_reload_never_asks_the_close_question(lifecycle, clock):
    """The reloaded page heartbeats within 3 s: no question."""
    lifecycle.enable_close_prompt()
    lifecycle.note_heartbeat("old")
    lifecycle.note_closing("old")
    clock.advance(1)
    lifecycle.note_heartbeat("new")
    clock.advance(10)
    assert lifecycle.take_close_prompt() is False


def test_keeping_new_money_in_the_background_holds_the_server_until_a_page_comes_back(lifecycle, clock):
    """Background: no stop, not even after 3 min without any signal; a page back ends it, a new closing asks again."""
    lifecycle.enable_close_prompt()
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(3)
    assert lifecycle.take_close_prompt() is True
    lifecycle.close_prompt_answered(keep_running=True)
    clock.advance(3600)
    assert lifecycle.should_stop() is False
    assert lifecycle.take_close_prompt() is False
    lifecycle.note_heartbeat("b")  # "Ouvrir NovaCompte" in the icon menu
    lifecycle.note_closing("b")
    clock.advance(3)
    assert lifecycle.take_close_prompt() is True


def test_quitting_from_the_question_leaves_the_stop_to_the_launcher(lifecycle, clock):
    """Oui: the question closes and the 3 minute rule applies again (the launcher requests the stop itself)."""
    lifecycle.enable_close_prompt()
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(3)
    assert lifecycle.take_close_prompt() is True
    lifecycle.close_prompt_answered(keep_running=False)
    clock.advance(180)
    assert lifecycle.should_stop() is True


def test_the_close_prompt_is_off_outside_the_launcher_and_after_a_reset(lifecycle, clock, monkeypatch):
    """No question under start.bat, nor before the launcher enables it again after a server start."""
    lifecycle.enable_close_prompt()
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(3)
    monkeypatch.delenv(runtime.LAUNCHER_ENV)
    assert lifecycle.take_close_prompt() is False
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    lifecycle.reset()
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(10)
    assert lifecycle.take_close_prompt() is False
    assert lifecycle.should_stop() is True  # disabled again: the 10 second rule


def test_has_open_page_follows_heartbeats_closings_and_silence(lifecycle, clock):
    """The launcher asks it after a restart: did a page come back?"""
    assert lifecycle.has_open_page() is False
    lifecycle.note_heartbeat("a")
    assert lifecycle.has_open_page() is True
    lifecycle.note_closing("a")
    assert lifecycle.has_open_page() is False
    lifecycle.note_heartbeat("b")
    clock.advance(180)
    assert lifecycle.has_open_page() is False


def test_closing_one_of_two_pages_never_stops_the_server(lifecycle, clock):
    """A and B are open, A closes: B alone keeps the server up, however long, as long as it heartbeats."""
    lifecycle.note_heartbeat("a")
    lifecycle.note_heartbeat("b")
    lifecycle.note_closing("a")
    for _ in range(3):
        clock.advance(20)
        lifecycle.note_heartbeat("b")
        assert lifecycle.should_stop() is False
    assert lifecycle.should_stop(clock.now + 9) is False


def test_the_stop_follows_ten_seconds_after_the_last_page_closes(lifecycle, clock):
    """After A closed and B kept sending signals, B closing stops the server 10 s later, counted from B."""
    lifecycle.note_heartbeat("a")
    lifecycle.note_heartbeat("b")
    lifecycle.note_closing("a")
    clock.advance(60)
    lifecycle.note_heartbeat("b")
    assert lifecycle.should_stop() is False
    lifecycle.note_closing("b")
    clock.advance(9.9)
    assert lifecycle.should_stop() is False
    clock.advance(0.1)
    assert lifecycle.should_stop() is True


def test_a_heartbeat_from_any_page_keeps_the_server_up(lifecycle, clock):
    """The 3 minute rule is per page: the server stops only when every page has been silent that long."""
    lifecycle.note_heartbeat("a")
    clock.advance(100)
    lifecycle.note_heartbeat("b")
    clock.advance(79)
    assert lifecycle.should_stop() is False  # a: 179 s, b: 79 s
    clock.advance(100)
    assert lifecycle.should_stop() is False  # a: dropped, b: 179 s
    clock.advance(1)
    assert lifecycle.should_stop() is True  # b: 180 s


def test_a_silent_page_is_dropped_and_no_longer_holds_the_server(lifecycle, clock):
    """A page silent for 3 minutes (killed browser) is forgotten: the last live page closing then stops the server."""
    lifecycle.note_heartbeat("ghost")
    lifecycle.note_heartbeat("live")
    for _ in range(10):
        clock.advance(20)
        lifecycle.note_heartbeat("live")
    lifecycle.note_closing("live")
    clock.advance(10)
    assert lifecycle.should_stop() is True


def test_a_duplicate_closing_does_not_extend_the_grace(lifecycle, clock):
    """A second closing for a page already gone does not restart the 10 s."""
    lifecycle.note_heartbeat("a")
    lifecycle.note_closing("a")
    clock.advance(6)
    lifecycle.note_closing("a")
    clock.advance(4)
    assert lifecycle.should_stop() is True


def test_a_closing_from_an_unknown_page_still_starts_the_grace(lifecycle, clock):
    """A page the server never heard of closing with nothing else open stops it in 10 s."""
    lifecycle.note_closing("never-seen")
    clock.advance(10)
    assert lifecycle.should_stop() is True


def test_the_number_of_tracked_pages_is_capped(lifecycle):
    """A buggy client sending ever new ids cannot grow the memory: the oldest page is dropped past the cap."""
    for number in range(app_lifecycle.MAX_PAGES + 20):
        lifecycle.note_heartbeat(f"page-{number}")
    assert len(lifecycle._pages) == app_lifecycle.MAX_PAGES
    assert "page-0" not in lifecycle._pages
    assert f"page-{app_lifecycle.MAX_PAGES + 19}" in lifecycle._pages


def test_a_request_in_progress_delays_the_stop(lifecycle, clock):
    """An import or conversion in progress keeps the server up, whatever the signals say; it stops once the request ends."""
    lifecycle.note_heartbeat("a")
    lifecycle.request_started()
    lifecycle.note_closing("a")
    clock.advance(600)
    assert lifecycle.should_stop() is False
    lifecycle.request_finished()
    assert lifecycle.should_stop() is True


def test_two_requests_in_progress_need_both_to_finish(lifecycle, clock):
    """The count goes back to zero only when every request has ended, and never below zero."""
    lifecycle.request_started()
    lifecycle.request_started()
    clock.advance(600)
    lifecycle.request_finished()
    assert lifecycle.should_stop() is False
    lifecycle.request_finished()
    lifecycle.request_finished()  # an extra end must not make the next count wrong
    assert lifecycle.should_stop() is True
    lifecycle.request_started()
    assert lifecycle.should_stop() is False


def test_an_unbalanced_request_end_is_logged(lifecycle, caplog):
    """request_finished without a matching start keeps the count at zero and logs a warning."""
    with caplog.at_level("WARNING", logger="backend.app_lifecycle"):
        lifecycle.request_finished()
    assert lifecycle._in_flight == 0
    assert "without a matching start" in caplog.text


def test_an_mcp_call_postpones_the_stop_for_five_minutes(lifecycle, clock):
    """An MCP call keeps the server up for 5 minutes, even after a closing signal."""
    lifecycle.note_closing("a")
    clock.advance(1)
    lifecycle.note_mcp_call()
    clock.advance(298)
    assert lifecycle.should_stop() is False
    clock.advance(2)
    assert lifecycle.should_stop() is True


def test_a_new_mcp_call_pushes_the_five_minutes_back(lifecycle, clock):
    """Each MCP call restarts the 5 minutes."""
    lifecycle.note_mcp_call()
    clock.advance(240)
    lifecycle.note_mcp_call()
    clock.advance(240)
    assert lifecycle.should_stop() is False
    clock.advance(60)
    assert lifecycle.should_stop() is True


def test_never_stops_outside_the_launcher(lifecycle, clock, monkeypatch):
    """Under start.bat (no NEWMONEY_LAUNCHER) every delay passes without a stop."""
    monkeypatch.delenv(runtime.LAUNCHER_ENV)
    lifecycle.note_closing("a")
    clock.advance(10_000)
    assert lifecycle.should_stop() is False


def test_should_stop_accepts_an_explicit_time(lifecycle, clock):
    """The verdict can be asked for a given instant."""
    assert lifecycle.should_stop(clock.now + 179) is False
    assert lifecycle.should_stop(clock.now + 180) is True


def test_module_functions_drive_the_shared_instance():
    """note_*, request_* and should_stop at module level share one lifecycle (reset starts the wait from now)."""
    app_lifecycle.note_closing("a")
    assert app_lifecycle.should_stop(time.monotonic() + 11) is True
    app_lifecycle.note_heartbeat("a")
    assert app_lifecycle.should_stop(time.monotonic() + 11) is False
    app_lifecycle.request_started()
    assert app_lifecycle.should_stop(time.monotonic() + 1000) is False
    app_lifecycle.request_finished()
    app_lifecycle.note_mcp_call()
    assert app_lifecycle.should_stop(time.monotonic() + 100) is False


# --- The request counter ------------------------------------------------------------------


def _run(middleware, path, method="GET", scope_type="http"):
    """Send one request through the middleware and return the counts seen inside and after."""
    seen = {}

    async def inner(scope, receive, send):
        """Record whether a request counts as in progress while it runs."""
        seen["inside"] = app_lifecycle.lifecycle._in_flight

    counter = middleware(inner)
    scope = {"type": scope_type, "path": path, "method": method}
    asyncio.run(counter(scope, None, None))
    return seen["inside"], app_lifecycle.lifecycle._in_flight


def test_counter_counts_a_request_while_it_runs():
    """A normal request is counted during, and only during, its handling."""
    assert _run(app_lifecycle.RequestCounterMiddleware, "/accounts") == (1, 0)


def test_counter_ignores_the_presence_routes():
    """The heartbeat and the closing signal are never "requests in progress"."""
    assert _run(app_lifecycle.RequestCounterMiddleware, "/app/heartbeat", "POST") == (0, 0)
    assert _run(app_lifecycle.RequestCounterMiddleware, "/app/closing", "POST") == (0, 0)


def test_counter_counts_mcp_calls_but_not_the_long_event_stream():
    """A POST on /mcp (a tool call) counts; a GET (the SDK's open stream) would hold the server up forever."""
    assert _run(app_lifecycle.RequestCounterMiddleware, "/mcp", "POST") == (1, 0)
    assert _run(app_lifecycle.RequestCounterMiddleware, "/mcp", "GET") == (0, 0)


def test_counter_ignores_other_scope_types():
    """The lifespan scope is not a request."""
    assert _run(app_lifecycle.RequestCounterMiddleware, "", scope_type="lifespan") == (0, 0)


def test_counter_decrements_when_the_request_fails():
    """An exception in the application still ends the count."""

    async def failing(scope, receive, send):
        """Fail as a broken route would."""
        raise RuntimeError("boom")

    counter = app_lifecycle.RequestCounterMiddleware(failing)
    with pytest.raises(RuntimeError):
        asyncio.run(counter({"type": "http", "path": "/accounts", "method": "GET"}, None, None))
    assert app_lifecycle.lifecycle._in_flight == 0


def test_the_app_counts_a_real_request_through_the_middleware(monkeypatch):
    """Through the real app, a route sees one request in progress, and the count is back to zero after."""
    seen = []
    real = app_lifecycle.lifecycle._in_flight

    @app.get("/_test_in_flight")
    def probe() -> dict:
        """Report the count seen from inside a route."""
        seen.append(app_lifecycle.lifecycle._in_flight)
        return {}

    try:
        client = TestClient(app)
        assert client.get("/_test_in_flight").status_code == 200
    finally:
        app.router.routes.pop()
    assert seen == [real + 1]
    assert app_lifecycle.lifecycle._in_flight == real


# --- The routes ---------------------------------------------------------------------------


def _from_address(asgi_app, address):
    """Wrap an ASGI app so every request appears to come from address."""

    async def wrapped(scope, receive, send):
        """Rewrite the client address, then call the app."""
        if scope["type"] in ("http", "websocket"):
            scope = {**scope, "client": (address, 50000)}
        await asgi_app(scope, receive, send)

    return wrapped


PAGE = {"id": "6f1c0a52-3b7d-4e0a-9d52-0c1f6a7e8b90"}
"""A valid body of the presence routes."""


def test_heartbeat_and_closing_answer_204_and_feed_the_lifecycle(clock, monkeypatch):
    """POST /app/heartbeat and /app/closing answer 204 and reach the shared lifecycle, per page id."""
    monkeypatch.setattr(app_lifecycle, "lifecycle", app_lifecycle.AppLifecycle(clock))
    client = TestClient(app)

    assert client.post("/app/heartbeat", json={"id": "page-a"}).status_code == 204
    assert client.post("/app/heartbeat", json={"id": "page-b"}).status_code == 204
    assert client.post("/app/closing", json={"id": "page-a"}).status_code == 204
    clock.advance(11)
    client.post("/app/heartbeat", json={"id": "page-b"})
    assert app_lifecycle.should_stop() is False
    assert client.post("/app/closing", json={"id": "page-b"}).status_code == 204
    clock.advance(11)
    assert app_lifecycle.should_stop() is True


def test_a_beacon_body_is_accepted(clock, monkeypatch):
    """sendBeacon sends the JSON as a Blob with a bare content type: it is read the same."""
    monkeypatch.setattr(app_lifecycle, "lifecycle", app_lifecycle.AppLifecycle(clock))
    response = TestClient(app).post(
        "/app/closing", content=json.dumps(PAGE), headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 204
    clock.advance(11)
    assert app_lifecycle.should_stop() is True


@pytest.mark.parametrize("path", ["/app/heartbeat", "/app/closing"])
@pytest.mark.parametrize(
    "body",
    [None, {}, {"id": ""}, {"id": "a" * 65}, {"id": "bad id!"}, {"id": "\u00e9"}, {"id": 12}, {"id": None}, {"other": "x"}],
)
def test_a_missing_or_invalid_page_id_is_422_and_changes_nothing(path, body, clock, monkeypatch):
    """No body, no id, an empty, too long, odd-character or non-string id is refused with 422, never a crash."""
    fresh = app_lifecycle.AppLifecycle(clock)
    monkeypatch.setattr(app_lifecycle, "lifecycle", fresh)
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post(path) if body is None else client.post(path, json=body)

    assert response.status_code == 422
    assert fresh._pages == {} and fresh._empty_since is None


def test_a_valid_id_of_64_characters_is_accepted():
    """The longest accepted id: 64 letters, digits and hyphens."""
    assert TestClient(app).post("/app/heartbeat", json={"id": "aZ-9" * 16}).status_code == 204


@pytest.mark.parametrize("path", ["/app/heartbeat", "/app/closing"])
@pytest.mark.parametrize("address", ["192.168.1.20", "10.0.0.5", "fe80::1"])
def test_presence_routes_are_refused_to_another_device(path, address):
    """A LAN client gets 403 and changes nothing (no stop can be triggered from the network)."""
    before = (dict(app_lifecycle.lifecycle._pages), app_lifecycle.lifecycle._empty_since)
    response = TestClient(_from_address(app, address)).post(path, json=PAGE)

    assert response.status_code == 403
    assert (dict(app_lifecycle.lifecycle._pages), app_lifecycle.lifecycle._empty_since) == before


@pytest.mark.parametrize("address", ["127.0.0.1", "::1", "::ffff:127.0.0.1"])
def test_presence_routes_accept_the_computer_itself(address):
    """A loopback client (IPv4, IPv6, IPv4-mapped) is accepted."""
    client = TestClient(_from_address(app, address))
    assert client.post("/app/heartbeat", json=PAGE).status_code == 204
    assert client.post("/app/closing", json=PAGE).status_code == 204


@pytest.mark.parametrize("path", ["/app/heartbeat", "/app/closing"])
def test_presence_routes_are_post_only(path):
    """A GET answers 405."""
    assert TestClient(app).get(path).status_code == 405


@pytest.mark.real_security
@pytest.mark.parametrize("path", ["/app/heartbeat", "/app/closing"])
@pytest.mark.parametrize("state", ["locked", "setup"])
def test_presence_routes_are_free_whatever_the_lock_state(path, state):
    """The lock screen sends the signal too: no session cookie needed, locked or not yet set up."""
    if state == "locked":
        keys.write_keyfile(keys.keyfile_path(database.DATA_DIR), TEST_KEY, "correct horse battery", kdf_params=FAST_KDF)
    security_state.lock()
    if state == "setup":
        database.DB_PATH.unlink()
    assert security_state.status() == state

    assert TestClient(app).post(path, json=PAGE).status_code == 204


@pytest.mark.real_security
def test_presence_routes_are_free_when_unlocked_without_a_session():
    """Unlocked, a browser without cookie (the page before its own unlock) still gets 204."""
    assert security_state.status() == "unlocked"
    assert TestClient(app).post("/app/heartbeat", json=PAGE).status_code == 204


@pytest.mark.real_security
@pytest.mark.parametrize("path", ["/app/heartbeat", "/app/closing"])
def test_presence_routes_pass_same_origin_and_refuse_a_foreign_one(path):
    """sendBeacon sends an Origin equal to Host: it passes. Another site's Origin is 403."""
    client = TestClient(app)

    assert client.post(path, json=PAGE, headers={"Origin": "http://testserver"}).status_code == 204
    assert client.post(path, json=PAGE, headers={"Origin": "http://evil.example"}).status_code == 403


@pytest.mark.real_security
@pytest.mark.parametrize("path", ["/app/heartbeat", "/app/closing"])
def test_presence_routes_never_touch_the_idle_lock_deadline(path, monkeypatch):
    """A page left open must not keep the application unlocked: the routes never call touch()."""
    touched = []
    monkeypatch.setattr(security_state, "touch", lambda: touched.append(True))

    assert TestClient(app).post(path, json=PAGE).status_code == 204
    assert touched == []


@pytest.mark.real_security
def test_an_accepted_mcp_call_notes_the_mcp_activity(monkeypatch):
    """The guard calls note_mcp_call where it pushes the idle deadline; a refused call does not."""
    token = "good-token"
    monkeypatch.setattr(security_state, "status", lambda: "unlocked")
    monkeypatch.setattr(guard, "accepted_hashes", lambda: [("claude_desktop", hash_token(token))])
    noted = []
    monkeypatch.setattr(guard.app_lifecycle, "note_mcp_call", lambda: noted.append(True))

    def mcp_scope(presented):
        """An http scope for /mcp with the presented bearer token."""
        return {"type": "http", "path": "/mcp", "method": "POST", "headers": [(b"authorization", f"Bearer {presented}".encode())]}

    assert guard.authorize(mcp_scope("wrong-token")).status == 401
    assert noted == []
    assert guard.authorize(mcp_scope(token)) is None
    assert noted == [True]


def test_guard_lists_the_presence_routes_as_free():
    """Both paths are in the free list of the guard."""
    assert {"/app/heartbeat", "/app/closing"} <= guard.FREE_PATHS


# --- The watcher ----------------------------------------------------------------------------


def test_lifespan_runs_the_lifecycle_watcher_only_under_the_launcher(monkeypatch):
    """The watcher exists in launcher mode and is cancelled on shutdown; without it, no task at all."""
    with TestClient(main_module.app):
        watcher = main_module.lifecycle_watcher_task
        assert watcher is not None and not watcher.done()
    assert watcher.cancelled()

    monkeypatch.delenv(runtime.LAUNCHER_ENV)
    with TestClient(main_module.app):
        assert main_module.lifecycle_watcher_task is None


def test_the_lifecycle_check_runs_every_two_seconds_not_every_idle_check():
    """The 10 s promise needs a check cadence of a couple of seconds, far under the 30 s idle check."""
    assert main_module.LIFECYCLE_CHECK_SECONDS == 2
    assert main_module.LIFECYCLE_CHECK_SECONDS < main_module.IDLE_CHECK_SECONDS


def _wait_for(condition, timeout=5.0):
    """Poll condition until true or timeout; return its last value."""
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    return condition()


def test_the_watcher_asks_for_a_stop_when_the_lifecycle_says_so(monkeypatch):
    """A true verdict calls runtime.request_stop (once: the launcher then ends the process)."""
    stops = []
    monkeypatch.setattr(main_module, "LIFECYCLE_CHECK_SECONDS", 0.01)
    monkeypatch.setattr(main_module.app_lifecycle, "should_stop", lambda: True)
    monkeypatch.setattr(main_module.runtime, "request_stop", lambda: stops.append(True))

    with TestClient(main_module.app):
        assert _wait_for(lambda: stops)
        assert _wait_for(lambda: main_module.lifecycle_watcher_task.done())
    assert stops == [True]


def test_the_watcher_does_not_stop_while_the_verdict_is_false(monkeypatch):
    """No stop request while should_stop is false, and the watcher keeps checking."""
    checks = []
    stops = []
    monkeypatch.setattr(main_module, "LIFECYCLE_CHECK_SECONDS", 0.01)
    monkeypatch.setattr(main_module.app_lifecycle, "should_stop", lambda: checks.append(True) or False)
    monkeypatch.setattr(main_module.runtime, "request_stop", lambda: stops.append(True))

    with TestClient(main_module.app):
        assert _wait_for(lambda: len(checks) >= 3)
        assert not main_module.lifecycle_watcher_task.done()
    assert stops == []


def test_the_watcher_survives_a_failing_check(monkeypatch, caplog):
    """An exception in one check is logged and the watcher keeps checking."""
    calls = []

    def failing() -> bool:
        """Fail as a broken should_stop would."""
        calls.append(True)
        raise RuntimeError("boom")

    monkeypatch.setattr(main_module, "LIFECYCLE_CHECK_SECONDS", 0.01)
    monkeypatch.setattr(main_module.app_lifecycle, "should_stop", failing)

    with TestClient(main_module.app):
        assert _wait_for(lambda: len(calls) >= 3)
        assert not main_module.lifecycle_watcher_task.done()
    assert "App lifecycle check failed" in caplog.text


def test_starting_the_server_restarts_the_three_minute_wait(monkeypatch, clock):
    """The lifespan resets the lifecycle, so time spent before the start does not count."""
    shared = app_lifecycle.AppLifecycle(clock)
    monkeypatch.setattr(app_lifecycle, "lifecycle", shared)
    clock.advance(1000)
    assert shared.should_stop() is True

    with TestClient(main_module.app):
        assert shared.should_stop() is False


# --- The frontend signal ------------------------------------------------------------------------

PRESENCE_JS = Path(__file__).resolve().parent.parent / "frontend" / "js" / "presence.js"

PRESENCE_RUNNER = """
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8");
const withUuid = process.argv[2] === "uuid";

function run() {
    const events = [];
    const timers = [];
    const listeners = {};
    const sandbox = {
        fetch: (url, options) => { events.push(["fetch", url, options.method, options.headers, options.body]); return Promise.resolve({}); },
        navigator: { sendBeacon: (url, blob) => { events.push(["beacon", url, blob.type, blob.parts.join("")]); return true; } },
        window: { addEventListener: (name, handler) => { listeners[name] = handler; } },
        setInterval: (handler, ms) => { timers.push([handler, ms]); return timers.length; },
        Blob: class { constructor(parts, options) { this.parts = parts; this.type = options.type; } },
        crypto: withUuid ? { randomUUID: () => "11111111-2222-3333-4444-555555555555" } : {},
        Math,
    };
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox);
    const out = { atLoad: events.slice(), intervals: timers.map((t) => t[1]) };
    events.length = 0;
    timers[0][0]();
    out.afterTick = events.slice();
    events.length = 0;
    listeners.pagehide({});
    out.afterPagehide = events.slice();
    events.length = 0;
    listeners.pageshow({ persisted: false });
    out.afterPlainPageshow = events.slice();
    listeners.pageshow({ persisted: true });
    out.afterRestoredPageshow = events.slice();
    return out;
}
process.stdout.write(JSON.stringify([run(), run()]));
"""


def _run_presence(mode):
    """Run presence.js twice (two page loads) in node with fake browser objects; return both observations."""
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    result = subprocess.run(
        ["node", "-e", PRESENCE_RUNNER, str(PRESENCE_JS), mode], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(result.stdout)


def test_presence_js_signals_at_load_every_20_seconds_and_on_pagehide():
    """First heartbeat at load, then every 20 s, a beacon on pagehide, a heartbeat when a cached page comes back; all carry the page id."""
    out, _ = _run_presence("uuid")
    page_id = "11111111-2222-3333-4444-555555555555"
    heartbeat = ["fetch", "/app/heartbeat", "POST", {"Content-Type": "application/json"}, json.dumps({"id": page_id}, separators=(",", ":"))]

    assert out["atLoad"] == [heartbeat]
    assert out["intervals"] == [20000]
    assert out["afterTick"] == [heartbeat]
    assert out["afterPagehide"] == [["beacon", "/app/closing", "application/json", json.dumps({"id": page_id}, separators=(",", ":"))]]
    assert out["afterPlainPageshow"] == []
    assert out["afterRestoredPageshow"] == [heartbeat]


def test_presence_js_gives_each_page_load_its_own_valid_id_even_without_randomuuid():
    """Without crypto.randomUUID (insecure context) a random id is made, valid for the server, new at each load."""
    first, second = _run_presence("fallback")
    ids = []
    for out in (first, second):
        sent = json.loads(out["atLoad"][0][4])["id"]
        assert json.loads(out["afterPagehide"][0][3])["id"] == sent
        assert re.fullmatch(r"[A-Za-z0-9-]{1,64}", sent)
        ids.append(sent)
    assert ids[0] != ids[1]


def test_presence_js_has_jsdoc_on_every_function_and_no_dash_or_emoji():
    """Every function is documented; the file is served, free of em-dashes and emoji."""
    response = TestClient(app).get("/static/js/presence.js")
    assert response.status_code == 200
    source = response.text
    lines = source.splitlines()
    for number, line in enumerate(lines):
        if line.lstrip().startswith("function ") or "=> {" in line and line.lstrip().startswith("const "):
            assert lines[number - 1].strip() == "*/", f"no JSDoc above line {number + 1}: {line}"
    assert "\u2014" not in source and "\u2013" not in source
    assert all(ord(char) < 0x2190 or char in "éèêàùçôîïûÉÀ" for char in source)


def test_index_loads_presence_js_before_lock_js_so_the_lock_screen_signals_too():
    """presence.js comes after api.js and before lock.js."""
    body = TestClient(app).get("/").text
    assert body.index('src="/static/js/api.js"') < body.index('src="/static/js/presence.js"')
    assert body.index('src="/static/js/presence.js"') < body.index('src="/static/js/lock.js"')
