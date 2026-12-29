"""Launcher of NovaCompte on a Mac: one process holds the window, the server and the lock of the single instance.

The steps are those of the Windows launcher (launcher.newmoney_launcher, whose functions are used here):
lock, free port, server on a thread of its own, waiting page, then the application. What differs:

- the window belongs to this process (launcher.mac_window). Closing it only hides it, so NovaCompte
  never stops by itself (app_lifecycle.stay_open): the user quits with Cmd+Q, the menu or the Dock;
- the main thread belongs to macOS, for the window. A second thread follows the server and the
  requests of backend.runtime (_Run._work), and goes to the main thread for each window order;
- quitting first asks about unsaved input; a refusal also cancels the shutdown of the Mac;
- a restart (another account folder) is a new process with a new window. A notice the page shows at
  that time is read out before, else it would go away unread;
- a second launch only brings the window of the first one forward.

Nothing here imports the modules of macOS before make_window, so the tests run on every system.
"""

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
if sys.path and Path(sys.path[0] or ".").resolve() == Path(__file__).resolve().parent:
    del sys.path[0]  # started as a script: the packages are one folder up
if str(ROOT) not in sys.path:
    # The starter of the application runs an isolated Python, which adds no folder of its own.
    sys.path.insert(0, str(ROOT))

INCOMPLETE_INSTALL_MESSAGE = (
    "NovaCompte n'a pas pu démarrer : installation incomplète. "
    "Téléchargez NovaCompte de nouveau et remplacez l'application."
)
INSTALL_FIRST_MESSAGE = (
    "NovaCompte n'est pas encore installé. Faites glisser l'icône NovaCompte dans le dossier Applications, "
    "puis ouvrez NovaCompte depuis ce dossier."
)
SERVER_ENDED_MESSAGE = "NovaCompte s'est arrêté à cause d'une erreur : relancez-le. Le détail est dans le journal : {log}"
READY_CHECK_SECONDS = 1.0
"""How often the wait for the server looks whether the user wants to quit."""
NOTICE_SECONDS = 3.0
"""How long the page may take to give its notice before a restart."""
OPEN = "/usr/bin/open"
OSASCRIPT = "/usr/bin/osascript"
RELAUNCH_SCRIPT = """
old=$1 osascript=$2 failed=$3
shift 3
tries=0
while kill -0 "$old" 2>/dev/null && [ "$tries" -lt 300 ]; do
    sleep 0.1
    tries=$((tries + 1))
done
"$@" || exec "$osascript" -e 'on run argv' -e 'display alert "NovaCompte" message (item 1 of argv) as critical' -e 'end run' "$failed"
"""
"""Wait for the end of a process (30 s at most), then run a command; tell the user when it fails.
Arguments: the process, osascript, the message of a failure, then the command."""


def broken_install_log() -> Path:
    """The log beside the settings, without the help of any module of NovaCompte."""
    return Path.home() / "Library" / "Application Support" / "NovaCompte" / "logs" / "newmoney.log"


def report_broken_install() -> None:
    """A module cannot be imported: write the error being handled to the log and tell the user. Never raises.

    The message goes through osascript, part of macOS: the module that shows windows may be the broken one.
    """
    import traceback

    try:
        path = broken_install_log()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} CRITICAL newmoney.launcher: import failed\n")
            log.write(traceback.format_exc())
    except Exception:
        pass
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", "on run argv", "-e",
             'display alert "NovaCompte" message (item 1 of argv) as critical', "-e", "end run", INCOMPLETE_INSTALL_MESSAGE],
            capture_output=True)
    except Exception:
        pass


try:
    from backend import app_lifecycle, app_settings, platforms, runtime  # noqa: F401 - checked before the next line
    from backend.services import folder_picker
    from launcher import edge, instance  # noqa: F401 - newmoney_launcher reports these in the Windows way
    from launcher import newmoney_launcher as common
    from launcher.texts import tr
except Exception:
    report_broken_install()
    raise SystemExit(1)

logger = logging.getLogger("newmoney.launcher")


# --- macOS, behind functions that the tests replace -------------------------------------------


def make_window(on_lock: Callable[[], None], on_quit: Callable[[], None]):
    """Build the window, not shown yet (see launcher.mac_window.MacWindow)."""
    from launcher.mac_window import MacWindow

    return MacWindow(on_lock, on_quit)


