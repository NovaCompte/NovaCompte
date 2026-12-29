"""Windows launcher: Edge app window, notification area icon, start, stop and restart loop, log.

No real browser, icon or second process is started here: Edge, the icon, the server and the
new launcher process are replaced by fakes, except in the one test that runs the real uvicorn
server thread on a free port.
"""

import logging
import socket
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import backend.database as db_module
from backend import app_settings, runtime
from backend.main import app
from backend.security import keys
from backend.security.state import security_state
from launcher import edge, instance, tray
from launcher import newmoney_launcher as launcher

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Mot-de-passe tres secret 42"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the launcher is Windows only")


# --- Edge --------------------------------------------------------------------------------------


class FakeRegistry:
    """Stand-in for the winreg module: App Paths entries by root key."""

    HKEY_CURRENT_USER = "HKCU"
    HKEY_LOCAL_MACHINE = "HKLM"

    def __init__(self, entries: dict[str, str]) -> None:
        """entries maps a root key name to the default value of its App Paths\\msedge.exe key."""
        self.entries = entries
        self.opened: list[tuple[str, str]] = []

    def OpenKey(self, root, sub_key):  # noqa: N802 (winreg's name)
        """Open the key, or raise OSError like winreg when it does not exist."""
        self.opened.append((root, sub_key))
        if root not in self.entries:
            raise FileNotFoundError(sub_key)
        return closing(SimpleNamespace(root=root, close=lambda: None))

    def QueryValueEx(self, key, name):  # noqa: N802 (winreg's name)
        """Return the default value of the opened key."""
        assert name == ""
        return self.entries[key.root], 1


@pytest.fixture
def no_standard_edge(monkeypatch, tmp_path):
    """Point the standard install folders at empty folders under tmp_path."""
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(variable, str(tmp_path / "empty" / variable))


