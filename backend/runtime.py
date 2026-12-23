"""Process-level requests to restart or stop the server.

The data folder paths are read once, when backend.database is imported, so choosing or
forgetting the data folder only takes effect in a new process. The routes that change it
call request_restart (under the launcher) or request_stop (under start.bat), after their
answer has been sent.

- Launcher mode (NEWMONEY_LAUNCHER=1): the launcher owns uvicorn. Both requests only raise
  flags, which its loop reads with restart_requested and stop_requested.
- start.bat / start.ps1 run backend.serve, which registers its uvicorn Server here with
  attach_server. request_stop then sets Server.should_exit: uvicorn's main loop notices it
  within 0.1 s, finishes the requests in progress, runs the lifespan shutdown and returns,
  exactly as after a Ctrl+C, without sending any console event to the parent window.
- Server mode (NEWMONEY_MODE=server, Docker): backend.serve registers its Server too, and
  request_restart does what request_stop does: the process exits cleanly and Docker's restart
  policy (unless-stopped) starts it again, which is the restart.
- Started directly with `uvicorn backend.main:app`, no Server is registered: request_stop
  only logs that NovaCompte must be stopped by hand (Ctrl+C).
"""

import logging
import os
import threading
from typing import Protocol

from backend import server_mode

logger = logging.getLogger(__name__)

LAUNCHER_ENV = "NEWMONEY_LAUNCHER"


class StoppableServer(Protocol):
    """What request_stop needs from a uvicorn.Server: the flag its main loop polls."""

    should_exit: bool


class _Requests:
    """The flags raised by request_restart and request_stop, and the registered server."""

    def __init__(self) -> None:
        """Start with no request and no server."""
        self.lock = threading.Lock()
        self.restart = False
        self.stop = False
        self.server: StoppableServer | None = None


_requests = _Requests()


def launcher_mode() -> bool:
    """Tell whether this process runs under the launcher (NEWMONEY_LAUNCHER=1)."""
    return os.environ.get(LAUNCHER_ENV) == "1"


def restarts_by_itself() -> bool:
    """Tell whether NovaCompte comes back by itself after it exits (launcher, or server mode under Docker)."""
    return launcher_mode() or server_mode.enabled()


def attach_server(server: StoppableServer) -> None:
    """Register the uvicorn Server that request_stop asks to exit (outside launcher mode)."""
    with _requests.lock:
        _requests.server = server


def request_restart() -> None:
    """Ask for a new server process (the data folder changed or a database was restored).

    Under the launcher this only raises the flag its loop reads. In server mode the registered
    uvicorn Server is also asked to exit: Docker's restart policy then starts the process again.
    In server mode without a registered Server (started directly with uvicorn, not through
    backend.serve), a WARNING says that NovaCompte must be restarted by hand.
    """
    with _requests.lock:
        _requests.restart = True
        server = _requests.server
    if launcher_mode() or not server_mode.enabled():
        return
    if server is None:
        logger.warning("NovaCompte must be restarted by hand: no server to stop")
        return
    server.should_exit = True


def request_stop() -> None:
    """Ask the server to stop gracefully.

    Under the launcher this only raises the flag the launcher reads. Otherwise the registered
    uvicorn Server is asked to exit; without one, a warning says to stop NovaCompte by hand.
    """
    with _requests.lock:
        _requests.stop = True
        server = _requests.server
    if launcher_mode():
        return
    if server is None:
        logger.warning("NovaCompte must be stopped by hand (Ctrl+C) and started again: no server to stop")
        return
    server.should_exit = True


def restart_requested() -> bool:
    """Tell whether a restart was requested."""
    with _requests.lock:
        return _requests.restart


def stop_requested() -> bool:
    """Tell whether a stop was requested."""
    with _requests.lock:
        return _requests.stop
