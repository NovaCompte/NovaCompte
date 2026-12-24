"""The launcher of the Mac application, with a fake window and a fake server: runs on every system."""

import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from backend import app_lifecycle, platforms, runtime
from backend.services import folder_picker
from launcher import mac_launcher
from launcher import newmoney_launcher as common
from tests.test_launcher import FakeServer


class FakeWindow:
    """Stands for MacWindow: writes what it is asked in box.events; run lasts until finish."""

    def __init__(self, box, on_lock, on_quit):
        self.box, self.on_lock, self.on_quit = box, on_lock, on_quit
        self.over = threading.Event()

    def __getattr__(self, name):
        """Every order without an answer: show, hide, show_waiting_page, load, refuse_quit, page_locked."""
        return lambda *args: self.box.events.append((name, *args) if args else name)

    def run(self):
        assert self.over.wait(10), "the launcher never ended the window"

    def finish(self):
        self.box.events.append("finish")
        self.over.set()

    def alert(self, message, grave=True):
        self.box.alerts.append(message)
        self.box.events.append("alert")

    def ask_unsaved(self, then):
        self.box.events.append("ask unsaved")
        then(self.box.agrees)

    def read_restart_notice(self, then):
        then(self.box.notice)


@pytest.fixture
def box(monkeypatch):
    """Replace all the launcher touches outside this process; events holds what happened, in order."""
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    app_lifecycle.reset()
    box = SimpleNamespace(events=[], alerts=[], windows=[], servers=[], acquired=True, running_port=8004, port=8000,
                          on_ready=None, life=None, stops=True, agrees=True, notice="", refused_place=False)

    def start_server(port):
        box.events.append(("server", port))
        server = FakeServer(port, box.on_ready, box.life, box.stops)
        real_stop = server.stop
        server.stop = lambda: box.events.append("server stops") or real_stop()
        box.servers.append(server)
        return server

    def open_window(on_lock, on_quit):
        box.windows.append(FakeWindow(box, on_lock, on_quit))
        return box.windows[-1]

    def acquire(wait):
        box.events.append(("lock file", wait))
        return box.acquired

    def choose_port(preferred, wait):
        box.events.append(("port", preferred))
        return box.port

    monkeypatch.setattr(mac_launcher, "make_window", open_window)
    monkeypatch.setattr(mac_launcher, "on_main", lambda function, *args: function(*args))
    monkeypatch.setattr(mac_launcher, "in_background", lambda function: function())
    monkeypatch.setattr(mac_launcher, "wake_running", lambda: box.events.append("wake the other"))
    monkeypatch.setattr(mac_launcher, "relaunch", lambda port: box.events.append(("relaunch", port)))
    monkeypatch.setattr(mac_launcher, "must_be_installed_first", lambda: box.refused_place)
    monkeypatch.setattr(common, "acquire_instance", acquire)
    monkeypatch.setattr(common, "wait_for_running", lambda timeout: box.running_port)
    monkeypatch.setattr(common, "choose_port", choose_port)
    monkeypatch.setattr(common, "start_server", start_server)
    monkeypatch.setattr(common, "lock_app", lambda: box.events.append("locked"))
    monkeypatch.setattr(common, "setup_logging", lambda: None)
    monkeypatch.setattr(common, "redirect_missing_streams", lambda log_available: None)
    monkeypatch.setattr(common, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(common.instance, "release", lambda name=None: box.events.append("lock file freed"))
    monkeypatch.setattr(folder_picker, "_native_picker", None)
    yield box
    app_lifecycle.reset()


def test_the_order_of_a_start_and_of_a_stop(box):
    box.on_ready = runtime.request_stop
    assert mac_launcher.main([]) == 0
    assert box.events == [
        ("lock file", 0.0), ("port", None), ("server", 8000), ("show_waiting_page", common.splash_url(8000), "http://127.0.0.1:8000/"), "show",
        ("load", "http://127.0.0.1:8000/"), "hide", "server stops", "locked", "finish"]
    assert box.alerts == []


def test_a_stop_asked_while_the_server_starts_is_served_at_once(box, monkeypatch):
    monkeypatch.setattr(mac_launcher, "READY_CHECK_SECONDS", 0.01)

    def quit_early():
        box.windows[0].on_quit()

    box.on_ready = quit_early
    real_start = common.start_server

    def never_ready(port):
        server = real_start(port)
        server.ready = False
        return server

    monkeypatch.setattr(common, "start_server", never_ready)
    assert mac_launcher.main([]) == 0
    assert "server stops" in box.events and box.events[-1] == "finish"
    assert not any(event[0] == "load" for event in box.events if isinstance(event, tuple))
    assert box.alerts == []


def test_the_window_gives_its_folder_dialog_and_nothing_stops_by_itself(box, monkeypatch):
    seen = {}

    def look():
        seen["picker"] = folder_picker._native_picker
        runtime.request_stop()

    monkeypatch.setattr(app_lifecycle, "stay_open", lambda: (box.events.append("stay open"), look()))
    assert mac_launcher.main([]) == 0
    seen["picker"]("/Users/claire")
    assert box.events[-1] == ("pick_folder", "/Users/claire")
    assert "stay open" in box.events


def test_a_second_launch_wakes_the_first_window(box):
    box.acquired = False
    assert mac_launcher.main([]) == 0
    assert box.events == [("lock file", 0.0), "wake the other"]
    assert box.alerts == [] and box.servers == []


def test_a_second_launch_says_when_the_first_one_does_not_answer(box):
    box.acquired, box.running_port = False, None
    assert mac_launcher.main([]) == 1
    assert box.alerts == [common.ALREADY_STARTING_MESSAGE]


def test_a_restart_frees_everything_before_the_new_process(box):
    box.port = 8003
    box.on_ready = runtime.request_restart
    assert mac_launcher.main([]) == 0
    assert box.events[-5:] == ["server stops", "locked", "lock file freed", ("relaunch", 8003), "finish"]
    assert "hide" not in box.events  # the page says that NovaCompte restarts


def test_a_notice_of_the_page_is_read_before_the_restart(box):
    """The new process has a page of its own: what the old one showed would go away unread."""
    box.on_ready, box.notice = runtime.request_restart, "L'ancien dossier reste à sa place."
    assert mac_launcher.main([]) == 0
    assert box.alerts == [box.notice]
    assert box.events.index("alert") < box.events.index(("relaunch", 8000))


def test_a_restarted_launcher_waits_for_the_old_one_and_follows_the_port(box):
    """Another program took the port meanwhile: the window goes to the new one."""
    box.port = 8001
    box.on_ready = runtime.request_stop
    assert mac_launcher.main(["--restarted", "--port", "8000"]) == 0
    assert box.events[0] == ("lock file", common.MUTEX_WAIT_SECONDS)
    assert ("port", 8000) in box.events
    assert ("load", "http://127.0.0.1:8001/") in box.events


def test_a_request_that_never_ends_prevents_the_restart(box):
    box.on_ready, box.stops = runtime.request_restart, False
    assert mac_launcher.main([]) == 1
    assert "lock file freed" not in box.events and ("relaunch", 8000) not in box.events
    assert "redémarrer" in box.alerts[0]
    assert box.events[-1] == "finish"


def test_a_relaunch_that_fails_is_told(box, monkeypatch):
    def broken(port):
        raise OSError("open: not found")

    monkeypatch.setattr(mac_launcher, "relaunch", broken)
    box.on_ready = runtime.request_restart
    assert mac_launcher.main([]) == 1
    assert "redémarrer" in box.alerts[0]


@pytest.mark.parametrize("agrees", [True, False])
def test_quit_asks_about_unsaved_input(box, monkeypatch, agrees):
    box.agrees = agrees
    looks = []

    def is_alive(self):
        """The first look presses Quitter; a refusal leaves NovaCompte running until a later stop."""
        looks.append(runtime.stop_requested())
        if len(looks) == 1:
            box.windows[0].on_quit()
        elif len(looks) == 4:
            runtime.request_stop()
        return True

    monkeypatch.setattr(FakeServer, "is_alive", is_alive)
    assert mac_launcher.main([]) == 0
    assert "ask unsaved" in box.events
    assert ("refuse_quit" in box.events) is (not agrees)
    if agrees:
        assert len(looks) < 4  # stopped by the user's answer
    else:
        assert looks[:4] == [False] * 4  # nothing stopped after the refusal


def test_the_lock_menu_locks_then_shows_the_lock_screen(box):
    def press():
        box.windows[0].on_lock()
        runtime.request_stop()

    box.on_ready = press
    assert mac_launcher.main([]) == 0
    assert "page_locked" in box.events
    assert box.events.index("locked") < box.events.index("page_locked")


def test_a_failed_start_is_told(box, monkeypatch):
    box.life = 0
    real = common.start_server

    def dead(port):
        server = real(port)
        server.ready = False
        return server

    monkeypatch.setattr(common, "start_server", dead)
    assert mac_launcher.main([]) == 1
    assert "n'a pas pu démarrer" in box.alerts[0]
    assert box.events[-1] == "finish"


def test_a_server_that_dies_is_told(box):
    """The window goes away with the server: without a message NovaCompte would seem to vanish."""
    box.life = 2
    assert mac_launcher.main([]) == 1
    assert "s'est arrêté à cause d'une erreur" in box.alerts[0]


def test_no_free_port_is_told(box, monkeypatch):
    def none_free(preferred, wait):
        raise OSError("no port")

    monkeypatch.setattr(common, "choose_port", none_free)
    assert mac_launcher.main([]) == 1
    assert box.alerts == [common.NO_PORT_MESSAGE]


def test_an_unexpected_error_ends_with_a_message(box, monkeypatch):
    def broken():
        raise RuntimeError("broken")

    monkeypatch.setattr(app_lifecycle, "stay_open", broken)
    assert mac_launcher.main([]) == 1
    assert "n'a pas pu démarrer" in box.alerts[0]
    assert "server stops" in box.events and box.events[-1] == "finish"


# --- Where the application is ----------------------------------------------------------------------


def test_an_application_opened_from_its_disk_image_asks_to_be_installed(box):
    box.refused_place = True
    assert mac_launcher.main([]) == 1
    assert box.alerts == [mac_launcher.INSTALL_FIRST_MESSAGE]
    assert box.servers == [] and not any("lock file" in str(event) for event in box.events)


@pytest.mark.parametrize("path, read_only, expected", [
    ("/Applications/NovaCompte.app/Contents/Resources/launcher/mac_launcher.py", False, False),
    ("/Volumes/NovaCompte/NovaCompte.app/Contents/Resources/launcher/mac_launcher.py", True, True),
    ("/Volumes/Disque externe/Applications/NovaCompte.app/Contents/Resources/launcher/mac_launcher.py", False, False),
    ("/private/var/folders/x/T/AppTranslocation/ABC/d/NovaCompte.app/Contents/Resources/launcher/mac_launcher.py", True, True),
])
def test_places_where_novacompte_cannot_stay(monkeypatch, path, read_only, expected):
    """A disk image goes away, and macOS moves an application not yet installed at each start. An external disk is fine."""
    monkeypatch.setattr(mac_launcher, "_on_read_only_disk", lambda place: read_only)
    assert mac_launcher.must_be_installed_first(path) is expected


@pytest.mark.parametrize("path, expected", [
    ("/Applications/NovaCompte.app/Contents/Resources/launcher/mac_launcher.py", "/Applications/NovaCompte.app"),
    ("/Users/claire/code/launcher/mac_launcher.py", None),
])
def test_the_application_that_holds_the_launcher(path, expected):
    bundle = mac_launcher.bundle_path(path)
    assert (bundle.as_posix() if bundle else None) == expected


def _relaunch_after(monkeypatch, tmp_path, opener, seconds):
    """Relaunch from a process that ends after seconds, with opener as the open command; return when it ended and the helper."""
    helpers = []
    real_popen = subprocess.Popen
    old = real_popen([sys.executable, "-c", f"import time; time.sleep({seconds})"])
    monkeypatch.setattr(mac_launcher, "OPEN", str(opener))
    monkeypatch.setattr(mac_launcher, "bundle_path", lambda: tmp_path / "Nova Compte.app")
    monkeypatch.setattr(mac_launcher.os, "getpid", lambda: old.pid)
    monkeypatch.setattr(mac_launcher.subprocess, "Popen", lambda *args, **options: helpers.append(real_popen(*args, **options)))
    mac_launcher.relaunch(8003)
    old.wait(20)  # as macOS does, take note of the end: the process is really gone
    return time.time(), helpers[0]


def _script(path, text):
    """Write an executable shell script."""
    path.write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.mark.skipif(os.name == "nt", reason="needs /bin/sh")
def test_the_new_process_starts_once_the_old_one_is_gone(monkeypatch, tmp_path):
    """With both alive, the Dock counts two applications and keeps two icons."""
    opened = tmp_path / "opened"
    opener = _script(tmp_path / "open", f'printf "%s\\n" "$@" > "{opened}"')
    ended, helper = _relaunch_after(monkeypatch, tmp_path, opener, 1.5)
    assert helper.wait(20) == 0
    assert opened.read_text(encoding="utf-8").splitlines() == [
        "-n", str(tmp_path / "Nova Compte.app"), "--args", "--restarted", "--port", "8003"]
    assert opened.stat().st_mtime > ended - 0.2


@pytest.mark.skipif(os.name == "nt", reason="needs /bin/sh")
def test_a_new_process_that_macos_refuses_is_told(monkeypatch, tmp_path):
    """The old NovaCompte is gone by then: the helper gives the message itself."""
    told = tmp_path / "told"
    monkeypatch.setattr(mac_launcher, "OSASCRIPT", str(_script(tmp_path / "osascript", f'printf "%s\\n" "$@" > "{told}"')))
    _, helper = _relaunch_after(monkeypatch, tmp_path, _script(tmp_path / "open", "exit 1"), 0)
    helper.wait(20)
    assert "redémarrer" in told.read_text(encoding="utf-8").splitlines()[-1]


def test_a_broken_installation_is_told_without_the_modules(monkeypatch, tmp_path):
    """The message and the log use Python and macOS only: any module of NovaCompte may be the broken one."""
    calls = []
    monkeypatch.setattr(mac_launcher.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(mac_launcher.subprocess, "run", lambda command, **options: calls.append(command))
    mac_launcher.report_broken_install()
    log = tmp_path / "Library" / "Application Support" / "NovaCompte" / "logs" / "newmoney.log"
    assert "import failed" in log.read_text(encoding="utf-8")
    assert calls[0][0] == "/usr/bin/osascript" and "installation incomplète" in calls[0][-1]


def test_the_log_of_a_broken_installation_goes_beside_the_settings(monkeypatch, tmp_path):
    from backend import app_settings

    monkeypatch.delenv(app_settings.SETTINGS_ENV, raising=False)
    monkeypatch.setattr(platforms, "is_mac", lambda: True)
    monkeypatch.setattr(mac_launcher.Path, "home", lambda: tmp_path)
    assert mac_launcher.broken_install_log() == app_settings.settings_path().parent / "logs" / common.LOG_FILE_NAME


def test_the_launcher_finds_the_code_when_python_does_not_add_its_folder(tmp_path):
    """The starter of the application runs an isolated Python: the folder of the script is not in its search path."""
    home = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}  # where a broken install would write
    answer = subprocess.run([sys.executable, "-I", str(mac_launcher.ROOT / "launcher" / "mac_launcher.py"), "--help"],
                            cwd=tmp_path, env=os.environ | home, capture_output=True, text=True, timeout=60)
    assert answer.returncode == 0, answer.stderr
    assert "--restarted" in answer.stdout