def on_main(function: Callable, *args):
    """Run function on the main thread and return its result (see launcher.mac_window.run_on_main)."""
    from launcher.mac_window import run_on_main

    return run_on_main(function, *args)


def wake_running() -> None:
    """Bring the window of the NovaCompte already running forward."""
    from launcher.mac_window import wake_other

    wake_other()


def in_background(function: Callable[[], None]) -> None:
    """Run function on a thread of its own: the window never freezes meanwhile."""
    threading.Thread(target=function, daemon=True).start()


# --- The application on the disk --------------------------------------------------------------


def bundle_path(path: str = __file__) -> Path | None:
    """The NovaCompte.app that holds this file, or None when it runs from the source code."""
    return next((parent for parent in Path(path).parents if parent.suffix == ".app"), None)


def _on_read_only_disk(path: str) -> bool:
    """Tell whether path is on a disk that cannot be written, as a disk image is."""
    return bool(os.statvfs(path).f_flag & os.ST_RDONLY)


def must_be_installed_first(path: str = __file__) -> bool:
    """Tell whether NovaCompte was opened from its disk image, or before the user put it in a folder.

    The image goes away with the first restart of the Mac. As for an application just downloaded and
    not moved, macOS runs it from a hidden copy with another path each time (AppTranslocation).
    An application kept on an external disk is fine.
    """
    return "/AppTranslocation/" in path or (path.startswith("/Volumes/") and _on_read_only_disk(path))


