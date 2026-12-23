"""Routes of the list of account folders: list, create or list an existing one, open one, rename, relocate, unlist,
and delete one for good.

The list, create and open routes answer without a session (see FREE_PATHS in backend/security/guard.py):
at the password screen the user must be able to leave a folder whose password is lost, and none of
them reads or erases account data. Rename and unlist (PATCH and DELETE on a folder id), and the
contents and delete-forever routes, need a session, like the rest of Options. Every route is
refused in server mode, where the folder is fixed.
"""

import logging
import os
import secrets
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from backend import app_settings, database, platforms
from backend.app_settings import Folder, FolderNameError
from backend.routers.security import (
    BUSY_MESSAGE,
    FOLDER_SAVED_MESSAGE,
    KEYFILE_MISMATCH_MESSAGE,
    LOCAL_FOLDER_ONLY_MESSAGE,
    SESSION_WAIT_SECONDS,
    SETTINGS_WRITE_FAILED_MESSAGE,
    WRONG_CURRENT_PASSWORD_MESSAGE,
    _chosen_folder,
    _client_id,
    _is_local_client,
    _prepare,
    _require_local_client,
    _restart_after,
    _setup_lock,
    _too_many_attempts,
    refuse_in_server_mode,
)
from backend.schemas import (
    DataDirResult,
    FolderContentsRead,
    FolderCreateRequest,
    FolderDeleteForeverRequest,
    FolderOpenRequest,
    FolderRead,
    FoldersRead,
    FolderUpdateRequest,
)
from backend.security import keys
from backend.security.state import security_state
from backend.services import data_folder
from backend.services.mny_rebuild import exclusive_database_operation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/security/folders", tags=["folders"], dependencies=[Depends(refuse_in_server_mode)])

FOLDER_HOLDS_A_BASE_MESSAGE = "Ce dossier contient déjà une base NovaCompte : utilisez Ouvrir un dossier existant."
FOLDER_NOT_EMPTY_MESSAGE = "Ce dossier n'est pas vide : choisissez un dossier vide ou un nouveau nom."
NO_BASE_IN_FOLDER_MESSAGE = (
    "Aucune base NovaCompte dans ce dossier : pour en créer une, utilisez Nouveau dossier."
)
FOLDER_ALREADY_OPEN_MESSAGE = "Ce dossier est déjà ouvert."
UNKNOWN_FOLDER_MESSAGE = "Dossier inconnu : il a peut-être été retiré de la liste."
UNUSABLE_FOLDER_MESSAGE = "Ce dossier ne peut pas être utilisé : choisissez-en un autre."
FOLDER_NOT_MISSING_MESSAGE = "Ce dossier n'est pas introuvable."
NO_BASE_TO_RELOCATE_MESSAGE = "Aucune base NovaCompte dans ce dossier : choisissez celui qui contient vos données."
FOLDER_ALREADY_LISTED_MESSAGE = "Ce dossier figure déjà dans la liste."
OPEN_FOLDER_STAYS_MESSAGE = "Le dossier ouvert ne se retire pas de la liste : ouvrez-en un autre d'abord."
NAME_MISMATCH_MESSAGE = "Le nom saisi ne correspond pas."
FOLDER_DELETED_MESSAGE = "Dossier supprimé : relancez NovaCompte"
"""Answer of a deletion for good outside the launcher (start.bat): the server stops after it."""
OTHER_FOLDER_DELETED_MESSAGE = "Dossier supprimé"
"""Answer of the deletion of a folder that is not open: nothing restarts, the open folder keeps working."""
DELETED_BUT_LIST_NOT_UPDATED_MESSAGE = (
    "Le dossier a été supprimé, mais la liste des dossiers n'a pas pu être mise à jour : "
    "relancez NovaCompte, puis retirez-le de la liste s'il y figure encore."
)
OTHER_DELETED_BUT_LIST_NOT_UPDATED_MESSAGE = (
    "Le dossier a été supprimé, mais la liste des dossiers n'a pas pu être mise à jour : "
    "retirez-le de la liste."
)
OPEN_FOLDER_LABEL = "dossier ouvert"
"""Name given in an overlap refusal to the folder this process runs on when it is not in the list."""
FALLBACK_LOG_NAME = "newmoney.log"


