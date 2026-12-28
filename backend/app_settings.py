r"""Startup settings kept outside the application folder: where the user's data folders are.

The file lives in %APPDATA%\New Money\settings.json (or wherever NEWMONEY_SETTINGS points)
so that the code folder can be replaced by a reinstall without losing the choice. It holds
no secret (token fingerprints only, never a token). Version 2 format:

    {"version": 2, "data_dir": "<folder in use>",
     "folders": [{"id": "<stable id>", "name": "Comptes perso", "path": "<path>", "last_opened": "2026-12-13T09:12:00",
                  "from_v1": true}],
     "previous_data_dir": "<path>",
     "mcp_tokens": {"claude_desktop": {"hash": "<sha256>", "source": "copied"}}}

"folders" is the named list of account folders of this computer, "data_dir" the one opened at
start (the key database.py and the launcher read), "previous_data_dir" the folder left behind
for a few moments after a move from Options (the one the user may then ask to delete).
"language" ("fr" or "en", absent until one is chosen) is the language of the launcher and of the first
screens (read_language). "mcp_tokens" holds the hashes of the Claude access tokens of this computer, read and written
for backend.security.mcp_token (see there for the rules). Every write here keeps the other keys.
A version 1 file ("recent_data_dirs" list) is migrated at its first read and rewritten; the
entries the migration creates carry "from_v1": true (absent on every other entry), the only
folders whose database may hand its Claude token hashes to the computer (adopt_mcp_tokens). The
marker belongs to the data, not to the path: it follows a move, and is dropped whenever the
entry may come to hold another base (relocation, import, restore).

Every load-modify-save runs under one process-wide lock (_settings_update): an unlock in one
tab and a token creation in another would otherwise both load the file, and the later save
would put back the stale copy, losing the other change (a replaced token surviving, say).
"""

import json
import logging
import os
import re
import subprocess
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from backend import platforms, server_mode
from backend.app_name import APP_NAME, FORMER_NAME
from backend.services import data_folder

logger = logging.getLogger(__name__)

SETTINGS_ENV = "NEWMONEY_SETTINGS"
SETTINGS_VERSION = 2
SETTINGS_FOLDER_NAME = "New Money"
"""Name of the settings folder in %APPDATA%: never renamed, an installed application must find its settings."""
FOLDER_NAME_MAX = 60

_FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"
_DRIVE_REMOTE = 4
_MAC_NETWORK_VOLUMES = {"smbfs", "nfs", "afpfs", "webdav", "ftp"}
_MAC_MOUNT = re.compile(r"^.*? on (?P<point>/.*) \((?P<type>\w+)[^()]*\)$", re.MULTILINE)
"""One line of /sbin/mount: "<source> on <mount point> (<type>, <options>)"."""
_MAC_SYNCED_PLACES = ("Library/Mobile Documents", "Library/CloudStorage", "Desktop", "Documents", "Dropbox")
SYNCED_MESSAGE = (
    "Ce dossier peut être envoyé dans un service en ligne (iCloud, OneDrive, Dropbox...), qui peut abîmer la base "
    "ou la retirer du disque. Préférez un dossier de ce Mac, par exemple NovaCompte dans votre dossier personnel."
)
FROM_V1 = "from_v1"
"""Key of a folder entry created by the version 1 migration (see the module docstring)."""

_settings_lock = threading.RLock()
"""Serialises the load-modify-save sequences of this process. Re-entrant: a writer calls readers (clean_folder_name)."""


@contextmanager
def _settings_update():
    """Hold the settings lock for one load-modify-save sequence (or a load that may rewrite a version 1 file)."""
    with _settings_lock:
        yield


class FolderNameError(ValueError):
    """A folder name is empty, too long or already used; the message is French and meant for the user."""


@dataclass(frozen=True)
class Folder:
    """One entry of the list of account folders: stable id, display name, path, last opening (local ISO time)."""

    id: str
    name: str
    path: Path
    last_opened: str | None = None