def make_exe(path: Path) -> Path:
    """Create an empty file standing for an executable."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_find_edge_reads_the_app_paths_registry_key(monkeypatch, tmp_path, no_standard_edge):
    msedge = make_exe(tmp_path / "Edge à moi" / "msedge.exe")
    registry = FakeRegistry({"HKLM": str(msedge)})
    monkeypatch.setattr(edge, "winreg", registry)
    assert edge.find_edge() == msedge
    assert ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") in registry.opened


def test_find_edge_prefers_the_user_entry_and_strips_quotes(monkeypatch, tmp_path, no_standard_edge):
    mine = make_exe(tmp_path / "user" / "msedge.exe")
    other = make_exe(tmp_path / "machine" / "msedge.exe")
    monkeypatch.setattr(edge, "winreg", FakeRegistry({"HKCU": f'"{mine}"', "HKLM": str(other)}))
    assert edge.find_edge() == mine


def test_find_edge_skips_a_registered_path_that_does_not_exist(monkeypatch, tmp_path):
    monkeypatch.setattr(edge, "winreg", FakeRegistry({"HKLM": str(tmp_path / "gone" / "msedge.exe")}))
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "x86"))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    standard = make_exe(tmp_path / "pf" / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    assert edge.find_edge() == standard


def test_find_edge_returns_none_without_edge(monkeypatch, no_standard_edge):
    monkeypatch.setattr(edge, "winreg", FakeRegistry({}))
    assert edge.find_edge() is None


def test_open_app_window_starts_edge_in_app_mode(monkeypatch, tmp_path):
    msedge = make_exe(tmp_path / "msedge.exe")
    started = []
    monkeypatch.setattr(edge, "find_edge", lambda: msedge)
    monkeypatch.setattr(edge.subprocess, "Popen", lambda args, **kwargs: started.append(args))
    monkeypatch.setattr(edge.webbrowser, "open", lambda url: pytest.fail("the default browser must not open"))
    edge.open_app_window("http://127.0.0.1:8001/")
    assert started == [[str(msedge), "--app=http://127.0.0.1:8001/", "--new-window"]]


def test_open_app_window_falls_back_to_the_default_browser_without_edge(monkeypatch):
    opened = []
    monkeypatch.setattr(edge, "find_edge", lambda: None)
    monkeypatch.setattr(edge.webbrowser, "open", opened.append)
    edge.open_app_window("http://127.0.0.1:8000/")
    assert opened == ["http://127.0.0.1:8000/"]


def test_open_app_window_falls_back_when_edge_cannot_start(monkeypatch, tmp_path):
    opened = []

    def broken_popen(args, **kwargs):
        raise OSError("not a valid Win32 application")

    monkeypatch.setattr(edge, "find_edge", lambda: tmp_path / "msedge.exe")
    monkeypatch.setattr(edge.subprocess, "Popen", broken_popen)
    monkeypatch.setattr(edge.webbrowser, "open", opened.append)
    edge.open_app_window("http://127.0.0.1:8000/")
    assert opened == ["http://127.0.0.1:8000/"]


# --- Notification area icon --------------------------------------------------------------------


def test_icon_file_holds_the_four_sizes():
    with Image.open(tray.ICON_PATH) as icon:
        assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(icon.info["sizes"])


def test_menu_offers_open_lock_and_quit_in_french():
    calls = []
    menu = tray.build_menu(lambda: calls.append("open"), lambda: calls.append("lock"), lambda: calls.append("quit"))
    items = list(menu.items)
    assert [item.text for item in items] == ["Ouvrir NovaCompte", "Verrouiller", "Quitter"]
    assert items[0].default is True  # a click on the icon opens the window
    for item in items:
        item(None)
    assert calls == ["open", "lock", "quit"]


def test_a_failing_menu_action_is_logged_not_raised(caplog):
    def broken():
        raise RuntimeError("boom")

    menu = tray.build_menu(broken, broken, broken)
    with caplog.at_level(logging.ERROR):
        next(iter(menu.items))(None)
    assert "boom" in caplog.text


# --- Start, stop and restart loop --------------------------------------------------------------


class FakeServer:
    """Stands for ServerThread: ready at once, alive until stopped (or until it dies)."""

    def __init__(self, port: int, on_ready=None, life: int | None = None, stops: bool = True) -> None:
        """on_ready runs when the launcher waits for the server (a route that requests a restart).

        life: the server dies after that many is_alive checks (None: never). stops: what stop returns
        (False: a request still runs when the wait ends).
        """
        self.port = port
        self.on_ready = on_ready
        self.life = life
        self.stops = stops
        self.ready = True
        self.dead = False
        self.stopped = False

    def wait_ready(self, timeout: float) -> bool:
        """Report the server as started (unless ready was set False)."""
        if self.on_ready is not None:
            self.on_ready()
        return self.ready

    def is_alive(self) -> bool:
        """Alive until stopped, dead, or out of life."""
        if self.life is not None:
            self.life -= 1
            if self.life < 0:
                self.dead = True
        return not (self.stopped or self.dead)

    def stop(self) -> bool:
        """Record the stop; tell whether the server thread ended."""
        self.stopped = True
        return self.stops


class FakeTray:
    """Stands for tray.Tray: records the actions and the stop."""

    def __init__(self, url, on_open, on_lock, on_quit, folder_name=None) -> None:
        """Keep what tray.run received."""
        self.url = url
        self.folder_name = folder_name
        self.on_open = on_open
        self.on_lock = on_lock
        self.on_quit = on_quit
        self.stopped = False

    def stop(self) -> None:
        """Record the stop."""
        self.stopped = True


@pytest.fixture
def sandbox(monkeypatch):
    """Replace everything the launcher touches outside this process by recorders.

    Returns a namespace: servers started, windows opened, trays shown, errors shown, locks,
    relaunches, mutex releases, and `answer` to tune the fakes.
    """
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    box = SimpleNamespace(
        servers=[], windows=[], trays=[], errors=[], locks=[], relaunches=[], releases=[], events=[],
        acquired=True, running_port=None, page_back=False, on_ready=None, port=8000, life=None, stops=True,
    )

    def start_server(port):
        server = FakeServer(port, box.on_ready, box.life, box.stops)
        box.servers.append(server)
        return server

    def run_tray(url, on_open, on_lock, on_quit, folder_name=None):
        icon = FakeTray(url, on_open, on_lock, on_quit, folder_name)
        box.trays.append(icon)
        return icon

    monkeypatch.setattr(launcher, "acquire_instance", lambda wait: box.acquired)
    monkeypatch.setattr(launcher, "wait_for_running", lambda timeout: box.running_port)
    monkeypatch.setattr(launcher, "choose_port", lambda preferred, wait: preferred or box.port)
    monkeypatch.setattr(launcher, "start_server", start_server)
    monkeypatch.setattr(launcher, "page_open", lambda: box.page_back)
    monkeypatch.setattr(launcher, "show_error", box.errors.append)
    monkeypatch.setattr(launcher, "lock_app", lambda: box.events.append("lock"))
    monkeypatch.setattr(launcher, "relaunch", lambda port: box.events.append(("relaunch", port)))
    monkeypatch.setattr(launcher.instance, "release", lambda name=instance.MUTEX_NAME: box.events.append("release"))
    monkeypatch.setattr(launcher.edge, "open_app_window", box.windows.append)
    monkeypatch.setattr(tray, "run", run_tray)  # the launcher imports tray when it shows the icon
    monkeypatch.setattr(launcher, "POLL_SECONDS", 0.01)
    box.close_prompt = []
    monkeypatch.setattr(launcher, "enable_close_prompt", lambda: box.close_prompt.append("enabled"))
    return box


def args(*argv: str):
    """The parsed command line of the launcher."""
    return launcher.parse_args(list(argv))


def test_tooltip_without_a_folder_is_unchanged():
    assert tray.tooltip("http://127.0.0.1:8000", None) == "NovaCompte (http://127.0.0.1:8000)"


def test_tooltip_names_the_folder():
    assert tray.tooltip("http://127.0.0.1:8000", "Association") == "NovaCompte - Association (http://127.0.0.1:8000)"


def test_a_long_name_is_cut_and_the_address_kept():
    text = tray.tooltip("http://127.0.0.1:8000", "x" * 60 + " " + "y" * 60)
    assert len(text) <= tray.TOOLTIP_MAX and text.endswith("... (http://127.0.0.1:8000)")


def test_the_launcher_passes_the_open_folder_name_to_the_icon(sandbox, monkeypatch):
    monkeypatch.setattr(app_settings, "current_folder", lambda: SimpleNamespace(name="Comptes perso"))
    sandbox.on_ready = runtime.request_stop
    assert launcher.run(args()) == 0
    assert sandbox.trays[0].folder_name == "Comptes perso"


def test_an_unreadable_folder_gives_a_tooltip_without_name(sandbox, monkeypatch):
    def broken():
        raise OSError("settings unreadable")

    monkeypatch.setattr(app_settings, "current_folder", broken)
    sandbox.on_ready = runtime.request_stop
    assert launcher.run(args()) == 0
    assert len(sandbox.trays) == 1 and sandbox.trays[0].folder_name is None


def test_quit_stops_the_server_locks_and_removes_the_icon(sandbox):
    sandbox.on_ready = runtime.request_stop  # "Quitter" right after the start
    assert launcher.run(args()) == 0
    server, icon = sandbox.servers[0], sandbox.trays[0]
    assert server.port == 8000 and server.stopped
    assert icon.url == "http://127.0.0.1:8000/" and icon.stopped
    assert sandbox.windows == [launcher.splash_url(8000)]  # the waiting page, which goes to the application by itself
    assert sandbox.events == ["lock"]  # no restart: the mutex goes with the process


def test_the_menu_actions_open_a_window_lock_and_quit(sandbox, monkeypatch):
    real_wait = launcher.wait_for_request

    def press_the_menu_then_wait(server, **kwargs):
        icon = sandbox.trays[0]
        icon.on_open()
        icon.on_lock()
        icon.on_quit()
        return real_wait(server, **kwargs)

    monkeypatch.setattr(launcher, "wait_for_request", press_the_menu_then_wait)
    assert launcher.run(args()) == 0
    assert sandbox.windows == [launcher.splash_url(8000), "http://127.0.0.1:8000/"]
    assert sandbox.events == ["lock", "lock"]  # "Verrouiller", then the stop
    assert runtime.stop_requested() and sandbox.servers[0].stopped and sandbox.trays[0].stopped


def test_restart_stops_frees_the_mutex_and_starts_a_new_launcher_on_the_same_port(sandbox):
    sandbox.port = 8003
    sandbox.on_ready = runtime.request_restart  # the data folder route asks for a restart
    assert launcher.run(args()) == 0
    assert sandbox.servers[0].stopped and sandbox.trays[0].stopped
    assert sandbox.events == ["lock", "release", ("relaunch", 8003)]


def test_a_restarted_launcher_reuses_the_port_and_opens_no_window_when_the_page_came_back(sandbox, monkeypatch):
    monkeypatch.setattr(launcher, "RECONNECT_SECONDS", 0.0)
    sandbox.page_back = True
    sandbox.life = 5  # the loop turns a few times, then the server ends
    assert launcher.run(args("--restarted", "--port", "8004")) == 0
    assert sandbox.servers[0].port == 8004
    assert sandbox.windows == []


def test_a_restarted_launcher_opens_a_window_when_no_page_came_back(sandbox, monkeypatch):
    monkeypatch.setattr(launcher, "RECONNECT_SECONDS", 0.0)
    sandbox.life = 5
    assert launcher.run(args("--restarted", "--port", "8004")) == 0
    assert sandbox.windows == ["http://127.0.0.1:8004/"]


def test_quit_during_the_wait_for_the_page_is_served_at_once(sandbox):
    """The 25 s wait for the page after a restart never delays "Quitter" (nor a dead server)."""
    sandbox.on_ready = runtime.request_stop
    assert launcher.RECONNECT_SECONDS >= 20
    assert launcher.run(args("--restarted", "--port", "8004")) == 0
    assert sandbox.windows == [] and sandbox.servers[0].stopped and sandbox.trays[0].stopped


def test_a_restart_with_a_request_still_running_keeps_the_mutex_and_says_so(sandbox):
    sandbox.stops = False  # the server thread is still busy when the wait ends
    sandbox.on_ready = runtime.request_restart
    assert launcher.run(args()) == 1
    assert sandbox.events == ["lock"]  # no release, no relaunch
    assert sandbox.errors[0].startswith("NovaCompte n'a pas pu redémarrer")


def test_a_stop_with_a_request_still_running_keeps_the_mutex(sandbox):
    sandbox.stops = False
    sandbox.on_ready = runtime.request_stop
    assert launcher.run(args()) == 1
    assert sandbox.events == ["lock"] and sandbox.errors == []


def test_a_server_that_dies_ends_the_launcher(sandbox):
    def die():
        sandbox.servers[0].dead = True

    sandbox.on_ready = die
    assert launcher.run(args()) == 0
    assert sandbox.trays[0].stopped and "relaunch" not in str(sandbox.events)


def test_a_server_that_never_answers_shows_an_error(sandbox):
    def never_ready():
        sandbox.servers[0].ready = False

    sandbox.on_ready = never_ready
    assert launcher.run(args()) == 1
    # Only the waiting page was opened (it gives up by itself); never the application, no icon.
    assert sandbox.servers[0].stopped and sandbox.windows == [launcher.splash_url(8000)] and sandbox.trays == []
    assert "n'a pas pu démarrer" in sandbox.errors[0]


def test_no_free_port_shows_an_error(sandbox, monkeypatch):
    def no_port(preferred, wait):
        raise OSError("Aucun port libre trouvé pour NovaCompte.")

    monkeypatch.setattr(launcher, "choose_port", no_port)
    assert launcher.run(args()) == 1
    assert sandbox.servers == [] and "port" in sandbox.errors[0]


def test_second_launch_opens_a_window_on_the_running_one(sandbox):
    sandbox.acquired = False
    sandbox.running_port = 8002
    assert launcher.run(args()) == 0
    assert sandbox.windows == ["http://127.0.0.1:8002/"] and sandbox.servers == [] and sandbox.errors == []


def test_second_launch_with_nothing_answering_says_so_in_french(sandbox):
    sandbox.acquired = False
    assert launcher.run(args()) == 1
    assert sandbox.windows == [] and sandbox.servers == []
    assert sandbox.errors[0].startswith("NovaCompte démarre déjà ou ne répond pas")


def test_main_runs_in_launcher_mode_and_reports_a_crash(monkeypatch, sandbox):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "0")
    monkeypatch.setattr(launcher, "setup_logging", lambda: None)
    seen = []

    def crash(parsed):
        seen.append(runtime.launcher_mode())
        raise RuntimeError("unexpected")

    monkeypatch.setattr(launcher, "run", crash)
    assert launcher.main([]) == 1
    assert seen == [True]
    assert "n'a pas pu démarrer" in sandbox.errors[0]


def test_main_reports_a_missing_module_as_an_incomplete_install(monkeypatch, sandbox):
    monkeypatch.setattr(launcher, "setup_logging", lambda: None)

    def missing(parsed):
        raise ModuleNotFoundError("No module named 'uvicorn'")

    monkeypatch.setattr(launcher, "run", missing)
    assert launcher.main([]) == 1
    assert sandbox.errors == ["NovaCompte n'a pas pu démarrer : installation incomplète. Réinstallez NovaCompte."]


def test_a_broken_install_shows_a_message_box_and_logs_when_the_launcher_is_imported(tmp_path):
    """A NovaCompte module that cannot be imported: French message box (here recorded), traceback in the log."""
    import subprocess

    code = (
        "import ctypes, sys\n"
        "ctypes.windll.user32.MessageBoxW = lambda owner, text, title, flags: print('BOX', text)\n"
        "sys.modules['backend.runtime'] = None\n"
        "try:\n"
        "    import launcher.newmoney_launcher\n"
        "except SystemExit as exit:\n"
        "    print('EXIT', exit.code)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, timeout=60,
        env={**__import__("os").environ, "APPDATA": str(tmp_path), "PYTHONIOENCODING": "utf-8"},
    )
    out = result.stdout.decode("utf-8")
    assert "BOX NovaCompte n'a pas pu démarrer : installation incomplète. Réinstallez NovaCompte." in out, result.stderr
    assert "EXIT 1" in out
    log = (tmp_path / "New Money" / "logs" / "newmoney.log").read_text(encoding="utf-8")
    assert "import failed" in log and "backend.runtime" in log


# --- Helpers of the loop, with a fake clock ----------------------------------------------------


class FakeClock:
    """Clock advanced by the fake sleep."""

    def __init__(self) -> None:
        """Start at 100 s."""
        self.now = 100.0

    def __call__(self) -> float:
        """Current simulated time."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """Advance the simulated time instead of sleeping."""
        self.now += seconds


def test_wait_for_request_opens_the_window_only_when_no_page_comes_back(monkeypatch):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    for page_after, windows_expected in ((None, 1), (3, 0)):
        monkeypatch.setattr(runtime, "_requests", runtime._Requests())
        clock = FakeClock()
        server = FakeServer(8000, life=200)
        checks = []
        monkeypatch.setattr(launcher, "page_open", lambda: page_after is not None and len(checks) >= page_after)
        windows = []

        def sleep(seconds, clock=clock):
            checks.append(seconds)
            clock.sleep(seconds)

        outcome = launcher.wait_for_request(server, 25.0, lambda: windows.append(clock.now), poll=1.0,
                                            clock=clock, sleep=sleep)
        assert outcome == launcher.STOP  # the fake server ran out of life
        assert len(windows) == windows_expected
        if windows:
            assert windows[0] == pytest.approx(125.0)  # 25 s after the start of the wait, once


def test_wait_for_request_returns_restart_or_stop(monkeypatch):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    server = FakeServer(8000)
    for request, outcome in ((runtime.request_restart, launcher.RESTART), (runtime.request_stop, launcher.STOP)):
        monkeypatch.setattr(runtime, "_requests", runtime._Requests())
        clock = FakeClock()
        ticks = []

        def sleep(seconds, request=request, clock=clock):
            ticks.append(seconds)
            if len(ticks) == 3:
                request()
            clock.sleep(seconds)

        assert launcher.wait_for_request(server, poll=0.2, sleep=sleep) == outcome
        assert len(ticks) == 3


def test_wait_for_request_asks_each_time_the_last_window_closed(monkeypatch):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    due = iter([False, True, False, True, False])
    monkeypatch.setattr(launcher, "close_prompt_due", lambda: next(due, False))
    asked = []
    server = FakeServer(8000, life=5)
    clock = FakeClock()
    outcome = launcher.wait_for_request(server, poll=0.2, clock=clock, sleep=clock.sleep,
                                        on_window_closed=lambda: asked.append(clock.now))
    assert outcome == launcher.STOP
    assert len(asked) == 2


def test_wait_for_request_without_a_close_handler_never_asks(monkeypatch):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.setattr(launcher, "close_prompt_due", lambda: pytest.fail("checked without a handler"))
    clock = FakeClock()
    assert launcher.wait_for_request(FakeServer(8000, life=3), poll=0.2, clock=clock, sleep=clock.sleep) == launcher.STOP


@pytest.mark.parametrize(
    "answer, stops, background, window",
    [
        (launcher.IDYES, True, False, False),
        (0, True, False, False),  # the box could not be shown: quit, as before the question existed
        (launcher.IDNO, False, True, False),
        (2, False, True, True),  # IDCANCEL, also the cross of the box
    ],
)
def test_ask_on_close_acts_on_the_answer(monkeypatch, answer, stops, background, window):
    from backend import app_lifecycle

    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    answers = []
    monkeypatch.setattr(app_lifecycle, "close_prompt_answered", lambda keep_running: answers.append(keep_running))
    windows = []
    monkeypatch.setattr(launcher.edge, "open_app_window", windows.append)
    questions = []

    def ask(text):
        questions.append(text)
        return answer

    launcher.ask_on_close("http://127.0.0.1:8000/", ask=ask)

    assert "quitter NovaCompte" in questions[0] and "zone de notification" in questions[0]
    assert runtime.stop_requested() is stops
    assert answers == [background]
    assert windows == (["http://127.0.0.1:8000/"] if window else [])


def test_the_close_question_is_enabled_only_with_the_icon(sandbox, monkeypatch):
    sandbox.on_ready = runtime.request_stop
    assert launcher.run(args()) == 0
    assert sandbox.close_prompt == ["enabled"]

    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    sandbox.close_prompt.clear()
    monkeypatch.setattr(launcher, "_show_tray", lambda url: None)
    assert launcher.run(args()) == 0
    assert sandbox.close_prompt == []  # no icon, no way back to a background NovaCompte: it stops as before


def test_the_second_launcher_retries_find_running_for_ten_seconds(monkeypatch):
    clock = FakeClock()
    answers = iter([None] * 5 + [8001])
    monkeypatch.setattr(launcher.instance, "find_running", lambda ports=instance.DEFAULT_PORTS: next(answers))
    assert launcher.wait_for_running(10.0, clock=clock, sleep=clock.sleep) == 8001
    clock = FakeClock()
    monkeypatch.setattr(launcher.instance, "find_running", lambda ports=instance.DEFAULT_PORTS: None)
    assert launcher.wait_for_running(10.0, clock=clock, sleep=clock.sleep) is None
    assert 110.0 <= clock.now <= 111.0


def test_acquire_instance_retries_while_the_old_launcher_exits(monkeypatch):
    clock = FakeClock()
    answers = iter([False, False, True])
    monkeypatch.setattr(launcher.instance, "acquire", lambda name=instance.MUTEX_NAME: next(answers))
    assert launcher.acquire_instance(10.0, clock=clock, sleep=clock.sleep) is True
    monkeypatch.setattr(launcher.instance, "acquire", lambda name=instance.MUTEX_NAME: False)
    assert launcher.acquire_instance(0.0, clock=clock, sleep=clock.sleep) is False


def test_choose_port_waits_for_the_preferred_port_then_takes_another(monkeypatch):
    clock = FakeClock()
    tried = []

    def free_port(ports=instance.DEFAULT_PORTS):
        ports = list(ports)
        tried.append(ports)
        if ports == [8005]:
            raise OSError("busy")
        return 8000

    monkeypatch.setattr(launcher.instance, "free_port", free_port)
    assert launcher.choose_port(8005, 5.0, clock=clock, sleep=clock.sleep) == 8000
    assert tried[0] == [8005] and tried[-1] == list(instance.DEFAULT_PORTS) and len(tried) > 3
    tried.clear()
    assert launcher.choose_port(None, 5.0, clock=clock, sleep=clock.sleep) == 8000
    assert tried == [list(instance.DEFAULT_PORTS)]


def test_page_open_reads_the_open_pages():
    from backend import app_lifecycle

    app_lifecycle.reset()
    assert launcher.page_open() is False
    app_lifecycle.note_heartbeat("page-after-restart")
    try:
        assert launcher.page_open() is True
    finally:
        app_lifecycle.reset()


# --- Real server thread ------------------------------------------------------------------------


def _free_tcp_port() -> int:
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_server_thread_serves_health_then_stops_cleanly():
    port = _free_tcp_port()
    server = launcher.start_server(port)
    try:
        assert server.wait_ready(60.0) is True
        assert instance.find_running([port]) == port
    finally:
        server.stop()
    assert server.is_alive() is False
    assert instance.find_running([port]) is None


# --- Log ---------------------------------------------------------------------------------------


@pytest.fixture
def launcher_log():
    """Remove the handler setup_logging adds to the root logger, and restore the root level."""
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    named = {name: logging.getLogger(name).level for name in launcher.INFO_LOGGERS}
    raise_exceptions = logging.raiseExceptions
    yield
    for handler in root.handlers[:]:
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)
    for name, named_level in named.items():
        logging.getLogger(name).setLevel(named_level)
    logging.raiseExceptions = raise_exceptions


def test_log_goes_to_the_data_folder_when_it_exists(tmp_path, launcher_log):
    data = tmp_path / "Données d'été"
    data.mkdir()
    app_settings.write_data_dir(data)
    handler = launcher.setup_logging()
    assert isinstance(handler, logging.handlers.RotatingFileHandler)
    assert Path(handler.baseFilename) == data / "logs" / "newmoney.log"
    assert handler.maxBytes > 0 and handler.backupCount > 0


def test_log_goes_next_to_the_settings_before_a_folder_is_reachable(tmp_path, launcher_log):
    app_settings.write_data_dir(tmp_path / "Disque débranché")
    handler = launcher.setup_logging()
    assert Path(handler.baseFilename) == app_settings.settings_path().parent / "logs" / "newmoney.log"
    assert not (tmp_path / "Disque débranché").exists()


def test_missing_standard_streams_are_sent_to_the_log(monkeypatch, tmp_path, launcher_log):
    handler = launcher.setup_logging()
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    launcher.redirect_missing_streams()
    print("printed under pythonw")
    sys.stderr.write("Traceback line one\nline two\n")
    handler.flush()
    text = Path(handler.baseFilename).read_text(encoding="utf-8")
    assert "printed under pythonw" in text and "Traceback line one" in text and "line two" in text


class FailingHandler(logging.Handler):
    """A log file that cannot be written any more (disk full, data disk unplugged, file locked)."""

    def emit(self, record):
        """Fail like a locked or vanished log file, through logging's own error path."""
        try:
            raise PermissionError("[WinError 32] le fichier est utilisé par un autre processus")
        except PermissionError:
            self.handleError(record)