def _folder_read(folder: Folder) -> FolderRead:
    """Describe a listed folder for the page: its state on disk, and whether it is the folder this process runs on."""
    root = database.DATA_ROOT
    return FolderRead(
        id=folder.id,
        name=folder.name,
        path=str(folder.path),
        last_opened=folder.last_opened,
        exists=folder.path.is_dir(),
        has_database=data_folder.has_database(folder.path),
        current=root is not None and data_folder.same_folder(folder.path, root),
    )


def _is_open(path: Path) -> bool:
    """Tell whether path is the folder this process runs on (not the data_dir setting, which changes before the restart)."""
    root = database.DATA_ROOT
    return root is not None and data_folder.same_folder(path, root)


def _switch_to(folder: Folder, background_tasks: BackgroundTasks) -> DataDirResult:
    """Lock the application, make folder the one opened at the next start, and schedule the restart.

    The lock comes first: if the settings cannot be written (500, nothing restarted) the
    application stays locked rather than half switched. Call it under _setup_lock.
    """
    security_state.lock()
    try:
        app_settings.open_folder(folder.id)
    except KeyError:
        raise HTTPException(status_code=404, detail=UNKNOWN_FOLDER_MESSAGE)
    except OSError:
        logger.exception("Saving the data folder setting failed")
        raise HTTPException(status_code=500, detail=SETTINGS_WRITE_FAILED_MESSAGE)
    result = _restart_after(background_tasks, FOLDER_SAVED_MESSAGE)
    result.folder_id = folder.id
    result.folder_name = folder.name
    return result


def _nested_message(listed: Folder) -> str:
    """Tell that a new folder may not be (inside, around or equal to) the listed folder."""
    return (
        f'Le nouveau dossier et le dossier "{listed.name}" ne doivent pas être l\'un dans l\'autre : '
        "choisissez un dossier séparé. Rien n'a été créé."
    )


def _clean_name(name: str | None, exclude_id: str | None = None) -> str:
    """Return the name cleaned by app_settings.clean_folder_name; HTTPException(422) when it is unusable."""
    try:
        return app_settings.clean_folder_name(name, exclude_id)
    except FolderNameError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def _password_uncheckable_message() -> str:
    """Say that a folder without its key file must be deleted by hand, with the file manager of this system."""
    return (
        "Le mot de passe de ce dossier ne peut pas être vérifié : son fichier de clés est absent ou illisible. "
        "Rien n'a été supprimé. Utilisez Retirer de la liste, puis supprimez le dossier vous-même dans "
        + ("le Finder." if platforms.is_mac() else "l'Explorateur.")
    )


def _check_new_folder(path: Path) -> None:
    """Refuse (409, or 422 for an unreadable path) a new folder that holds a base, is not empty or overlaps a listed one.

    The overlap check comes before the emptiness one: a folder around a listed folder is never
    empty, and "not empty" would hide the real reason.
    """
    if data_folder.has_database(path):
        raise HTTPException(status_code=409, detail=FOLDER_HOLDS_A_BASE_MESSAGE)
    for listed in app_settings.read_folders():
        if data_folder.is_inside(path, listed.path) or data_folder.is_inside(listed.path, path):
            raise HTTPException(status_code=409, detail=_nested_message(listed))
    try:
        if path.exists() and (not path.is_dir() or not data_folder.is_empty_folder(path)):
            raise HTTPException(status_code=409, detail=FOLDER_NOT_EMPTY_MESSAGE)
    except OSError:
        raise HTTPException(status_code=422, detail=UNUSABLE_FOLDER_MESSAGE)


