r"""Windows launcher of NovaCompte, started by pythonw.exe (no console window).

It takes the single-instance mutex (when another NovaCompte holds it, it opens a window on that
one and ends), picks a free port, runs uvicorn on a thread of its own on 127.0.0.1, waits for
/health, opens the app window (Edge --app; from the start on a waiting page that goes to the
application once the server answers, see show_splash) and shows the notification area icon. Then it waits
for one of the process-level requests of backend.runtime:

- request_stop ("Quitter" in the icon menu, or no NovaCompte page open any more: see
  backend.app_lifecycle): the server stops gracefully (requests in progress end first), the
  database is locked (engine closed), the icon goes away and the process ends.
- the last window closed (the cross of the Edge window): once the icon is shown, the launcher
  asks in a Windows message box whether to quit NovaCompte (Oui), keep it in the background
  with its icon (Non) or open the window again (Annuler). A page cannot change what the
  cross of an Edge app window does, so the question comes once the window is gone (see
  ask_on_close). Without the icon there would be no way back to a background NovaCompte: it
  then stops as before.
- request_restart (the data folder was chosen or moved): the data paths are read once per
  process, so the server stops the same way, the mutex is freed, a new launcher process starts
  with --restarted --port <same port>, and this one ends. The new process takes the mutex
  (retrying while the old one exits), listens on the same port so the page that waits for the
  restart finds it, and opens a window only when no page came back within RECONNECT_SECONDS
  (stop and restart requests are still served during that wait). When the old server cannot
  stop in time (a request still running), the mutex is kept and nothing is relaunched.
  A new process rather than os.execv: on Windows execv starts a new process anyway, without
  quoting the arguments that contain spaces.

Log: <data folder>\logs\newmoney.log, or the logs folder next to the settings file
(%APPDATA%\New Money\logs) while no data folder is reachable; rotated. It holds no secret:
passwords only travel in request bodies, which nothing logs, and the access log is off. Only
NovaCompte's own loggers and uvicorn.error write INFO; the others (MCP sessions, tool errors)
only WARNING and above. Startup errors are also shown in a Windows message box, in the language of NovaCompte (launcher.texts); a
module that cannot be imported (incomplete install) gives its own message.
"""

import argparse
import ctypes
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
if sys.path and Path(sys.path[0] or ".").resolve() == Path(__file__).resolve().parent:
    # Started as a script (pythonw launcher\newmoney_launcher.py): the packages are one folder up.
    sys.path[0] = str(ROOT)

INCOMPLETE_INSTALL_MESSAGE = "NovaCompte n'a pas pu démarrer : installation incomplète. Réinstallez NovaCompte."


def _report_broken_install() -> None:
    """A module of NovaCompte cannot be imported: write the traceback where the log goes, if possible, and say so.

    Uses the standard library only (the failing import may be any NovaCompte module), and never raises.
    """
    import traceback

    try:
        appdata = os.environ.get("APPDATA")
        folder = (Path(appdata) if appdata else Path.home() / "AppData" / "Roaming") / "New Money" / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "newmoney.log", "a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} CRITICAL newmoney.launcher: import failed\n")
            log.write(traceback.format_exc())
    except Exception:
        pass
    try:
        ctypes.windll.user32.MessageBoxW(None, INCOMPLETE_INSTALL_MESSAGE, "NovaCompte", 0x10 | 0x40000)
    except Exception:
        pass


try:
    from backend import app_settings, platforms, runtime  # neither reads the data folder
    from launcher import edge, instance
    from launcher.texts import language, tr
except Exception:
    _report_broken_install()
    raise SystemExit(1)

logger = logging.getLogger("newmoney.launcher")

HOST = instance.HOST
APP = "backend.main:app"
LOG_FILE_NAME = "newmoney.log"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUP_COUNT = 3
INFO_LOGGERS = ("newmoney", "backend", "uvicorn.error")
"""Loggers kept at INFO in the log; every other one only from WARNING (MCP session ids, tool error texts)."""

