"""Single instance and port selection for the NovaCompte launcher.

One named mutex (on a Mac, a lock on a file) tells whether another NovaCompte already runs; the first free port among
8000 to 8010 on 127.0.0.1 is chosen for a new server; a /health probe finds a running one.
`python -m launcher.instance` is the check start.bat and start.ps1 run first (see main).
"""

import ctypes
import http.client
import json
import os
import socket
import sys
import urllib.request
from collections.abc import Iterable
from contextlib import closing
from ctypes import wintypes

from backend import platforms

MUTEX_NAME = r"Local\NewMoneySingleInstance"
"""Named mutex shared by every launcher (and start.bat) of the same Windows session."""

APP_ID = "new-money"
"""Value of the "app" field of /health, to tell NovaCompte from another program on a port."""

DEFAULT_PORTS = range(8000, 8011)
HOST = "127.0.0.1"
PROBE_TIMEOUT = 0.5
"""Seconds to wait for /health on one port."""

ERROR_ALREADY_EXISTS = 183

ALREADY_RUNNING_MESSAGE = (
    "NovaCompte tourne déjà : quittez-le (menu de son icône près de l'horloge, ou sa fenêtre de console) "
    "avant d'en lancer un autre."
)
"""Printed by start.bat, start.ps1 and backend.serve when another NovaCompte holds the mutex."""

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if hasattr(ctypes, "WinDLL") else None
if _kernel32 is not None:
    _kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateMutexW.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

_held_handles: dict[str, int] = {}
"""Mutex handles (on a Mac, descriptors of the locked file) kept for the whole process lifetime, by name:
closing one would free the lock."""
LOCK_FILE_NAME = "instance.lock"
"""File locked on a Mac, next to the settings. Never deleted: another NovaCompte could then lock a new file of that name."""

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
"""Opener that ignores the Windows system proxy: the probes only ever target 127.0.0.1."""


def _acquire_on_mac(name: str) -> bool:
    """Lock the file of the settings folder; the system frees it when this process ends, even killed."""
    import fcntl  # POSIX only

    from backend import app_settings  # not needed on Windows, where start.bat runs this module first

    if name in _held_handles:
        return True
    folder = app_settings.settings_path().parent
    platforms.create_folder(folder)
    descriptor = os.open(folder / LOCK_FILE_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return False
    except OSError:
        os.close(descriptor)
        raise
    _held_handles[name] = descriptor
    return True


def acquire(name: str = MUTEX_NAME) -> bool:
    """Take the single-instance mutex; True if this process holds it, False if another process does."""
    if platforms.is_mac():
        return _acquire_on_mac(name)
    if _kernel32 is None:
        raise RuntimeError("NovaCompte launcher: the single-instance mutex needs Windows or a Mac.")
    if name in _held_handles:
        return True
    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return False
    _held_handles[name] = handle
    return True


def release(name: str = MUTEX_NAME) -> None:
    """Free the single-instance mutex held by this process (a launcher about to restart); no-op when not held."""
    handle = _held_handles.pop(name, None)
    if handle is None:
        return
    if platforms.is_mac():
        os.close(handle)
    else:
        _kernel32.CloseHandle(handle)


def _is_new_money(port: int) -> bool:
    """True if http://127.0.0.1:<port>/health answers like NovaCompte."""
    try:
        with _opener.open(f"http://{HOST}:{port}/health", timeout=PROBE_TIMEOUT) as response:
            body = json.load(response)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    return isinstance(body, dict) and body.get("app") == APP_ID


def find_running(ports: Iterable[int] = DEFAULT_PORTS) -> int | None:
    """Return the first port where a NovaCompte server answers /health, or None."""
    for port in ports:
        if _is_new_money(port):
            return port
    return None


def _can_bind(address: str, port: int) -> bool:
    """True if a TCP socket can be bound to address:port right now (bound only, never listening).

    Outside Windows the port of a server that has just stopped stays reserved for some thirty seconds,
    unless the newcomer asks to reuse it, as uvicorn does: without that a restart would change port. On
    Windows the same option would let NovaCompte take the port of a running program.
    """
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
        if os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((address, port))
        except OSError:
            return False
        return True


def _answers(port: int) -> bool:
    """True if a program accepts connections on 127.0.0.1:port, whatever the kind of address it listens on."""
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
        probe.settimeout(PROBE_TIMEOUT)
        return probe.connect_ex((HOST, port)) == 0


def free_port(ports: Iterable[int] = DEFAULT_PORTS) -> int:
    """Return the first port no program uses, on 127.0.0.1 nor on all addresses; raise OSError if none.

    Windows lets 127.0.0.1:<port> be bound while another program listens on 0.0.0.0:<port>, and
    the 127.0.0.1 connections would then reach NovaCompte instead of that program: a port counts
    as free only when both a 127.0.0.1 and a 0.0.0.0 bind succeed. Outside Windows it must also
    answer no connection: a program listening on every IPv6 address may let both binds succeed.
    """
    for port in ports:
        if _can_bind(HOST, port) and _can_bind("0.0.0.0", port) and (os.name == "nt" or not _answers(port)):
            return port
    raise OSError("Aucun port libre trouvé pour NovaCompte.")


def main() -> int:
    """`python -m launcher.instance`, run by start.bat and start.ps1: refuse when NovaCompte already runs.

    Exits 1 with ALREADY_RUNNING_MESSAGE on stderr when another process holds the mutex, else 0
    (the mutex is then freed with this process: backend.serve takes it for the server's lifetime).
    """
    if acquire(MUTEX_NAME):
        return 0
    print(ALREADY_RUNNING_MESSAGE, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