@router.get("", response_model=FoldersRead, response_model_exclude_unset=True)
def list_folders(request: Request) -> FoldersRead:
    """List the account folders, the most recently opened first (never opened ones last, in list order).

    The paths are those of this computer: another device of the network gets an empty list.
    """
    if not _is_local_client(request):
        return FoldersRead(folders=[])
    folders = app_settings.read_folders()
    dated = sorted((f for f in folders if f.last_opened), key=lambda f: f.last_opened, reverse=True)
    ordered = dated + [f for f in folders if not f.last_opened]
    return FoldersRead(
        folders=[_folder_read(f) for f in ordered], new_folder_base=str(app_settings.default_data_dir())
    )


@router.post("", response_model=DataDirResult, response_model_exclude_none=True)
def create_folder(payload: FolderCreateRequest, request: Request, background_tasks: BackgroundTasks):
    """Create a new folder ("new") or list a folder that already holds a base ("existing"), then open it.

    The name is checked before anything touches the disk, so a 422 creates nothing. A new folder
    must be empty or absent, hold no base and not overlap a listed folder (409); an existing one
    must hold a base and not be the open one (409), and when it is already listed it is simply
    opened (the name sent is ignored; a blank name is taken as none, the suggested one is used). A network folder is 409 with "network": true until
    confirm_network is sent. 422 for a name or a path that cannot be used.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        new = payload.mode == "new"
        name = _clean_name(payload.name) if new else None
        path = _chosen_folder(payload.path)
        if new:
            _check_new_folder(path)
        else:
            if not data_folder.has_database(path):
                raise HTTPException(status_code=409, detail=NO_BASE_IN_FOLDER_MESSAGE)
            if _is_open(path):
                raise HTTPException(status_code=409, detail=FOLDER_ALREADY_OPEN_MESSAGE)
            listed = app_settings.folder_for_path(path)
            if listed is not None:
                return _switch_to(listed, background_tasks)
            # A blank name counts as absent: the page may send its empty field.
            name = _clean_name(payload.name) if payload.name and payload.name.strip() else app_settings.suggest_folder_name(path)
        if not payload.confirm_network and (warning := app_settings.folder_warning(path)):
            return JSONResponse({"detail": warning, "network": True}, status_code=409)
        if new:
            _prepare(path)
        try:
            folder = app_settings.add_folder(path, name)
        except FolderNameError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except OSError:
            logger.exception("Saving the folder list failed")
            raise HTTPException(status_code=500, detail=SETTINGS_WRITE_FAILED_MESSAGE)
        return _switch_to(folder, background_tasks)


@router.post("/open", response_model=DataDirResult, response_model_exclude_none=True)
def open_listed_folder(payload: FolderOpenRequest, request: Request, background_tasks: BackgroundTasks):
    """Open a listed folder and restart: 404 for an unknown id, 409 for the open folder or one that is missing.

    A listed folder without a base opens too: the first-run assistant then creates one in it.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        folder = app_settings.find_folder(payload.id)
        if folder is None:
            raise HTTPException(status_code=404, detail=UNKNOWN_FOLDER_MESSAGE)
        if _is_open(folder.path):
            raise HTTPException(status_code=409, detail=FOLDER_ALREADY_OPEN_MESSAGE)
        if not folder.path.is_dir():
            raise HTTPException(
                status_code=409,
                detail=f"Dossier introuvable : {folder.path}. Rebranchez le disque, ou utilisez Retrouver dans Options.",
            )
        return _switch_to(folder, background_tasks)