POLL_SECONDS = 0.2
STARTUP_TIMEOUT_SECONDS = 60.0
"""How long the server may take to answer /health (the first start imports a lot)."""
RUNNING_WAIT_SECONDS = 10.0
"""How long a second launcher waits for the first one's server before giving up."""
MUTEX_WAIT_SECONDS = 10.0
"""How long a restarted launcher waits for the old process to free the mutex."""
PORT_WAIT_SECONDS = 5.0
"""How long a restarted launcher waits for the old server's port before taking another."""
RECONNECT_SECONDS = 25.0
"""After a restart, how long a page has to come back before a window opens.

The page that asked for the restart polls every second and reloads (heartbeat at load); any other
open page is seen at its next heartbeat, hence longer than the 20 s between two heartbeats.
"""
GRACEFUL_SHUTDOWN_SECONDS = 10
"""How long a stop waits for the requests in progress (and open MCP streams) before cutting them.

An open MCP stream (Claude connected) never ends by itself, so every stop used to wait the whole
delay: with 60 s, "Quitter" in the notification area seemed to do nothing for a minute, and the
single-instance lock stayed taken meanwhile. A request cut short rolls back (SQLite transactions)."""
SERVER_JOIN_MARGIN_SECONDS = 15.0

RESTART = "restart"
STOP = "stop"

MB_ICONERROR = 0x10
MB_TOPMOST = 0x40000
MB_YESNOCANCEL = 0x3
MB_ICONQUESTION = 0x20
MB_SETFOREGROUND = 0x10000
IDYES = 6
IDNO = 7

CLOSE_QUESTION = (
    "Vous avez fermé la fenêtre de NovaCompte. Voulez-vous quitter NovaCompte ?\n\n"
    "Oui : quitter NovaCompte.\n"
    "Non : le réduire dans la zone de notification, près de l'horloge. "
    "Cliquez sur son icône pour rouvrir la fenêtre.\n"
    "Annuler : rouvrir la fenêtre."
)

ALREADY_STARTING_MESSAGE = "NovaCompte démarre déjà ou ne répond pas. Patientez quelques secondes, puis relancez-le."
NO_PORT_MESSAGE = (
    "NovaCompte ne trouve aucun port libre entre 8000 et 8010 sur cet ordinateur. "
    "Fermez le programme qui les occupe, puis relancez NovaCompte."
)
STARTUP_FAILED_MESSAGE = "NovaCompte n'a pas pu démarrer. Le détail est dans le journal : {log}"
RESTART_FAILED_MESSAGE = "NovaCompte n'a pas pu redémarrer : relancez-le. Le détail est dans le journal : {log}"

_log_file: Path | None = None
"""The log file in use, named in the error messages."""


# --- Log ---------------------------------------------------------------------------------------


def log_folders() -> list[Path]:
    """Return where the log may go, best first: the data folder's logs (when it exists), then next to the settings."""
    beside_settings = app_settings.settings_path().parent / "logs"
    data_dir = app_settings.read_data_dir()
    if data_dir is not None and data_dir.is_dir():
        return [data_dir / "logs", beside_settings]
    return [beside_settings]


def setup_logging() -> logging.Handler | None:
    """Send the root logger to a rotating newmoney.log in the first usable log folder; return its handler.

    The root logger stays at WARNING; INFO_LOGGERS are set to INFO.

    None when no folder can be written (the launcher then runs without a log).
    """
    global _log_file
    for folder in log_folders():
        try:
            platforms.create_folder(folder)
            handler = logging.handlers.RotatingFileHandler(
                folder / LOG_FILE_NAME, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
            )
        except OSError:
            continue
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.addHandler(handler)
        root.setLevel(logging.WARNING)
        for name in INFO_LOGGERS:
            logging.getLogger(name).setLevel(logging.INFO)
        _log_file = folder / LOG_FILE_NAME
        return handler
    return None