def settings_path() -> Path:
    """Return the settings file: NEWMONEY_SETTINGS when set, else %APPDATA%\\New Money\\settings.json.

    On a Mac, where no version ever used the former name: ~/Library/Application Support/NovaCompte.
    """
    override = os.environ.get(SETTINGS_ENV)
    if override:
        return Path(override)
    if platforms.is_mac():
        return Path.home() / "Library" / "Application Support" / APP_NAME / "settings.json"
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / SETTINGS_FOLDER_NAME / "settings.json"


def _write_settings(content: dict) -> None:
    """Write content as the settings file, atomically (temporary file in the same folder, then replace).

    The temporary file is flushed and synced to the disk before the replace, so a power cut
    right after it never leaves an empty or partial settings file. Creates the folder that
    holds the settings file when needed.
    """
    target = settings_path()
    platforms.create_folder(target.parent)
    payload = json.dumps(content, ensure_ascii=False, indent=2)
    temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _read_raw(strict: bool = False) -> dict | None:
    """Return the settings file as a dict, or None when it is absent, not JSON or not an object.

    A read error other than "no such file" (a file locked by another program) gives None, or is
    raised when strict: a writer must not rebuild the file from nothing and lose the folders list.
    """
    try:
        content = json.loads(settings_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError:
        if strict:
            raise
        return None
    except ValueError:
        return None
    return content if isinstance(content, dict) else None


def _text(value) -> str | None:
    """Return value when it is a non-blank string, else None."""
    return value if isinstance(value, str) and value.strip() else None


def _unique_name(base: str, taken: list[str]) -> str:
    """Return base, or "base (2)", "base (3)"... the first one not in taken (case ignored), within the length limit."""
    used = {name.casefold() for name in taken}
    base = base.strip()[:FOLDER_NAME_MAX] or APP_NAME
    candidate, number = base, 1
    while candidate.casefold() in used:
        number += 1
        suffix = f" ({number})"
        candidate = base[: FOLDER_NAME_MAX - len(suffix)] + suffix
    return candidate


def _base_name(path: Path) -> str:
    """Name a folder after the last element of its path (the drive for a drive root)."""
    return path.name or path.drive or str(path)


def _clean_entries(raw) -> list[dict]:
    """Keep the usable entries of a "folders" value: id, name and path non-blank strings; first of two duplicates wins.

    Two entries are duplicates when they have the same id or name the same folder on disk
    (data_folder.same_folder: no case, no disk access). The migration marker FROM_V1 is kept
    when it is exactly true. Anything else in the value is dropped.
    """
    if not isinstance(raw, list):
        return []
    entries: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        folder_id, name, path = _text(item.get("id")), _text(item.get("name")), _text(item.get("path"))
        if not (folder_id and name and path):
            continue
        if any(e["id"] == folder_id or data_folder.same_folder(Path(e["path"]), Path(path)) for e in entries):
            continue
        last_opened = item.get("last_opened")
        entry = {"id": folder_id, "name": name, "path": path,
                 "last_opened": last_opened if isinstance(last_opened, str) else None}
        if item.get(FROM_V1) is True:
            entry[FROM_V1] = True
        entries.append(entry)
    return entries


def _migrate_v1(content: dict) -> dict:
    """Return content in version 2: data_dir then recent_data_dirs become named entries of "folders".

    Usable entries already in "folders" are kept first, with their ids, names, dates and
    markers: the released version 3.0.0 keeps unknown keys but stamps version 1 when it clears
    a setting, so going back to it once must not lose the list. The paths of data_dir and
    recent_data_dirs not listed yet are appended, named after the last element of each path
    ("(2)" suffix on a name already used) and marked FROM_V1: they were known before this
    version. "recent_data_dirs" disappears; "previous_data_dir" and any other key are kept.
    """
    paths = [content.get("data_dir")]
    recent = content.get("recent_data_dirs")
    if isinstance(recent, list):
        paths.extend(recent)
    entries = _clean_entries(content.get("folders"))
    for value in paths:
        text = _text(value)
        if not text or any(data_folder.same_folder(Path(e["path"]), Path(text)) for e in entries):
            continue
        entries.append({"id": uuid.uuid4().hex, "path": text, "last_opened": None,
                        "name": _unique_name(_base_name(Path(text)), [e["name"] for e in entries]),
                        FROM_V1: True})
    migrated = {key: value for key, value in content.items() if key != "recent_data_dirs"}
    migrated["version"] = SETTINGS_VERSION
    migrated["folders"] = entries
    return migrated


def _load(strict: bool = False) -> dict:
    """Return the settings as a version 2 dict ({"folders": []} when the file is absent or unusable).

    A version 1 file is migrated in memory and rewritten once (an OSError at that rewrite is
    logged and ignored: the read still succeeds, and the migration is simply redone next time).
    "folders" is always a list of clean entries (dicts), whatever the file held. strict is
    for the callers that go on to write: see _read_raw. The settings lock is held, as the
    migration rewrite is a load-modify-save of its own.
    """
    with _settings_update():
        content = _read_raw(strict)
        if content is None:
            return {"folders": []}
        version = content.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < SETTINGS_VERSION:
            content = _migrate_v1(content)
            try:
                _write_settings(content)
            except OSError:
                logger.exception("Rewriting the settings file in version %s failed", SETTINGS_VERSION)
        content["folders"] = _clean_entries(content.get("folders"))
        return content


def _save(content: dict) -> None:
    """Write content (as returned by _load, possibly modified) stamped with the current version."""
    content["version"] = SETTINGS_VERSION
    _write_settings(content)


def _folder(entry: dict) -> Folder:
    """Build the Folder of a clean entry."""
    return Folder(entry["id"], entry["name"], Path(entry["path"]), entry["last_opened"])


def _entry_for_path(content: dict, path: Path) -> dict | None:
    """Return the entry of content["folders"] that names the same folder as path, or None."""
    return next((e for e in content["folders"] if data_folder.same_folder(Path(e["path"]), path)), None)


def _entry_for_id(content: dict, folder_id: str) -> dict:
    """Return the entry with this id; KeyError when there is none."""
    for entry in content["folders"]:
        if entry["id"] == folder_id:
            return entry
    raise KeyError(folder_id)


def _ensure_entry(content: dict, path: Path) -> dict:
    """Return the entry of path in content["folders"], appending a new named one when it is not listed yet."""
    entry = _entry_for_path(content, path)
    if entry is None:
        entry = {"id": uuid.uuid4().hex, "path": str(path), "last_opened": None,
                 "name": _unique_name(_base_name(path), [e["name"] for e in content["folders"]])}
        content["folders"].append(entry)
    return entry


def _read_path(key: str) -> Path | None:
    """Return the path stored under key, or None when the file is absent, unreadable or has no usable path."""
    value = _text(_load().get(key))
    return Path(value) if value else None


def read_data_dir() -> Path | None:
    """Return the chosen data folder, or None when the file is absent, unreadable or has no usable path.

    In server mode the folder is fixed by NEWMONEY_DATA_DIR and settings.json is not read.
    """
    if server_mode.enabled():
        return server_mode.data_dir()
    return _read_path("data_dir")


def read_previous_data_dir() -> Path | None:
    """Return the data folder left behind by the last move from Options, or None when there is none."""
    return _read_path("previous_data_dir")


def read_folders() -> list[Folder]:
    """Return the list of account folders in file order; always [] in server mode (the folder is fixed there)."""
    if server_mode.enabled():
        return []
    return [_folder(entry) for entry in _load().get("folders", [])]


def find_folder(folder_id: str) -> Folder | None:
    """Return the folder with this id, or None."""
    return next((f for f in read_folders() if f.id == folder_id), None)


def folder_for_path(path: Path) -> Folder | None:
    """Return the listed folder that names the same folder as path (data_folder.same_folder), or None."""
    return next((f for f in read_folders() if data_folder.same_folder(f.path, path)), None)


def current_folder() -> Folder | None:
    """Return the entry of the folder in use (data_dir), or None in server mode, without data_dir or when unlisted."""
    if server_mode.enabled():
        return None
    path = read_data_dir()
    return folder_for_path(path) if path else None


def suggest_folder_name(path: Path) -> str:
    """Suggest a name for a new folder: the last element of its path, with " (2)"... when already used."""
    return _unique_name(_base_name(path), [f.name for f in read_folders()])


def clean_folder_name(name: str, exclude_id: str | None = None) -> str:
    """Return name trimmed, or raise FolderNameError (French message) when it is empty, over 60 characters or used.

    Uniqueness ignores the case; exclude_id is the folder being renamed, which may keep its own name.
    """
    cleaned = name.strip() if isinstance(name, str) else ""
    if not cleaned:
        raise FolderNameError("Le nom du dossier ne peut pas être vide.")
    if len(cleaned) > FOLDER_NAME_MAX:
        raise FolderNameError(f"Le nom du dossier ne peut pas dépasser {FOLDER_NAME_MAX} caractères.")
    if any(f.name.casefold() == cleaned.casefold() for f in read_folders() if f.id != exclude_id):
        raise FolderNameError("Un autre dossier porte déjà ce nom.")
    return cleaned


def add_folder(path: Path, name: str | None = None) -> Folder:
    """List path under name (suggested from the path when None) and return the entry.

    When the path is already listed, whatever its case, the existing entry is returned unchanged.
    Raises FolderNameError for an unusable name. data_dir is not touched.
    """
    with _settings_update():
        content = _load(strict=True)
        existing = _entry_for_path(content, path)
        if existing is not None:
            return _folder(existing)
        if name is not None:
            name = clean_folder_name(name)
        entry = _ensure_entry(content, path)
        if name is not None:
            entry["name"] = name
        _save(content)
        return _folder(entry)


def rename_folder(folder_id: str, name: str) -> Folder:
    """Give the folder a new name (FolderNameError when unusable, KeyError for an unknown id); the disk is untouched."""
    with _settings_update():
        content = _load(strict=True)
        entry = _entry_for_id(content, folder_id)
        entry["name"] = clean_folder_name(name, exclude_id=folder_id)
        _save(content)
        return _folder(entry)


def relocate_folder(folder_id: str, path: Path) -> Folder:
    """Point the folder at a new path, keeping its id and name (KeyError for an unknown id).

    ValueError when another entry already names that folder: two entries never share a folder.
    """
    with _settings_update():
        content = _load(strict=True)
        entry = _entry_for_id(content, folder_id)
        other = _entry_for_path(content, path)
        if other is not None and other is not entry:
            raise ValueError("Ce dossier figure déjà dans la liste.")
        entry["path"] = str(path)
        entry.pop(FROM_V1, None)  # nothing proves the folder found again holds the same base
        _save(content)
        return _folder(entry)


def forget_migration_marker(path: Path) -> None:
    """Drop the FROM_V1 marker of the folder at path, before a base from elsewhere is installed in it.

    Nothing is written when the folder is not listed or not marked. OSError when the settings
    file cannot be read or written: the caller then installs nothing.
    """
    with _settings_update():
        if not settings_path().exists() or _read_raw(strict=True) is None:
            return
        content = _load(strict=True)
        entry = _entry_for_path(content, path)
        if entry is None or entry.pop(FROM_V1, None) is None:
            return
        _save(content)


def remove_folder(folder_id: str) -> None:
    """Take the folder out of the list (KeyError for an unknown id); data_dir and the disk are untouched."""
    with _settings_update():
        content = _load(strict=True)
        content["folders"].remove(_entry_for_id(content, folder_id))
        _save(content)


def open_folder(folder_id: str) -> Folder:
    """Make the folder the one opened at the next start (KeyError for an unknown id).

    The previous folder of an earlier move is forgotten: it belonged to the folder being left.
    """
    with _settings_update():
        content = _load(strict=True)
        entry = _entry_for_id(content, folder_id)
        content["data_dir"] = entry["path"]
        content.pop("previous_data_dir", None)
        _save(content)
        return _folder(entry)


def touch_folder_opened(path: Path, now: datetime | None = None) -> None:
    """Record the opening time (local, to the second) of the listed folder at path; nothing when it is not listed."""
    with _settings_update():
        content = _load(strict=True)
        entry = _entry_for_path(content, path)
        if entry is None:
            return
        entry["last_opened"] = (now or datetime.now()).isoformat(timespec="seconds")
        _save(content)


def most_recent_present_folder(exclude_id: str | None = None) -> Folder | None:
    """Return the most recently opened folder whose directory exists, or None.

    A folder never opened (no date) comes after every dated one; among those the file order decides.
    exclude_id leaves one folder out (the one being deleted).
    """
    present = [f for f in read_folders() if f.id != exclude_id and f.path.is_dir()]
    dated = [f for f in present if f.last_opened]
    if dated:
        return max(dated, key=lambda f: f.last_opened)  # ISO local times sort as text; max keeps the first of equals
    return present[0] if present else None


def write_data_dir(path: Path, previous: Path | None = None) -> None:
    """Record path as the data folder and list it, atomically (see _write_settings).

    previous is the folder the data was moved away from: it is remembered so that Options can
    offer to delete it, and its list entry moves to path keeping its id and name. Without it,
    any earlier previous folder is forgotten and path is added to the list when it is new.
    """
    with _settings_update():
        content = _load(strict=True)
        content["data_dir"] = str(path)
        content.pop("previous_data_dir", None)
        if previous is not None:
            content["previous_data_dir"] = str(previous)
            moved = _entry_for_path(content, previous)
            target = _entry_for_path(content, path)
            if moved is not None and target is None:
                moved["path"] = str(path)
            elif target is not None and moved is not target:
                # path was already listed: keep that entry, drop the old one. It now holds the
                # data that come from previous, so it takes previous's marker or loses its own.
                target.pop(FROM_V1, None)
                if moved is not None:
                    if moved.get(FROM_V1) is True:
                        target[FROM_V1] = True
                    content["folders"].remove(moved)
        _ensure_entry(content, path)
        _save(content)


def clear_previous_data_dir() -> None:
    """Forget the previous data folder (deleted, or no longer wanted), atomically; the data folder is kept.

    No-op without a settings file, and also when the file is not valid JSON (it is left as it
    is: rewriting it would lose data_dir). An OSError other than "no such file" is raised.
    """
    with _settings_update():
        if _read_raw(strict=True) is None:
            return
        content = _load(strict=True)
        content.pop("previous_data_dir", None)
        _save(content)


def clear_data_dir() -> None:
    """Forget the data folder (the next start asks for one again), atomically; no-op without a settings file.

    The list of folders and the other keys of the file are kept.
    """
    with _settings_update():
        if not settings_path().exists():
            return
        content = _load(strict=True)
        content.pop("data_dir", None)
        _save(content)


LANGUAGES = ("fr", "en")
INSTALLED_LANGUAGE_FILE = Path(__file__).resolve().parent.parent / "language.txt"
"""Written by the Windows installer: the language chosen there, until another one is chosen in NovaCompte."""


def read_language() -> str | None:
    """Return the language of NovaCompte on this computer: the last one chosen, else the installer's; None without either.

    Only for what is shown before a base is open (first screens, launcher, icon menu): each base
    keeps its own setting. In server mode there is no such computer, hence None.
    """
    if server_mode.enabled():
        return None
    chosen = _load().get("language")
    if chosen in LANGUAGES:
        return chosen
    try:
        installed = INSTALLED_LANGUAGE_FILE.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return None
    return installed if installed in LANGUAGES else None


def write_language(language: str) -> None:
    """Remember the language for the next start, atomically; no-op in server mode or for an unknown one."""
    if server_mode.enabled() or language not in LANGUAGES:
        return
    with _settings_update():
        content = _load(strict=True)
        if content.get("language") != language:
            content["language"] = language
            _save(content)


MCP_TOKEN_SOURCES = ("copied", "created")


def _mcp_token_entry(entry) -> dict | None:
    """Return a clean {"hash", "source"} entry of "mcp_tokens", or None when it is malformed.

    Well formed: source "copied" or "created", hash a non-empty string; "created" may also have
    a null hash (a deleted token). A copied entry always comes from a database hash, so a null
    one is malformed.
    """
    if not isinstance(entry, dict) or entry.get("source") not in MCP_TOKEN_SOURCES:
        return None
    token_hash, source = entry.get("hash"), entry["source"]
    if isinstance(token_hash, str) and token_hash:
        return {"hash": token_hash, "source": source}
    if token_hash is None and source == "created":
        return {"hash": None, "source": source}
    return None


def read_mcp_tokens() -> dict[str, dict]:
    """Return the Claude token hashes of this computer: {client: {"hash": str | None, "source": "copied" | "created"}}.

    Only well-formed entries are returned (any client name: the caller keeps the ones it knows).
    Never raises: a missing, locked or damaged file, or an unusable "mcp_tokens" value, reads as
    {}. The MCP guard calls this at every request, and a damaged file must not turn into a 500;
    mcp_token then falls back on the hashes of the open folder's database.
    """
    try:
        tokens = _load().get("mcp_tokens")
    except Exception:  # noqa: BLE001 - the guard must never fail on this file, see above
        logger.exception("Reading the Claude token hashes of the settings file failed")
        return {}
    if not isinstance(tokens, dict):
        return {}
    clean = {}
    for client, entry in tokens.items():
        cleaned = _mcp_token_entry(entry)
        if isinstance(client, str) and cleaned is not None:
            clean[client] = cleaned
    return clean


def write_mcp_token(client: str, token_hash: str | None, source: str) -> None:
    """Record the token hash of client on this computer (None: deleted), with its source, atomically.

    source is "copied" or "created" (made or deleted from Options); ValueError otherwise. The
    other clients and the other keys of the file are kept. A locked file raises OSError (strict
    read), as for every writer here. Like add_folder or write_data_dir, a file that exists but
    is not valid JSON is rebuilt: this writer only runs on a user gesture (create or delete a
    token), and the "created" entry it writes is the strict regime, so a lost earlier entry can
    only refuse more, never accept a replaced token. The automatic copy at the unlock goes
    through adopt_mcp_tokens instead, which never touches a damaged file.
    """
    if source not in MCP_TOKEN_SOURCES:
        raise ValueError(f"Source de jeton inconnue : {source}")
    with _settings_update():
        content = _load(strict=True)
        tokens = content.get("mcp_tokens")
        if not isinstance(tokens, dict):
            tokens = {}
        tokens[client] = {"hash": token_hash, "source": source}
        content["mcp_tokens"] = tokens
        _save(content)


def adopt_mcp_tokens(hashes: dict[str, str], folder: Path) -> list[str]:
    """Record each client -> hash of hashes as "copied" where the computer has no usable entry; return those clients.

    hashes come from the database of folder, the folder the process runs on. They are adopted
    only when folder is listed with the FROM_V1 marker, that is when it was known before this
    version: the copy is meant for the continuity of the update. A folder added later (opened
    from elsewhere, an imported base, a restored export) may hold a token of someone else,
    which must not become valid in every folder of this computer; such a folder keeps its own
    old token for itself only (mcp_token.accepted_hashes). Nothing is written then.

    The check and the write happen within one strict load and one save, under the settings
    lock, so an entry written meanwhile (a token just created) is seen and never overwritten.
    Nothing is written when there is nothing to copy. A file that exists but is not a JSON
    object is left untouched (same guard as clear_previous_data_dir): rebuilding it would lose
    data_dir and the folders, and a "created" entry it may still hold would give way to an old
    database hash, accepting a replaced token again. A locked file raises OSError.
    """
    with _settings_update():
        if not settings_path().exists():
            return []  # no file, no folder from the migration
        if _read_raw(strict=True) is None:
            logger.warning("The settings file is not valid JSON: the Claude token hashes are not copied to it")
            return []
        content = _load(strict=True)
        entry = _entry_for_path(content, folder)
        if entry is None or entry.get(FROM_V1) is not True:
            return []
        tokens = content.get("mcp_tokens")
        if not isinstance(tokens, dict):
            tokens = {}
        adopted = []
        for client, token_hash in hashes.items():
            if _mcp_token_entry(tokens.get(client)) is None and isinstance(token_hash, str) and token_hash:
                tokens[client] = {"hash": token_hash, "source": "copied"}
                adopted.append(client)
        if adopted:
            content["mcp_tokens"] = tokens
            _save(content)
        return adopted


def _documents_folder() -> Path | None:
    """Ask Windows for the known folder Documents (OneDrive redirection included); None when the call fails."""
    if os.name != "nt":
        return None
    import ctypes  # Windows only: imported here so that the module loads under Linux
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    folder_id = GUID()
    ole32 = ctypes.OleDLL("ole32")
    ole32.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(GUID)]
    if ole32.CLSIDFromString(_FOLDERID_DOCUMENTS, ctypes.byref(folder_id)) != 0:
        return None
    shell32 = ctypes.WinDLL("shell32")
    shell32.SHGetKnownFolderPath.argtypes = [
        ctypes.POINTER(GUID),
        wintypes.DWORD,
        wintypes.HANDLE,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    shell32.SHGetKnownFolderPath.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.c_void_p()
    try:
        if shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(buffer)) != 0:
            return None
        return Path(ctypes.wstring_at(buffer.value)) if buffer.value else None
    finally:
        if buffer.value:
            ole32.CoTaskMemFree(buffer)