def relaunch(port: int) -> None:
    """Have a new NovaCompte take over on port as soon as this process ends; raise OSError when nothing can start.

    macOS opens the application, so the new process depends on nothing of this one. A small helper
    waits for the end of this process first: with both alive, the Dock counts two applications and
    keeps two icons. It also tells the user when macOS refuses to open the new one, as this process
    is gone by then. -n: an old process that takes too long to end must not be brought forward
    instead. From the source code, which has no icon of its own, the same Python runs this file.
    """
    arguments = ["--restarted", "--port", str(port)]
    bundle = bundle_path()
    if bundle is None:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *arguments], cwd=ROOT, start_new_session=True)
        return
    subprocess.Popen(
        ["/bin/sh", "-c", RELAUNCH_SCRIPT, "sh", str(os.getpid()), OSASCRIPT, common._with_log(common.RESTART_FAILED_MESSAGE),
         OPEN, "-n", str(bundle), "--args", *arguments],
        cwd="/", start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --- The life of NovaCompte -------------------------------------------------------------------


class _Run:
    """One NovaCompte from its lock to its end."""

    def __init__(self, args) -> None:
        """args: see newmoney_launcher.parse_args."""
        self.args = args
        self.window = make_window(self._lock_asked, self._quit_asked)
        self.server = None
        self.port = 0
        self.code = 1

    def run(self) -> int:
        """Launch NovaCompte and serve macOS until the end; return the exit code. On the main thread."""
        if must_be_installed_first():
            self._tell(INSTALL_FIRST_MESSAGE)
            return 1
        if not common.acquire_instance(common.MUTEX_WAIT_SECONDS if self.args.restarted else 0.0):
            logger.info("NovaCompte already runs: its window comes forward")
            wake_running()
            if common.wait_for_running(common.RUNNING_WAIT_SECONDS) is None:
                self._tell(common.ALREADY_STARTING_MESSAGE)
                return 1
            return 0
        try:
            self.port = common.choose_port(self.args.port, common.PORT_WAIT_SECONDS if self.args.port else 0.0)
        except OSError:
            logger.exception("No free port")
            self._tell(common.NO_PORT_MESSAGE)
            return 1
        self.server = common.start_server(self.port)
        self.window.show_waiting_page(common.splash_url(self.port), common.app_url(self.port))
        self.window.show()
        threading.Thread(target=self._follow, name="launcher", daemon=True).start()
        self.window.run()
        return self.code

    # What the user asks, on the main thread

    def _lock_asked(self) -> None:
        """Menu Verrouiller: lock, then show the lock screen at once."""
        def lock() -> None:
            common.lock_app()
            on_main(self.window.page_locked)

        in_background(lock)

    def _quit_asked(self) -> None:
        """Cmd+Q, the Dock or the shutdown of the Mac: end NovaCompte unless the user keeps an unsaved input."""
        def answered(agreed: bool) -> None:
            if agreed:
                runtime.request_stop()
            else:
                self.window.refuse_quit()

        self.window.ask_unsaved(answered)

    # The rest, on the thread of the launcher

    def _follow(self) -> None:
        """Follow NovaCompte to its end, then close the window whatever happened."""
        try:
            self.code = self._work()
        except Exception:
            logger.exception("The launcher failed")
            self._tell(common._with_log(common.STARTUP_FAILED_MESSAGE))
            self._stop_server()
        finally:
            on_main(self.window.finish)

    def _work(self) -> int:
        """Wait for the server, show the application, then serve the stop and restart requests; return the exit code."""
        if not self._wait_ready():
            self._stop_server()
            if runtime.stop_requested():
                return 0
            self._tell(common._with_log(common.STARTUP_FAILED_MESSAGE))
            return 1
        folder_picker.set_native_picker(lambda initial: on_main(self.window.pick_folder, initial))
        app_lifecycle.stay_open()
        url = common.app_url(self.port)
        logger.info("NovaCompte listens on %s", url)
        on_main(self.window.load, url)
        outcome = common.wait_for_request(self.server)
        logger.info("NovaCompte stops (%s)", outcome)
        if outcome == common.STOP:
            failed = not runtime.stop_requested()  # the server ended by itself
            on_main(self.window.hide)
            self._stop_server()
            if failed:
                self._tell(common._with_log(SERVER_ENDED_MESSAGE))
            return int(failed)
        return self._restart()

    def _wait_ready(self) -> bool:
        """Wait for the server; False when it failed, took too long, or the user quits meanwhile."""
        deadline = time.monotonic() + common.STARTUP_TIMEOUT_SECONDS
        while not runtime.stop_requested():
            if self.server.wait_ready(READY_CHECK_SECONDS):
                return True
            if not self.server.is_alive() or time.monotonic() >= deadline:
                return False
        return False

    def _stop_server(self) -> bool:
        """Stop the server and lock the data; False when a request still runs."""
        stopped = self.server.stop()
        common.lock_app()
        return stopped

    def _restart(self) -> int:
        """Stop the server, free the lock and start a new NovaCompte; return the exit code."""
        if not self._stop_server():
            # The lock is kept: a new server must not meet the request that still runs.
            logger.error("The server is still busy: NovaCompte ends without restarting")
            self._tell(common._with_log(common.RESTART_FAILED_MESSAGE))
            return 1
        notice = self._restart_notice()
        if notice:
            on_main(self.window.alert, notice, False)
        if runtime.stop_requested():
            return 0  # the user quits meanwhile
        instance.release()
        try:
            relaunch(self.port)
        except OSError:
            logger.exception("The new NovaCompte could not start")
            self._tell(common._with_log(common.RESTART_FAILED_MESSAGE))
            return 1
        return 0

    def _restart_notice(self) -> str:
        """What the page tells the user about the change that asks for a restart, or an empty text."""
        answered, box = threading.Event(), [""]

        def keep(notice: str) -> None:
            box[0] = notice
            answered.set()

        on_main(self.window.read_restart_notice, keep)
        answered.wait(NOTICE_SECONDS)
        return box[0]

    def _tell(self, message: str) -> None:
        """Log message and show it, translated."""
        message = tr(message)
        logger.error("Message shown to the user: %s", message)
        on_main(self.window.alert, message)


def main(argv: list[str] | None = None) -> int:
    """Entry point: launcher mode, log, then one _Run; return the exit code."""
    args = common.parse_args(argv)
    os.environ[runtime.LAUNCHER_ENV] = "1"
    handler = common.setup_logging()
    common.redirect_missing_streams(log_available=handler is not None)
    logger.info("NovaCompte launcher starts (process %s%s)", os.getpid(), ", after a restart" if args.restarted else "")
    try:
        return _Run(args).run()
    except Exception:
        logger.exception("The launcher failed before the window")
        report_broken_install()
        return 1


if __name__ == "__main__":
    sys.exit(main())