@router.patch("/{folder_id}", response_model=FolderRead)
def update_folder(folder_id: str, payload: FolderUpdateRequest, request: Request) -> FolderRead:
    """Rename a listed folder and/or point it at the place where its data now are (valid session, this computer only).

    404 for an unknown id. A name that cannot be used is 422. A new path is accepted only for a
    folder that is missing on disk (409 otherwise), and only when it holds a base and is not the
    path of another entry (409): the entry keeps its id and name. Everything is checked before
    anything is written, so a refusal changes nothing. The disk is never touched.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        folder = app_settings.find_folder(folder_id)
        if folder is None:
            raise HTTPException(status_code=404, detail=UNKNOWN_FOLDER_MESSAGE)
        name = _clean_name(payload.name, exclude_id=folder_id) if payload.name is not None else None
        path = None
        if payload.path is not None:
            path = _chosen_folder(payload.path)
            if folder.path.is_dir():
                raise HTTPException(status_code=409, detail=FOLDER_NOT_MISSING_MESSAGE)
            if not data_folder.has_database(path):
                raise HTTPException(status_code=409, detail=NO_BASE_TO_RELOCATE_MESSAGE)
            other = app_settings.folder_for_path(path)
            if other is not None and other.id != folder_id:
                raise HTTPException(status_code=409, detail=FOLDER_ALREADY_LISTED_MESSAGE)
        try:
            if name is not None:
                folder = app_settings.rename_folder(folder_id, name)
            if path is not None:
                folder = app_settings.relocate_folder(folder_id, path)
        except KeyError:
            raise HTTPException(status_code=404, detail=UNKNOWN_FOLDER_MESSAGE)
        except FolderNameError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except OSError:
            logger.exception("Saving the folder list failed")
            raise HTTPException(status_code=500, detail=SETTINGS_WRITE_FAILED_MESSAGE)
        return _folder_read(folder)


@router.delete("/{folder_id}", status_code=204)
def remove_folder(folder_id: str, request: Request) -> Response:
    """Take a folder out of the list (valid session, this computer only); its files stay on the disk.

    404 for an unknown id, 409 for the folder this process runs on: it stays listed until
    another one is opened.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        folder = app_settings.find_folder(folder_id)
        if folder is None:
            raise HTTPException(status_code=404, detail=UNKNOWN_FOLDER_MESSAGE)
        if _is_open(folder.path):
            raise HTTPException(status_code=409, detail=OPEN_FOLDER_STAYS_MESSAGE)
        try:
            app_settings.remove_folder(folder_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=UNKNOWN_FOLDER_MESSAGE)
        except OSError:
            logger.exception("Saving the folder list failed")
            raise HTTPException(status_code=500, detail=SETTINGS_WRITE_FAILED_MESSAGE)
    return Response(status_code=204)


def _known_folder(folder_id: str) -> Folder:
    """Return the listed folder folder_id; HTTPException(404) for an unknown id."""
    folder = app_settings.find_folder(folder_id)
    if folder is None:
        raise HTTPException(status_code=404, detail=UNKNOWN_FOLDER_MESSAGE)
    return folder


def _vanished_message(folder: Folder) -> str:
    """Tell that a listed folder is not on the disk at the deletion: nothing deleted, it stays listed."""
    return (
        f"Dossier introuvable : {folder.path}. Rien n'a été supprimé et il reste dans la liste. "
        "Rebranchez le disque puis recommencez, ou retirez-le de la liste."
    )


def _require_present(folder: Folder) -> None:
    """Refuse (409, the folder staying listed) a folder that is not on the disk: only "Retirer de la liste" applies then."""
    if not folder.path.is_dir():
        raise HTTPException(status_code=409, detail=_vanished_message(folder))


def _other_keyfile(folder: Folder) -> Path:
    """The key file of a listed folder: data/newmoney.keys.json in it, where database.DATA_DIR puts it for the open one."""
    return keys.keyfile_path(folder.path / "data")


def _exists(path: Path) -> bool:
    """Tell whether path exists in any form (a dangling link included), without following it.

    Unlike os.path.lexists, only "not found" means absent: any other OSError (access refused,
    a path component that is a file) is raised, so that a caller never takes a doubt for an
    absence.
    """
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    return True


def _files_under(folder: Path) -> bool:
    """Tell whether folder holds at least one file at any depth (False when it does not exist); OSError when it cannot be read."""
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        return False
    for entry in entries:
        if entry.is_dir(follow_symlinks=False):
            if _files_under(Path(entry.path)):
                return True
        else:
            return True
    return False