def test_a_failing_log_never_recurses_through_the_redirected_streams(monkeypatch, launcher_log):
    root = logging.getLogger()
    failing = FailingHandler()
    root.addHandler(failing)
    root.setLevel(logging.INFO)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    launcher.redirect_missing_streams()
    assert logging.raiseExceptions is False
    logging.getLogger("newmoney.test").info("written while the log fails")
    print("printed while the log fails")
    # Even with logging's error reports on, the stream drops what logging writes from inside it.
    logging.raiseExceptions = True
    logging.getLogger("newmoney.test").error("written while the log fails, reports on")
    sys.stderr.write("a line on stderr\n")
    root.removeHandler(failing)


def test_a_logger_without_handler_never_recurses_through_stderr(monkeypatch, launcher_log):
    """No handler at all: logging.lastResort writes to sys.stderr, which is the stream itself."""
    lonely = logging.getLogger("newmoney.test.lonely")
    monkeypatch.setattr(lonely, "propagate", False)
    monkeypatch.setattr(sys, "stderr", launcher._LogStream(lonely, logging.ERROR))
    lonely.error("nobody listens")
    sys.stderr.write("nobody listens either\n")


def test_without_a_log_the_missing_streams_go_to_devnull(monkeypatch, launcher_log):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    launcher.redirect_missing_streams(log_available=False)
    assert sys.stdout.name == sys.stderr.name == __import__("os").devnull
    print("lost")
    logging.getLogger("newmoney.test.nolog").error("lost too")
    sys.stdout.close()
    sys.stderr.close()