def default_data_dir() -> Path:
    """Return the suggested data folder: "NovaCompte" in the Windows Documents folder.

    A base left in the folder suggested under the former name is suggested again (new computer,
    settings file lost): proposing an empty folder next to it would look like lost accounts.
    Falls back to ~/Documents only when the Windows call fails.
    On a Mac: "NovaCompte" in the user folder, because iCloud may take the Documents folder away.
    """
    if platforms.is_mac():
        return Path.home() / APP_NAME
    documents = _documents_folder() or Path.home() / "Documents"
    current, former = documents / APP_NAME, documents / FORMER_NAME
    if not current.exists() and (former / "data" / "newmoney.db").is_file():
        return former
    return current


def _mac_mounts() -> str:
    """Return what /sbin/mount says of the volumes of this Mac; empty when it cannot answer."""
    try:
        return subprocess.run(["/sbin/mount"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("The volumes of this Mac could not be listed", exc_info=True)
        return ""


def _mac_volume_type(path: Path) -> str | None:
    """Return the type (apfs, smbfs...) of the volume that holds path: the longest mount point around it."""
    best, kind = 0, None
    for match in _MAC_MOUNT.finditer(_mac_mounts()):
        point = Path(match["point"])
        if len(point.parts) > best and data_folder.is_inside(path, point):
            best, kind = len(point.parts), match["type"]
    return kind


def is_synced_path(path: Path) -> bool:
    """Tell whether, on a Mac, path is where iCloud, OneDrive or Dropbox may take the files.

    macOS does not say whether iCloud takes the Desktop and the Documents: they count as taken.
    The real folder is looked at too: ~/OneDrive is a link to Library/CloudStorage.
    """
    if not platforms.is_mac():
        return False
    home = Path.home()
    places = [home / place for place in _MAC_SYNCED_PLACES]
    return any(data_folder.is_inside(candidate, place) for candidate in (path, path.resolve()) for place in places)


def folder_warning(path: Path) -> str | None:
    """Return the French warning to confirm before putting accounts in path (network share, online service), or None."""
    if is_network_path(path):
        return data_folder.NETWORK_MESSAGE
    if is_synced_path(path):
        return SYNCED_MESSAGE
    return None


def is_network_path(path: Path) -> bool:
    """Tell whether path is on a network share: a UNC name, a drive letter that Windows reports as remote, or a network volume of a Mac."""
    if platforms.is_mac():
        return _mac_volume_type(path) in _MAC_NETWORK_VOLUMES
    text = str(path)
    if text.startswith(("\\\\?\\UNC\\", "//?/UNC/")):
        return True
    if text.startswith(("\\\\?\\", "//?/")):
        text = text[4:]  # an extended-length local path such as \\?\C:\folder
    elif text.startswith(("\\\\", "//")):
        return True
    drive, _ = os.path.splitdrive(text)
    if len(drive) != 2 or drive[1] != ":" or os.name != "nt":
        return False
    import ctypes  # Windows only: imported here so that the module loads under Linux
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetDriveTypeW.restype = wintypes.UINT
    return kernel32.GetDriveTypeW(drive + "\\") == _DRIVE_REMOTE