def _holds_no_data(folder: Path) -> bool:
    """Tell whether a folder without key file holds no data at all, so that its name alone may delete it.

    No data: backups/ and imports/ hold no file at any depth (an encrypted backup can still be
    opened with the recovery key, an imported statement is the user's), and data/ holds nothing
    but possibly an empty newmoney.db (any other entry, such as a .restore, .enc, .tmp or journal
    file, or the Money extraction and import cache folders, counts as data). Files in logs/ do not
    count. Raises OSError when one of these folders cannot be read: the caller then refuses.
    """
    try:
        data_entries = list(os.scandir(folder / "data"))
    except FileNotFoundError:
        data_entries = []
    for entry in data_entries:
        empty_base = (
            entry.name == data_folder.DB_FILENAME
            and entry.is_file(follow_symlinks=False)
            and entry.stat(follow_symlinks=False).st_size == 0
        )
        if not empty_base:
            return False
    return not _files_under(folder / "backups") and not _files_under(folder / "imports")


def _confirmation(folder: Folder) -> tuple[str, str | None]:
    """Tell what deleting folder for good asks for, and the French refusal when it cannot be done.

    "open" for the folder this process runs on (its password, then a restart). For another
    folder: "password" when its own key file can be parsed (its password is then checked against
    that file, without opening its base); "name" only when it has no key file and holds no data
    at all (_holds_no_data: never initialised, there is no password to check and nothing to
    lose); "impossible" with _password_uncheckable_message otherwise: a key file that cannot be
    read or parsed, no key file beside a base, backups, imports or any other data, or a key file
    or data folder whose state cannot be established (an error other than "not found"). A key
    file that exists in any form (even a dangling link) is judged by its content, so that a
    damaged one never falls back to the name alone.
    """
    if _is_open(folder.path):
        return "open", None
    keyfile = _other_keyfile(folder)
    try:
        if _exists(keyfile):
            if keys.keyfile_is_readable(keyfile):
                return "password", None
            return "impossible", _password_uncheckable_message()
        if _holds_no_data(folder.path):
            return "name", None
    except OSError:
        logger.warning("The data of the account folder %s could not be looked at", folder.path, exc_info=True)
    return "impossible", _password_uncheckable_message()


def _foreign_entries(folder: Folder) -> list[str]:
    """List what in folder is not NovaCompte's own; HTTPException(409) when the folder cannot be listed at all."""
    try:
        return data_folder.foreign_entries(folder.path)
    except data_folder.FolderNotDeletable as exc:
        raise HTTPException(status_code=409, detail=str(exc))


def _refuse_foreign(folder: Folder) -> None:
    """Refuse (409, the first ten named) a folder that holds anything NovaCompte did not put there."""
    foreign = _foreign_entries(folder)
    if foreign:
        shown = ", ".join(foreign[:10]) + (f" et {len(foreign) - 10} autre(s)" if len(foreign) > 10 else "")
        raise HTTPException(
            status_code=409,
            detail=(
                f"Ce dossier contient autre chose que des fichiers NovaCompte : {shown}. "
                "Rien n'a été supprimé : déplacez ou supprimez ces éléments vous-même, puis réessayez."
            ),
        )


def _other_present_folders(folder: Folder) -> list[Folder]:
    """The other listed folders that are on the disk.

    A listed folder whose disk is unplugged cannot overlap anything reachable, and
    data_folder.folders_overlap answers True for a path it cannot read: passing it on would
    block every deletion for a folder that is merely missing. lexists keeps a dangling link,
    which then counts as overlapping (nothing is deleted on a doubt).
    """
    return [f for f in app_settings.read_folders() if f.id != folder.id and os.path.lexists(f.path)]