def test_the_log_keeps_other_libraries_at_warning(monkeypatch, tmp_path, launcher_log):
    # Another test may have built a uvicorn.Config with uvicorn's own logging setup, which stops
    # the "uvicorn" logger from propagating; the launcher passes log_config=None, so it propagates.
    monkeypatch.setattr(logging.getLogger("uvicorn"), "propagate", True)
    handler = launcher.setup_logging()
    logging.getLogger("mcp.server.streamable_http_manager").info("Created new transport with session ID: abc123")
    logging.getLogger("mcp.server.lowlevel").warning("a warning from mcp")
    logging.getLogger("backend.main").info("an info from NovaCompte")
    logging.getLogger("uvicorn.error").info("Uvicorn running")
    handler.flush()
    text = Path(handler.baseFilename).read_text(encoding="utf-8")
    assert "abc123" not in text
    assert "a warning from mcp" in text and "an info from NovaCompte" in text and "Uvicorn running" in text


@pytest.mark.real_security
def test_the_log_never_holds_the_password(monkeypatch, tmp_path, launcher_log):
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)
    root = tmp_path / "Nouveau dossier"
    root.mkdir()
    app_settings.write_data_dir(root)
    handler = launcher.setup_logging()
    security_state.lock()
    for name, value in (("DATA_ROOT", root), ("DATA_DIR", root / "data"), ("BACKUPS_DIR", root / "backups"),
                        ("IMPORTS_DIR", root / "imports"), ("LOGS_DIR", root / "logs"),
                        ("DB_PATH", root / "data" / "newmoney.db")):
        monkeypatch.setattr(db_module, name, value)
    with TestClient(app) as client:
        assert client.post("/security/setup", json={"password": PASSWORD}).status_code == 200
        client.post("/security/lock")
        assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
        client.post("/security/lock")
        assert client.post("/security/unlock", json={"password": PASSWORD + "x"}).status_code == 401
    security_state.lock()
    security_state.record_success("testclient")  # forget the retry delay of the wrong password
    logging.getLogger("newmoney.test").info("end of the password test")
    handler.flush()
    text = Path(handler.baseFilename).read_text(encoding="utf-8")
    assert "end of the password test" in text
    assert PASSWORD not in text