class _LogStream:
    """A text stream that sends each written line to a logger (pythonw gives no stdout nor stderr).

    When logging itself fails (disk full, data disk unplugged, log file locked), its error paths
    write to sys.stderr, which is this stream: a write made while this thread is already inside
    one is dropped, so a failing log never recurses.
    """

    def __init__(self, target: logging.Logger, level: int) -> None:
        """Write to target at level."""
        self._target = target
        self._level = level
        self._buffer = ""
        self._lock = threading.Lock()
        self._inside = threading.local()

    def _busy(self) -> bool:
        """Tell whether this thread is already logging through this stream."""
        return getattr(self._inside, "active", False)

    def _log(self, lines: list[str]) -> None:
        """Log the non-blank lines, marking this thread as inside the stream meanwhile."""
        self._inside.active = True
        try:
            for line in lines:
                if line.strip():
                    self._target.log(self._level, line.rstrip())
        finally:
            self._inside.active = False

    def write(self, text: str) -> int:
        """Log every complete line; keep the rest until the next write or flush."""
        if self._busy():
            return len(text)  # written by logging's own error path: dropped
        with self._lock:
            self._buffer += text
            *lines, self._buffer = self._buffer.split("\n")
        self._log(lines)
        return len(text)

    def flush(self) -> None:
        """Log what is left of the current line."""
        if self._busy():
            return
        with self._lock:
            rest, self._buffer = self._buffer, ""
        self._log([rest])

    def isatty(self) -> bool:
        """Not a terminal."""
        return False