def _guarded_folders(folder: Folder) -> list[tuple[str, Path]]:
    """The folders the deletion of folder must not touch, as (name, path): every other present listed folder.

    When folder is not the open one, the folder this process runs on is added even if it is not
    listed (a data folder chosen before the list existed, or unlisted by hand in the settings):
    deleting a folder around it would erase the base in use.
    """
    guarded = [(other.name, other.path) for other in _other_present_folders(folder)]
    root = database.DATA_ROOT
    if root is not None and not _is_open(folder.path) and not any(data_folder.same_folder(path, root) for _, path in guarded):
        guarded.append((OPEN_FOLDER_LABEL, root))
    return guarded


def _refuse_overlap(folder: Folder, guarded: list[tuple[str, Path]]) -> None:
    """Refuse (409) a folder that is, or is nested with, one of the guarded folders, naming it."""
    for name, path in guarded:
        if data_folder.folders_overlap(folder.path, path):
            raise HTTPException(
                status_code=409,
                detail=(
                    f'Ce dossier et le dossier "{name}" sont le même dossier sur le disque, '
                    "ou l'un est dans l'autre : rien n'a été supprimé."
                ),
            )


def _check_password(
    password: str,
    request: Request,
    keyfile: Path,
    expected_key: bytes | None,
    unreadable_message: str | None = None,
) -> JSONResponse | None:
    """Check a folder's password against its key file, like a password change; return the 429 answer to send, or None.

    Same protocol as change_password and the unlock: the retry delay of an unlock applies (429
    while it runs, one delay per client whichever folder is guessed), a wrong password is
    recorded and is 401, and the attempt always ends. The password is proved by unwrapping the
    key file (keys.read_db_key: Argon2id then AES-GCM, whose tag fails for a wrong password); no
    base is opened. expected_key is the key of the open base, compared in constant time so that
    a key file that does not hold it is 409; None for a folder that is not open, whose base is
    never opened. For such a folder the password therefore proves the key file of that folder,
    not the base beside it: a key file planted next to someone else's base would let its own
    password through. Accepted: only someone who can write to that disk can plant a key file,
    and that person can delete the folder anyway. A key file that cannot be read is 409, with
    unreadable_message when given.
    """
    client = _client_id(request)
    wait = security_state.begin_attempt(client)
    if wait > 0:
        return _too_many_attempts(wait)
    try:
        try:
            key = keys.read_db_key(keyfile, password)
        except keys.WrongPasswordError:
            security_state.record_failure(client)
            raise HTTPException(status_code=401, detail=WRONG_CURRENT_PASSWORD_MESSAGE)
        except keys.KeyFileError as exc:
            raise HTTPException(status_code=409, detail=unreadable_message or str(exc))
        if expected_key is not None and not secrets.compare_digest(key, expected_key):
            raise HTTPException(status_code=409, detail=KEYFILE_MISMATCH_MESSAGE)
        security_state.record_success(client)
    finally:
        security_state.end_attempt(client)
    return None


def _log_beside_settings() -> None:
    """Send the root logger to newmoney.log in the logs folder next to the settings file, until the restart.

    The folder's own log has just been released so that it can be deleted; the end of the
    deletion is still worth a log. This is where the launcher logs when there is no data folder.
    A failure is ignored: a missing log must not stop the deletion. Nothing is added when the
    root logger already writes to that file (an earlier attempt that was refused): each line
    would otherwise be written once per attempt.
    """
    folder = app_settings.settings_path().parent / data_folder.LOGS_FOLDER
    target = os.path.abspath(folder / FALLBACK_LOG_NAME)
    if any(getattr(h, "baseFilename", None) == target for h in logging.getLogger().handlers):
        return
    try:
        platforms.create_folder(folder)
        handler = logging.FileHandler(folder / FALLBACK_LOG_NAME, encoding="utf-8")
    except OSError:
        logger.warning("The log beside the settings file could not be opened", exc_info=True)
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)