# --- start.bat, start.ps1, requirements --------------------------------------------------------


def test_start_scripts_refuse_to_start_when_new_money_runs():
    for name in ("start.bat", "start.ps1"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "-m launcher.instance" in text, name
        assert text.index("-m launcher.instance") < text.index("-m backend.serve"), name


def test_requirements_pin_the_icon_libraries():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").split()
    assert "pystray==0.19.5" in lines and "Pillow==13.0.0" in lines


def test_the_window_opens_on_the_waiting_page_before_the_server_is_ready(sandbox):
    windows_when_ready = []
    sandbox.on_ready = lambda: (windows_when_ready.append(list(sandbox.windows)), runtime.request_stop())
    assert launcher.run(args()) == 0
    assert windows_when_ready == [[launcher.splash_url(8000)]]
    assert launcher.splash_url(8000).startswith("file:///") and launcher.splash_url(8000).endswith("splash.html?port=8000&lang=fr")
    assert sandbox.windows == [launcher.splash_url(8000)]


def test_a_restart_opens_no_waiting_page(sandbox):
    runtime.request_stop()
    assert launcher.run(args("--restarted", "--port", "8000")) == 0
    assert launcher.splash_url(8000) not in sandbox.windows


def test_the_launcher_opens_the_window_itself_when_the_waiting_page_is_missing(sandbox, monkeypatch):
    monkeypatch.setattr(launcher, "SPLASH_PATH", launcher.SPLASH_PATH.with_name("absent.html"))
    runtime.request_stop()
    assert launcher.run(args()) == 0
    assert sandbox.windows == ["http://127.0.0.1:8000/"]
