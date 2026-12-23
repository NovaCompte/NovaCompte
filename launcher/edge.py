r"""Open NovaCompte in a window of its own: Microsoft Edge in app mode, else the default browser.

`msedge.exe --app=<url>` opens the page without tabs or address bar (a Chromium option, checked
on Edge 157). Edge is found through the App Paths key of the registry (user, then machine), then
in its standard install folders. Without Edge, the default browser opens the page in a tab: the
rest of NovaCompte works the same.
"""

import logging
import os
import subprocess
import webbrowser
from pathlib import Path

try:
    import winreg
except ImportError:  # not Windows: only the default browser
    winreg = None

logger = logging.getLogger(__name__)

APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
EDGE_RELATIVE_PATH = Path("Microsoft") / "Edge" / "Application" / "msedge.exe"
STANDARD_ROOTS = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
"""Environment variables of the folders Edge installs into, in the order they are tried."""


def _registered_edge() -> Path | None:
    """Return msedge.exe as the App Paths key gives it (user entry first), or None."""
    if winreg is None:
        return None
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, APP_PATHS_KEY) as key:
                value, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        if not isinstance(value, str) or not value.strip():
            continue
        path = Path(os.path.expandvars(value.strip().strip('"')))
        if path.is_file():
            return path
    return None


def find_edge() -> Path | None:
    """Return the path of msedge.exe: the registry first, then the standard folders; None without Edge."""
    registered = _registered_edge()
    if registered is not None:
        return registered
    for variable in STANDARD_ROOTS:
        base = os.environ.get(variable)
        if base and (Path(base) / EDGE_RELATIVE_PATH).is_file():
            return Path(base) / EDGE_RELATIVE_PATH
    return None


def open_app_window(url: str) -> None:
    """Open url in an Edge app window, or in the default browser when Edge is missing or fails to start."""
    path = find_edge()
    if path is not None:
        try:
            subprocess.Popen([str(path), f"--app={url}", "--new-window"], close_fds=True)
            return
        except OSError:
            logger.exception("Edge could not be started: opening the default browser instead")
    else:
        logger.info("Edge not found: opening the default browser")
    webbrowser.open(url)
