"""Is the database file open somewhere? Asked before it is replaced or deleted.

Windows refuses by itself to replace or delete a file that is open. macOS does both without a word: a
second program would go on writing to a file that no longer has a name, and its work would be lost. So
on a Mac every operation that replaces or deletes a database calls refuse_if_held first.

On a Mac the question goes to lsof, a tool of macOS that lists the processes holding a file. Opening the
file here to test it would be wrong twice: an idle SQLite connection holds no lock to be seen, and
closing a second handle on the file drops the POSIX locks this very process has on it. This process
counts like any other, as on Windows.
"""

import gc
import logging
import os
import subprocess
import time
from pathlib import Path

from backend import platforms
from backend.services.errors import ConflictError

logger = logging.getLogger(__name__)

ATTEMPTS = 3
ATTEMPT_DELAY_SECONDS = 0.2
LSOF = "/usr/sbin/lsof"
LSOF_TIMEOUT_SECONDS = 5


def held_message(path: Path) -> str:
    """Say in French that path is open elsewhere and that nothing was changed."""
    return (
        f"La base {path} est ouverte par un autre programme : rien n'a été modifié ni supprimé. "
        "Fermez ce programme, puis recommencez."
    )


class DatabaseHeld(ConflictError):
    """Another program holds the database open (HTTP 409); nothing was changed."""

    def __init__(self, path: Path) -> None:
        """Name the database in the message shown to the user."""
        super().__init__(held_message(path), held_message(path))


def _held_on_mac(path: Path) -> bool:
    """Ask lsof whether a process of this user holds path. Any doubt (no lsof, no answer, an error) counts as held.

    -w: without it lsof also warns about disks that have nothing to do with path (a backup disk, a share
    that no longer answers), and every restore would be refused.
    """
    try:
        answer = subprocess.run(
            [LSOF, "-w", "-t", "--", str(path)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=LSOF_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("Could not ask which programs hold %s", path, exc_info=True)
        return True
    if answer.returncode == 1 and not answer.stdout.strip() and not answer.stderr.strip():
        return False
    if not answer.stdout.strip():
        logger.warning("lsof could not answer about %s: %s", path, answer.stderr.strip())
    return True


def _held_on_windows(path: Path) -> bool:
    """Try to open path with no sharing at all; it fails while any other handle on the file is open.

    A CreateFileW call with a share mode of 0 fails with a sharing violation whatever the share mode
    of the other handle. Nothing is renamed or written, so a crash during the check cannot affect the
    file. The handle is closed at once.
    """
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    generic_read, open_existing, file_attribute_normal = 0x80000000, 3, 0x80
    handle = create_file(str(path), generic_read, 0, None, open_existing, file_attribute_normal, None)
    if handle is None or handle == wintypes.HANDLE(-1).value:
        return True
    kernel32.CloseHandle(handle)
    return False


def _held(path: Path) -> bool:
    """One answer of the system about path; on Linux (the Docker server) nothing is asked: a plain open, never held."""
    if platforms.is_mac():
        return _held_on_mac(path)
    if os.name == "nt":
        return _held_on_windows(path)
    with open(path, "rb"):
        return False


def database_held(database_file: Path) -> bool:
    """Tell whether a program holds database_file open; False when the file does not exist.

    A few attempts run, with the garbage collector in between: a database connection handed back
    after its engine was disposed only closes its file once collected.
    """
    if not database_file.is_file():
        return False
    for attempt in range(ATTEMPTS):
        if not _held(database_file):
            return False
        if attempt + 1 < ATTEMPTS:
            gc.collect()
            time.sleep(ATTEMPT_DELAY_SECONDS)
    return True


def refuse_if_held(database_file: Path) -> None:
    """On a Mac, raise DatabaseHeld when a program holds database_file open. Elsewhere do nothing.

    Windows refuses the replacement by itself, and each caller already handles that. The Docker
    server is alone on its files and its image has no lsof: asking there would refuse everything.
    """
    if platforms.is_mac() and database_held(database_file):
        raise DatabaseHeld(database_file)
