"""Native folder dialog, opened by the server for the page.

A web page never learns the full path of a folder the user picks (the browser hides it), and
the data folder setting needs that full path. NovaCompte's server runs on the user's own
computer, so it opens the dialog itself and hands the chosen path back to the page.

On a Mac the dialog belongs to the window of NovaCompte: the launcher hands it over with
set_native_picker. On Windows SHBrowseForFolderW (shell32) is called through ctypes: the embeddable Python of the
installation has no tkinter, and this dialog needs nothing beyond the standard library.
BIF_NEWDIALOGSTYLE gives the resizable dialog with a "Nouveau dossier" button and needs OLE
initialised in single-threaded mode, hence a thread of its own for every dialog. The dialog
is put on top of the other windows once shown: it belongs to the server process, not to the
Edge window the user is looking at, and would otherwise open behind it.

One dialog at a time: a second request while one is open raises PickerBusyError.
"""

import ctypes
import logging
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

DIALOG_TITLE = "Choisissez le dossier où NovaCompte range vos données"
MAX_PATH = 260

BIF_RETURNONLYFSDIRS = 0x0001
BIF_EDITBOX = 0x0010
BIF_NEWDIALOGSTYLE = 0x0040
BFFM_INITIALIZED = 1
BFFM_SETSELECTIONW = 0x0400 + 103  # WM_USER + 103
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
HWND_TOPMOST = -1

_busy = threading.Lock()


class PickerBusyError(RuntimeError):
    """A folder dialog is already open."""


class PickerUnavailableError(RuntimeError):
    """The dialog cannot be shown on this system (neither Windows nor the Mac application)."""


_native_picker: Callable[[str | None], str | None] | None = None


def set_native_picker(pick: Callable[[str | None], str | None] | None) -> None:
    """Give the function that shows the dialog of the Mac application (None: no more dialog).

    It takes the starting folder, or None, and blocks until the user answers; it returns the full
    path, or None when cancelled. It is called on a thread of its own, never on the main one.
    """
    global _native_picker
    _native_picker = pick


def _browse(initial: str | None) -> str | None:
    """Show the dialog on the calling thread (OLE is initialised here); return the folder or None when cancelled."""
    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32
    user32 = ctypes.windll.user32

    callback_type = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HWND, wintypes.UINT, wintypes.LPARAM, wintypes.LPARAM)

    class BROWSEINFOW(ctypes.Structure):
        _fields_ = [
            ("hwndOwner", wintypes.HWND),
            ("pidlRoot", ctypes.c_void_p),
            ("pszDisplayName", wintypes.LPWSTR),
            ("lpszTitle", wintypes.LPCWSTR),
            ("ulFlags", wintypes.UINT),
            ("lpfn", callback_type),
            ("lParam", wintypes.LPARAM),
            ("iImage", ctypes.c_int),
        ]

    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = wintypes.LPARAM
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wintypes.UINT]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BROWSEINFOW)]
    shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
    shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
    shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]

    start = ctypes.create_unicode_buffer(initial) if initial else None

    def on_event(hwnd, message, _lparam, data):
        """On BFFM_INITIALIZED: bring the dialog to the front and select the starting folder."""
        if message == BFFM_INITIALIZED:
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
            user32.SetForegroundWindow(hwnd)
            if data:
                user32.SendMessageW(hwnd, BFFM_SETSELECTIONW, 1, data)
        return 0

    callback = callback_type(on_event)  # kept referenced until the dialog returns
    display_name = ctypes.create_unicode_buffer(MAX_PATH)
    info = BROWSEINFOW(
        hwndOwner=None,
        pidlRoot=None,
        pszDisplayName=ctypes.cast(display_name, wintypes.LPWSTR),
        lpszTitle=DIALOG_TITLE,
        ulFlags=BIF_RETURNONLYFSDIRS | BIF_EDITBOX | BIF_NEWDIALOGSTYLE,
        lpfn=callback,
        lParam=ctypes.addressof(start) if start is not None else 0,
        iImage=0,
    )
    ole32.OleInitialize(None)
    try:
        pidl = shell32.SHBrowseForFolderW(ctypes.byref(info))
        if not pidl:
            return None
        try:
            path = ctypes.create_unicode_buffer(MAX_PATH)
            if not shell32.SHGetPathFromIDListW(pidl, path):
                return None  # a virtual folder (Ce PC, Réseau): not a folder of the disk
            return path.value or None
        finally:
            ole32.CoTaskMemFree(pidl)
    finally:
        ole32.OleUninitialize()


def _starting_folder(initial: str | None) -> str | None:
    """Return the deepest existing folder of initial (the dialog can only select one that exists), or None."""
    if not initial or not initial.strip():
        return None
    candidate = Path(initial.strip().strip('"'))
    if not candidate.is_absolute():
        return None
    for folder in (candidate, *candidate.parents):
        try:
            if folder.is_dir():
                return str(folder)
        except OSError:
            continue
    return None


def pick_folder(initial: str | None = None) -> str | None:
    """Show the dialog, starting at initial (or its closest existing parent); return the full path or None.

    Blocks until the user closes the dialog. Raises PickerBusyError when a dialog is already
    open and PickerUnavailableError outside Windows and the Mac application.
    """
    show = _native_picker
    if show is None:
        if sys.platform != "win32":
            raise PickerUnavailableError("folder dialog only on Windows and in the Mac application")
        show = _browse
    if not _busy.acquire(blocking=False):
        raise PickerBusyError("a folder dialog is already open")
    try:
        outcome: dict[str, object] = {}

        def run() -> None:
            try:
                outcome["path"] = show(_starting_folder(initial))
            except Exception as exc:  # reported on the caller's thread
                outcome["error"] = exc

        thread = threading.Thread(target=run, name="folder-picker", daemon=True)
        thread.start()
        thread.join()
        if "error" in outcome:
            raise outcome["error"]  # type: ignore[misc]
        return outcome.get("path")  # type: ignore[return-value]
    finally:
        _busy.release()