def redirect_missing_streams(log_available: bool = True) -> None:
    """Under pythonw, sys.stdout and sys.stderr are None: send what is printed to the log instead.

    Without a log (no folder could be written) they go to os.devnull. Errors of logging itself
    are not reported (logging.raiseExceptions off): there is no console to show them on.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    logging.raiseExceptions = False
    if sys.stdout is None:
        sys.stdout = (_LogStream(logging.getLogger("newmoney.stdout"), logging.INFO) if log_available
                      else open(os.devnull, "w", encoding="utf-8"))
    if sys.stderr is None:
        sys.stderr = (_LogStream(logging.getLogger("newmoney.stderr"), logging.ERROR) if log_available
                      else open(os.devnull, "w", encoding="utf-8"))


def show_error(message: str) -> None:
    """Log message and show it, translated, in a Windows message box (blocks until the user closes it)."""
    message = tr(message)
    logger.error("Message shown to the user: %s", message)
    try:
        ctypes.windll.user32.MessageBoxW(None, message, "NovaCompte", MB_ICONERROR | MB_TOPMOST)
    except (AttributeError, OSError):
        logger.exception("The message box could not be shown")


def _with_log(message: str) -> str:
    """Translate message and fill its {log} field with the log file (or a generic name when there is none)."""
    return tr(message).format(log=_log_file or LOG_FILE_NAME)


# --- Server ------------------------------------------------------------------------------------


class ServerThread:
    """The uvicorn server of this process, on a thread of its own (signals stay with the main thread)."""

    def __init__(self, port: int, app: str = APP) -> None:
        """Prepare the server on 127.0.0.1:port; nothing listens before start."""
        import uvicorn

        self.port = port
        self.server = uvicorn.Server(
            uvicorn.Config(
                app,
                host=HOST,
                port=port,
                log_config=None,  # uvicorn logs through the root logger, to newmoney.log
                access_log=False,
                ws="none",  # no route uses WebSockets (the guard only refuses them)
                timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
            )
        )
        self._thread = threading.Thread(target=self.server.run, name="uvicorn", daemon=True)

    def start(self) -> None:
        """Start serving on the server thread."""
        self._thread.start()

    def is_alive(self) -> bool:
        """Tell whether the server thread still runs."""
        return self._thread.is_alive()

    def wait_ready(self, timeout: float, clock: Callable[[], float] = time.monotonic,
                   sleep: Callable[[float], None] = time.sleep) -> bool:
        """Wait until /health answers like NovaCompte on the port; False on timeout or when the server ended."""
        deadline = clock() + timeout
        while clock() < deadline:
            if not self.is_alive():
                return False
            if self.server.started and instance.find_running([self.port]) == self.port:
                return True
            sleep(POLL_SECONDS)
        return False

    def stop(self) -> bool:
        """Ask uvicorn to exit (it lets the requests in progress end first) and wait for its thread.

        Returns False when the thread still runs after the wait (a request that never ends).
        """
        self.server.should_exit = True
        self._thread.join(timeout=GRACEFUL_SHUTDOWN_SECONDS + SERVER_JOIN_MARGIN_SECONDS)
        if self._thread.is_alive():
            logger.error("The server did not stop in time")
            return False
        return True


def start_server(port: int) -> ServerThread:
    """Start the NovaCompte server on 127.0.0.1:port; return it (see ServerThread.wait_ready)."""
    server = ServerThread(port)
    server.start()
    return server


# --- Steps of the launch -----------------------------------------------------------------------


def app_url(port: int) -> str:
    """The address of the application on port."""
    return f"http://{HOST}:{port}/"


SPLASH_PATH = Path(__file__).resolve().parent / "assets" / "splash.html"
"""Waiting page shown in the window while the server starts (see show_splash)."""


def splash_url(port: int) -> str:
    """Address of the waiting page for the server on port (a file: address with ?port= and &lang=)."""
    return f"{SPLASH_PATH.as_uri()}?port={port}&lang={language()}"


def show_splash(port: int) -> bool:
    """Open the app window right away on the waiting page; True when it was opened.

    A cold start takes about ten seconds (Windows reads and scans the embedded Python), during
    which nothing would show. The page polls the server and goes to the application by itself
    once it answers, so the same window serves from the first second to the password screen.
    Never raises: without the page or the window, the launcher opens the window once ready as before.
    """
    if not SPLASH_PATH.is_file():
        logger.warning("The waiting page %s is missing", SPLASH_PATH)
        return False
    try:
        edge.open_app_window(splash_url(port))
    except Exception:
        logger.exception("The waiting page could not be opened")
        return False
    return True


def acquire_instance(wait: float, clock: Callable[[], float] = time.monotonic,
                     sleep: Callable[[float], None] = time.sleep) -> bool:
    """Take the single-instance mutex, retrying for wait seconds; True once this process holds it."""
    deadline = clock() + wait
    while True:
        if instance.acquire(instance.MUTEX_NAME):
            return True
        if clock() >= deadline:
            return False
        sleep(POLL_SECONDS)


def wait_for_running(timeout: float, clock: Callable[[], float] = time.monotonic,
                     sleep: Callable[[float], None] = time.sleep) -> int | None:
    """Look for the running NovaCompte server for up to timeout seconds (it may still be starting); its port or None."""
    deadline = clock() + timeout
    while True:
        port = instance.find_running()
        if port is not None:
            return port
        if clock() >= deadline:
            return None
        sleep(0.5)


def choose_port(preferred: int | None, wait: float, clock: Callable[[], float] = time.monotonic,
                sleep: Callable[[float], None] = time.sleep) -> int:
    """Return preferred once it can be bound (retrying for wait seconds), else the first free port.

    Raises OSError when no port of 8000 to 8010 is free.
    """
    if preferred is not None:
        deadline = clock() + wait
        while True:
            try:
                return instance.free_port([preferred])
            except OSError:
                if clock() >= deadline:
                    break
                sleep(POLL_SECONDS)
        logger.warning("Port %s is still busy: NovaCompte takes another one", preferred)
    return instance.free_port()


def page_open() -> bool:
    """Tell whether a NovaCompte page is open on this server (it sent a heartbeat)."""
    from backend import app_lifecycle

    return app_lifecycle.has_open_page()


def close_prompt_due() -> bool:
    """Tell, once, that the last NovaCompte window closed and the user must be asked whether to quit."""
    from backend import app_lifecycle

    return app_lifecycle.take_close_prompt()


def enable_close_prompt() -> None:
    """Ask the user instead of stopping when the last window closes (see backend.app_lifecycle)."""
    from backend import app_lifecycle

    app_lifecycle.enable_close_prompt()


def _question_box(message: str) -> int:
    """Show message with Oui, Non and Annuler on top of the other windows; return the button (0 on failure)."""
    try:
        return ctypes.windll.user32.MessageBoxW(
            None, message, "NovaCompte", MB_YESNOCANCEL | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND
        )
    except (AttributeError, OSError):
        logger.exception("The close question could not be shown")
        return 0


def ask_on_close(url: str, ask: Callable[[str], int] = _question_box) -> None:
    """Ask whether to quit now that the last window is closed, and act on the answer.

    Oui quits; Non keeps NovaCompte running in the background (its icon reopens the window);
    Annuler, or the cross of the box, opens the window again. When the box cannot be shown,
    NovaCompte quits, as it did before the question existed.
    """
    from backend import app_lifecycle

    answer = ask(tr(CLOSE_QUESTION))
    if answer == IDYES or answer == 0:
        logger.info("Last window closed: the user quits NovaCompte")
        app_lifecycle.close_prompt_answered(keep_running=False)
        runtime.request_stop()
    elif answer == IDNO:
        logger.info("Last window closed: NovaCompte keeps running in the background")
        app_lifecycle.close_prompt_answered(keep_running=True)
    else:
        logger.info("Last window closed: the user opens it again")
        app_lifecycle.close_prompt_answered(keep_running=True)
        edge.open_app_window(url)


def _ask_on_close_in_background(url: str) -> None:
    """Run ask_on_close on a thread of its own: the loop keeps serving stop and restart requests meanwhile."""
    threading.Thread(target=ask_on_close, args=(url,), name="close-prompt", daemon=True).start()


def lock_app() -> None:
    """Lock NovaCompte in this process: the database engine is closed, the key and every session forgotten."""
    from backend.security.state import security_state

    security_state.lock()


def wait_for_request(server, window_after: float | None = None, open_window: Callable[[], None] | None = None,
                     poll: float | None = None, clock: Callable[[], float] = time.monotonic,
                     sleep: Callable[[float], None] = time.sleep,
                     on_window_closed: Callable[[], None] | None = None) -> str:
    """Block until a restart or a stop is requested, or the server ends by itself; return RESTART or STOP.

    With window_after (after a restart), open_window is called once window_after seconds have
    passed without any page coming back (see page_open); requests are served during that wait.
    on_window_closed is called each time the last window has just closed (see close_prompt_due).
    """
    deadline = None if window_after is None else clock() + window_after
    while True:
        if runtime.restart_requested():
            return RESTART
        if runtime.stop_requested():
            return STOP
        if not server.is_alive():
            logger.error("The server ended by itself")
            return STOP
        if on_window_closed is not None and close_prompt_due():
            on_window_closed()
        if deadline is not None:
            if page_open():
                logger.info("A page came back after the restart: no new window")
                deadline = None
            elif clock() >= deadline:
                logger.info("No page came back after the restart: opening a window")
                deadline = None
                if open_window is not None:
                    open_window()
        sleep(POLL_SECONDS if poll is None else poll)


def relaunch(port: int) -> None:
    """Start a new launcher process that takes over on port (raises OSError when it cannot start)."""
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--restarted", "--port", str(port)],
        cwd=ROOT,
        close_fds=True,
    )


def _show_tray(url: str):
    """Show the notification area icon; None when it cannot be shown (NovaCompte still stops with its window).

    The icon modules (pystray, Pillow) are imported here: a broken one only costs the icon. The tooltip
    names the open account folder; any error reading it gives the tooltip without a name.
    """
    try:
        from launcher import tray

        folder_name = None
        try:
            from backend import app_settings

            folder = app_settings.current_folder()
            folder_name = folder.name if folder else None
        except Exception:
            logger.exception("The open folder's name could not be read for the icon's tooltip")
        return tray.run(
            url,
            on_open=lambda: edge.open_app_window(url),
            on_lock=lock_app,
            on_quit=runtime.request_stop,
            folder_name=folder_name,
        )
    except Exception:
        logger.exception("The notification area icon could not be shown")
        return None


def run(args: argparse.Namespace) -> int:
    """Launch NovaCompte (see the module docstring); return the process exit code."""
    if not acquire_instance(MUTEX_WAIT_SECONDS if args.restarted else 0.0):
        port = wait_for_running(RUNNING_WAIT_SECONDS)
        if port is None:
            show_error(ALREADY_STARTING_MESSAGE)
            return 1
        logger.info("NovaCompte already runs on port %s: opening a window on it", port)
        edge.open_app_window(app_url(port))
        return 0
    try:
        port = choose_port(args.port, PORT_WAIT_SECONDS if args.port else 0.0)
    except OSError:
        logger.exception("No free port")
        show_error(NO_PORT_MESSAGE)
        return 1
    server = start_server(port)
    # After a restart the page that asked for it is still open and reconnects: no waiting page.
    splash_shown = False if args.restarted else show_splash(port)
    if not server.wait_ready(STARTUP_TIMEOUT_SECONDS):
        server.stop()
        show_error(_with_log(STARTUP_FAILED_MESSAGE))
        return 1
    url = app_url(port)
    logger.info("NovaCompte listens on %s", url)
    icon = _show_tray(url)
    on_closed = None
    if icon is not None:
        enable_close_prompt()
        on_closed = lambda: _ask_on_close_in_background(url)  # noqa: E731
    stopped = False
    try:
        if args.restarted and port == args.port:
            outcome = wait_for_request(server, RECONNECT_SECONDS, lambda: edge.open_app_window(url),
                                       on_window_closed=on_closed)
        else:
            if not splash_shown:
                edge.open_app_window(url)
            outcome = wait_for_request(server, on_window_closed=on_closed)
        logger.info("NovaCompte stops (%s)", outcome)
    finally:
        stopped = server.stop()
        lock_app()
        if icon is not None:
            icon.stop()
    if not stopped:
        # A request still runs: the process ends, but never frees the mutex for a new server meanwhile.
        logger.error("The server is still busy: NovaCompte ends without %s", "restarting" if outcome == RESTART else "waiting more")
        if outcome == RESTART:
            show_error(_with_log(RESTART_FAILED_MESSAGE))
        return 1
    if outcome == RESTART:
        instance.release(instance.MUTEX_NAME)
        try:
            relaunch(port)
        except OSError:
            logger.exception("The new launcher process could not start")
            show_error(_with_log(RESTART_FAILED_MESSAGE))
            return 1
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line: --restarted and --port are only given by a launcher that restarts."""
    parser = argparse.ArgumentParser(description="Lance NovaCompte.")
    parser.add_argument("--restarted", action="store_true", help="relance après un changement de dossier")
    parser.add_argument("--port", type=int, default=None, help="port à reprendre après une relance")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point: launcher mode, log, then run; any unexpected error is logged and shown."""
    args = parse_args(argv)
    os.environ[runtime.LAUNCHER_ENV] = "1"
    handler = setup_logging()
    redirect_missing_streams(log_available=handler is not None)
    logger.info("NovaCompte launcher starts (process %s%s)", os.getpid(), ", after a restart" if args.restarted else "")
    try:
        return run(args)
    except ImportError:
        logger.exception("A module of NovaCompte cannot be imported")
        show_error(INCOMPLETE_INSTALL_MESSAGE)
        return 1
    except Exception:
        logger.exception("The launcher failed")
        show_error(_with_log(STARTUP_FAILED_MESSAGE))
        return 1


if __name__ == "__main__":
    sys.exit(main())
