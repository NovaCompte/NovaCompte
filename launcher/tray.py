"""Notification area icon of NovaCompte (pystray): open the window, lock, quit.

Its presence tells the user NovaCompte runs; it goes away when the launcher stops. pystray's
Windows backend runs its message loop on the thread that calls Icon.run, so the icon gets a
thread of its own and the launcher keeps its main thread for the server loop.
"""

import logging
import threading
from pathlib import Path
from typing import Callable

import pystray
from PIL import Image

from launcher.texts import tr

logger = logging.getLogger(__name__)

ICON_PATH = Path(__file__).resolve().parent / "assets" / "newmoney.ico"
OPEN_LABEL = "Ouvrir NovaCompte"
LOCK_LABEL = "Verrouiller"
QUIT_LABEL = "Quitter"
READY_TIMEOUT_SECONDS = 5.0
"""How long run waits for the icon to be shown (stop is a no-op on an icon not shown yet)."""
STOP_TIMEOUT_SECONDS = 5.0
TOOLTIP_MAX = 127
"""Longest tooltip text of a notification area icon on Windows (128 characters with the final null)."""


def tooltip(url: str, folder_name: str | None) -> str:
    """Return the icon's tooltip: "NovaCompte (url)", or "NovaCompte - name (url)" with a folder name.

    Windows cuts a notification area tooltip at TOOLTIP_MAX characters; when the text would be
    longer, the name is shortened and ends with "..." so that the address, the useful part, stays whole.
    """
    if not folder_name:
        return f"NovaCompte ({url})"
    prefix, suffix = "NovaCompte - ", f" ({url})"
    text = f"{prefix}{folder_name}{suffix}"
    if len(text) <= TOOLTIP_MAX:
        return text
    room = max(TOOLTIP_MAX - len(prefix) - len(suffix) - 3, 0)
    return f"{prefix}{folder_name[:room].rstrip()}...{suffix}"


def _logged(action: Callable[[], None], label: str) -> Callable[[], None]:
    """Wrap a menu action so that an error is logged instead of ending the icon's thread."""

    def run_action() -> None:
        try:
            action()
        except Exception:
            logger.exception("Menu action %r failed", label)

    return run_action


def build_menu(on_open: Callable[[], None], on_lock: Callable[[], None], on_quit: Callable[[], None]) -> pystray.Menu:
    """Return the menu, translated: "Ouvrir NovaCompte" (also a click on the icon), "Verrouiller", "Quitter"."""
    return pystray.Menu(
        pystray.MenuItem(tr(OPEN_LABEL), _logged(on_open, OPEN_LABEL), default=True),
        pystray.MenuItem(tr(LOCK_LABEL), _logged(on_lock, LOCK_LABEL)),
        pystray.MenuItem(tr(QUIT_LABEL), _logged(on_quit, QUIT_LABEL)),
    )


class Tray:
    """A shown icon and the thread of its message loop."""

    def __init__(self, icon: pystray.Icon, thread: threading.Thread) -> None:
        """Keep the icon and its thread."""
        self._icon = icon
        self._thread = thread

    def stop(self) -> None:
        """Remove the icon and end its thread (waits up to STOP_TIMEOUT_SECONDS)."""
        self._icon.stop()
        self._thread.join(timeout=STOP_TIMEOUT_SECONDS)
        if self._thread.is_alive():
            logger.warning("The notification area icon did not stop within %s s", STOP_TIMEOUT_SECONDS)


def run(
    url: str,
    on_open: Callable[[], None],
    on_lock: Callable[[], None],
    on_quit: Callable[[], None],
    folder_name: str | None = None,
) -> Tray:
    """Show the icon (tooltip: NovaCompte, the open folder's name if any, and url) on its own thread; return once shown.

    The thread is a daemon: a stuck icon never keeps the process alive, and Tray.stop removes
    the icon properly before the launcher ends.
    """
    shown = threading.Event()

    def show(icon: pystray.Icon) -> None:
        icon.visible = True
        shown.set()

    icon = pystray.Icon("new-money", Image.open(ICON_PATH), tooltip(url, folder_name), build_menu(on_open, on_lock, on_quit))
    thread = threading.Thread(target=icon.run, kwargs={"setup": show}, name="tray", daemon=True)
    thread.start()
    if not shown.wait(READY_TIMEOUT_SECONDS):
        logger.warning("The notification area icon is not shown after %s s", READY_TIMEOUT_SECONDS)
    return Tray(icon, thread)