@router.get("/{folder_id}/contents", response_model=FolderContentsRead, response_model_exclude_none=True)
def folder_contents(folder_id: str, request: Request) -> FolderContentsRead:
    """Tell the deletion dialog what deleting a listed folder for good would erase (valid session, this computer only).

    404 for an unknown id; 409 for a folder that is not open and is missing on disk, or for a
    folder that cannot be listed. others names the other listed folders, which the deletion
    does not touch. confirmation (see _confirmation) tells the dialog which fields to show; for
    "impossible", refusal is the reason the deletion would give.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    folder = _known_folder(folder_id)
    if not _is_open(folder.path):
        _require_present(folder)
    confirmation, refusal = _confirmation(folder)
    contents = data_folder.folder_contents(folder.path)
    return FolderContentsRead(
        name=folder.name,
        path=str(folder.path),
        foreign=_foreign_entries(folder),
        network=app_settings.is_network_path(folder.path),
        others=[f.name for f in app_settings.read_folders() if f.id != folder.id],
        confirmation=confirmation,
        refusal=refusal,
        **contents,
    )


@router.post("/{folder_id}/delete-forever", response_model=DataDirResult, response_model_exclude_none=True)
def delete_folder_forever(
    folder_id: str, payload: FolderDeleteForeverRequest, request: Request, background_tasks: BackgroundTasks
):
    """Delete a listed folder for good: the open one (then a restart) or another one (no restart).

    Valid session, this computer only, 404 for an unknown id. The open folder goes through
    _delete_open_folder, another one through _delete_other_folder; both run under _setup_lock,
    so no folder switch nor creation happens meanwhile.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        folder = _known_folder(folder_id)
        if _is_open(folder.path):
            return _delete_open_folder(folder, payload, request, background_tasks)
        return _delete_other_folder(folder, payload, request)


def _delete_other_folder(folder: Folder, payload: FolderDeleteForeverRequest, request: Request):
    """Delete for good a listed folder that is not open, then unlist it; the open folder keeps working.

    The checks come in this order and nothing is deleted while one fails: 422 the name typed
    again is not exactly the folder's; 409 the folder is missing on disk (it stays listed); then
    by _confirmation: "impossible" is 409 _password_uncheckable_message, "password" checks the
    password against that folder's own key file, with the throttle of the unlock (401, 429,
    409 for a key file that cannot prove it), "name" checks nothing more (a folder never
    initialised has no password); 409 for a foreign entry, for a folder that is, or is nested
    with, another present listed folder or the open folder (listed or not), and for a folder
    that vanished since. Then its log handlers are released and it is deleted. Unlike the open
    folder, nothing is locked, no request is waited for and nothing restarts: the base in use
    is not touched, and session, engine and data_dir stay as they are. A base held open by
    another program (another NovaCompte process started on that folder) is not detected here:
    the deletion relies on Windows refusing to unlink an open file, which delete_folder_forever
    turns into FolderNotDeletable (409, nothing deleted) since it deletes the base first. A partial deletion is
    500 naming what is left, the folder staying listed; a list that cannot be written after the
    deletion is 500 OTHER_DELETED_BUT_LIST_NOT_UPDATED_MESSAGE. Success answers restart false.
    """
    if payload.name.strip() != folder.name:
        raise HTTPException(status_code=422, detail=NAME_MISMATCH_MESSAGE)
    _require_present(folder)
    confirmation, refusal = _confirmation(folder)
    if confirmation == "impossible":
        raise HTTPException(status_code=409, detail=refusal)
    if confirmation == "password":
        throttled = _check_password(
            payload.password, request, _other_keyfile(folder), None, _password_uncheckable_message()
        )
        if throttled is not None:
            return throttled
    _refuse_foreign(folder)
    guarded = _guarded_folders(folder)
    _refuse_overlap(folder, guarded)
    if not os.path.lexists(folder.path):
        raise HTTPException(status_code=409, detail=_vanished_message(folder))
    data_folder.release_log_files(folder.path)
    try:
        data_folder.delete_folder_forever(folder.path, [path for _, path in guarded])
    except data_folder.FolderNotDeletable as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except data_folder.FolderDeleteError as exc:
        logger.error("The account folder %s was only partly deleted", folder.path)
        raise HTTPException(status_code=500, detail=str(exc))
    try:
        app_settings.remove_folder(folder.id)
    except KeyError:
        pass  # already out of the list: nothing left to remove
    except OSError:
        logger.exception("Updating the folder list after deleting %s failed", folder.path)
        raise HTTPException(status_code=500, detail=OTHER_DELETED_BUT_LIST_NOT_UPDATED_MESSAGE)
    return DataDirResult(restart=False, message=OTHER_FOLDER_DELETED_MESSAGE)


def _delete_open_folder(
    folder: Folder, payload: FolderDeleteForeverRequest, request: Request, background_tasks: BackgroundTasks
):
    """Delete the open folder for good, then open the most recent folder left (or none) and restart.

    The checks come in this order and nothing is deleted while one fails: 422 the name typed
    again is not exactly the folder's (spaces around it aside); the password, as for a password
    change (401, 429 during the retry delay, 409 for a key file that cannot prove it); 409 for a
    foreign entry (the first ten named), for a folder that is, or is nested with, another
    listed folder, and for a folder no longer on the disk (unplugged since the checks: it stays
    listed). Then, under exclusive_database_operation (409 while a Money import or a restore
    runs), the application is locked and the requests still using the database are waited for,
    as for a move (409 BUSY_MESSAGE after SESSION_WAIT_SECONDS, nothing deleted, the
    application staying locked). Then the folder's log is released (Windows will not delete an
    open file) and the folder deleted. A refusal at that point is 409, the application staying
    locked; a partial deletion is 500 naming what is left, the folder staying listed and the
    process running (locked), so the user can still unlist it or open another folder.
    """
    if payload.name.strip() != folder.name:
        raise HTTPException(status_code=422, detail=NAME_MISMATCH_MESSAGE)
    throttled = _check_password(
        payload.password, request, keys.keyfile_path(database.DATA_DIR), security_state.current_key()
    )
    if throttled is not None:
        return throttled
    _refuse_foreign(folder)
    guarded = _guarded_folders(folder)
    _refuse_overlap(folder, guarded)

    if not os.path.lexists(folder.path):
        # The disk dropped since the checks: the service would see nothing to delete and succeed.
        raise HTTPException(status_code=409, detail=_vanished_message(folder))

    with exclusive_database_operation():  # no Money import nor restore replaces the database meanwhile
        security_state.lock()
        if not database.wait_for_idle_sessions(SESSION_WAIT_SECONDS):
            # A request or an MCP call started before the lock still holds the base: Windows would
            # refuse to delete it after the key file and the backups were gone.
            raise HTTPException(status_code=409, detail=BUSY_MESSAGE)
        if not os.path.lexists(folder.path):  # dropped during the wait
            raise HTTPException(status_code=409, detail=_vanished_message(folder))
        data_folder.release_log_files(folder.path)
        _log_beside_settings()
        try:
            data_folder.delete_folder_forever(folder.path, [path for _, path in guarded])
        except data_folder.FolderNotDeletable as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except data_folder.FolderDeleteError as exc:
            logger.error("The account folder %s was only partly deleted", folder.path)
            raise HTTPException(status_code=500, detail=str(exc))

    try:
        try:
            app_settings.remove_folder(folder.id)
        except KeyError:
            pass  # already out of the list: nothing left to remove
        following = app_settings.most_recent_present_folder(exclude_id=folder.id)
        if following is not None:
            app_settings.open_folder(following.id)
        else:
            app_settings.clear_data_dir()
    except (OSError, KeyError):
        logger.exception("Updating the folder list after deleting %s failed", folder.path)
        raise HTTPException(status_code=500, detail=DELETED_BUT_LIST_NOT_UPDATED_MESSAGE)
    result = _restart_after(background_tasks, FOLDER_DELETED_MESSAGE)
    if following is not None:
        result.folder_id = following.id
        result.folder_name = following.name
    return result
