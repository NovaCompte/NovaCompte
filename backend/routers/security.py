"""Security routes: data folder, lock status, setup, unlock, lock, recovery, password, idle delay, MCP token, activity and imports.

Argon2id derivation and the database conversion are slow and blocking, so the routes that
run them are plain (sync) functions, which FastAPI runs in a worker thread: the event loop
never waits on them, nor on the state lock. Secrets (password, database key, recovery key)
are never logged; the recovery key leaves the server once, in the answer to the setup.
"""

import errno
import ipaddress
import logging
import math
import os
import secrets
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlmodel import Session

from backend import app_settings, database, platforms, runtime, server_mode
from backend.database import get_db_session, require_data_folder
from backend.models import Setting
from backend.routers.system import _is_safe_backup_filename
from backend.schemas import (
    DataDirDeleteRequest,
    DataDirDeleteResult,
    DataDirInfo,
    DataDirMoveRequest,
    DataDirRequest,
    DataDirResult,
    FolderPickRead,
    FolderPickRequest,
    IdleSettingsRead,
    IdleSettingsRequest,
    McpClient,
    McpTokenRead,
    McpTokenRequest,
    PasswordChangeRequest,
    PasswordRequest,
    PlaintextBackupsRead,
    PurgePlaintextRead,
    PurgePlaintextRequest,
    RecoverRequest,
    SecurityStatusRead,
    SetupRead,
)
from backend.security import device, keys, setup_token, sqlcipher
from backend.security.convert import encrypt_plain_database, list_plaintext_backups
from backend.security.guard import (
    ALREADY_CONFIGURED_MESSAGE,
    SESSION_COOKIE,
    SESSION_EXPIRED_MESSAGE,
    SETUP_TOKEN_MESSAGE,
    UPLOAD_NO_SPACE_MESSAGE,
    is_loopback_address,
    open_during_money_import,
)
from backend.security.mcp_token import adopt_database_tokens, create_token, delete_token
from backend.security.sqlcipher import WrongKeyError, is_plaintext_sqlite
from backend.security.state import IDLE_MINUTES_SETTING, security_state
from backend.services import data_folder, folder_picker, full_export, import_archive
from backend.services.backup import create_backup, validate_backup_schema
from backend.services.database_file import refuse_if_held
from backend.services.errors import NewerDatabaseError, UpdateBackupError
from backend.services.mny_rebuild import exclusive_database_operation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/security", tags=["security"])

ENCRYPTED_COPY_NAME = "newmoney.db.enc"
SETUP_FAILED_MESSAGE = "La création de la base chiffrée a échoué : rien n'a été modifié, réessayez"
CONVERT_FAILED_MESSAGE = "La conversion de la base a échoué : votre base d'origine est intacte, réessayez"
CONVERTED_BUT_LOCKED_MESSAGE = (
    "La base a été chiffrée mais son ouverture a échoué : conservez la clé de secours ci-dessous, "
    "puis déverrouillez NovaCompte avec votre mot de passe"
)
KEYFILE_MISMATCH_MESSAGE = "Le fichier de clés ne correspond pas à la base : utilisez la clé de secours"
RECOVERY_KEY_REFUSED_MESSAGE = "Clé de secours incorrecte : elle n'ouvre pas cette base"
RECOVER_FAILED_MESSAGE = "La récupération a échoué : réessayez"
WRONG_CURRENT_PASSWORD_MESSAGE = "Mot de passe actuel incorrect"
"""Answer of a wrong current password; frontend/js/security.js matches this exact text."""
PASSWORD_CHANGE_FAILED_MESSAGE = "Le changement de mot de passe a échoué : l'ancien mot de passe reste valable"
INVALID_PLAINTEXT_BACKUP_MESSAGE = (
    "Suppression refusée : seules des copies en clair newmoney_*.db du dossier des sauvegardes sont acceptées"
)
PURGE_FAILED_MESSAGE = "La suppression d'une copie en clair a échoué : fermez les programmes qui l'utilisent et réessayez"
IMPORT_SUFFIX = ".import"
IMPORT_PLAINTEXT_MESSAGE = (
    "Cette base n'est pas chiffrée : copiez-la dans le dossier data de NovaCompte (sous le nom newmoney.db), "
    "l'application proposera alors de la convertir"
)
IMPORT_WRONG_KEY_MESSAGE = "Cette clé de secours n'ouvre pas ce fichier"
IMPORT_INVALID_MESSAGE = "Ce fichier n'est pas une base NovaCompte valide"
IMPORT_FAILED_MESSAGE = "L'import de la base a échoué : rien n'a été modifié, réessayez"
LOCAL_SETUP_ONLY_MESSAGE = "La création du mot de passe se fait depuis l'ordinateur qui fait tourner NovaCompte"
LOCAL_FOLDER_ONLY_MESSAGE = "Le choix du dossier de données se fait depuis l'ordinateur qui fait tourner NovaCompte"
SERVER_FIXED_FOLDER_MESSAGE = "Sur un serveur, le dossier de données est fixé par sa configuration (NEWMONEY_DATA_DIR)"
SERVER_CONVERT_MESSAGE = (
    "Une base non chiffrée ne peut pas être convertie sur un serveur : convertissez-la dans l'application "
    "Windows, faites un export complet, puis restaurez-le sur un serveur vide"
)
FOLDER_ALREADY_CHOSEN_MESSAGE = "Le dossier de données est déjà choisi"
FOLDER_SAVED_MESSAGE = "Dossier enregistré : relancez NovaCompte"
"""Answer of a folder change outside the launcher (start.bat): the server stops after it."""
FOLDER_FORGOTTEN_MESSAGE = "Réglage effacé : relancez NovaCompte pour choisir un autre dossier"
FOLDER_NOT_MISSING_MESSAGE = "Le dossier de données n'est pas introuvable : rien à effacer"
SETTINGS_WRITE_FAILED_MESSAGE = "L'enregistrement du dossier choisi a échoué : réessayez"
NESTED_FOLDERS_MESSAGE = (
    "Le nouveau dossier et le dossier actuel ne doivent pas être l'un dans l'autre : "
    "choisissez un dossier séparé. Rien n'a été déplacé."
)
DATABASE_IN_THE_WAY_MESSAGE = "Ce dossier contient déjà une base NovaCompte : choisissez un autre dossier. Rien n'a été déplacé."
MOVE_FAILED_LOCKED_NOTE = " NovaCompte est verrouillé : déverrouillez-le avec votre mot de passe pour continuer."
BUSY_MESSAGE = "Une opération est en cours : réessayez dans un instant"
PICKER_BUSY_MESSAGE = "La fenêtre de choix du dossier est déjà ouverte : elle est peut-être derrière une autre fenêtre"
PICKER_UNAVAILABLE_MESSAGE = "Le choix du dossier par fenêtre n'est pas disponible ici : saisissez le chemin complet"
PICKER_FAILED_MESSAGE = "La fenêtre de choix du dossier n'a pas pu s'ouvrir : saisissez le chemin complet"
SESSION_WAIT_SECONDS = 10.0
"""How long a move waits for the requests already using the database before it gives up."""
OLD_FOLDER_ONLY_MESSAGE = "Seul l'ancien dossier laissé par le dernier déplacement peut être supprimé"
OLD_FOLDER_NESTED_MESSAGE = "L'ancien dossier contient le dossier actuel (ou l'inverse) : il n'est pas supprimé"
EMPTY_DATABASE_MESSAGE = (
    "Le dossier choisi contient un fichier data\\newmoney.db vide : supprimez-le, ou choisissez un autre dossier. "
    "Rien n'a été déplacé."
)

class ConvertedButLocked(Exception):
    """The database was encrypted but could not be opened; carries the recovery key to hand to the user."""

    def __init__(self, recovery_key: str, previous_keyfile: str | None) -> None:
        """Keep the recovery key (the only copy the user will ever get) and the name of the key file set aside."""
        super().__init__("Opening the freshly encrypted database failed")
        self.recovery_key = recovery_key
        self.previous_keyfile = previous_keyfile


_setup_lock = threading.Lock()
"""Serializes setups so two simultaneous requests cannot both create the database."""


def refuse_in_server_mode() -> None:
    """FastAPI dependency: raise 409 in server mode, where the data folder is fixed by NEWMONEY_DATA_DIR.

    Declared in the route decorator so it runs before the body is validated.
    """
    if server_mode.enabled():
        raise HTTPException(status_code=409, detail=SERVER_FIXED_FOLDER_MESSAGE)


def _client_id(request: Request) -> str:
    """Identify the caller for the retry delay: its address, or "unknown" when the server does not know it.

    An IPv6 address counts as its whole /64: one subscriber owns that many, and changing
    address must not buy a fresh guess. An IPv4 address mapped in IPv6 stays itself.
    """
    if not request.client:
        return "unknown"
    host = request.client.host
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6 and address.ipv4_mapped is None:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return host


def _is_local_client(request: Request) -> bool:
    """Tell whether the request comes from this computer (a loopback address)."""
    return is_loopback_address(request.client.host if request.client else None)


def _require_local_client(request: Request, detail: str = LOCAL_SETUP_ONLY_MESSAGE) -> None:
    """Raise HTTPException(403) with detail unless the request comes from this computer (a loopback address).

    The first-run routes choose the data folder and create the password: in network mode
    another device of the LAN must not be able to take the application over before its owner does.
    """
    if not _is_local_client(request):
        raise HTTPException(status_code=403, detail=detail)


def _require_setup_access(request: Request) -> None:
    """Guard the three first-run routes (setup, import-existing, restore-export).

    Outside server mode this is the loopback rule of _require_local_client. In server mode the
    loopback rule is meaningless (the reverse proxy sits between the browser and the server), so
    it is ignored entirely: only the one-time token shown in the server log is accepted, sent in
    the X-Setup-Token header. Raises HTTPException(403) when the request does not qualify.
    """
    if not server_mode.enabled():
        _require_local_client(request)
        return
    if not setup_token.is_valid(request.headers.get(setup_token.HEADER)):
        raise HTTPException(status_code=403, detail=SETUP_TOKEN_MESSAGE)


def _is_known_browser(request: Request) -> bool:
    """Tell whether the global cap on attempts does not concern this caller.

    A browser that already unlocked this folder, or (outside server mode) the computer that
    runs NovaCompte: an attacker on the network must not be able to keep its user waiting.
    """
    if not server_mode.enabled() and _is_local_client(request):
        return True
    return device.is_known(request.cookies.get(device.DEVICE_COOKIE))


def _remember_browser(response: Response, request: Request) -> None:
    """Set the cookie that exempts this browser from the global cap (see backend.security.device)."""
    value = device.issue()
    if value is None:
        return
    response.set_cookie(
        device.DEVICE_COOKIE,
        value,
        max_age=device.DEVICE_MAX_AGE_SECONDS,
        httponly=True,
        samesite="strict",
        path="/security",
        secure=request.url.scheme == "https",
    )


def _too_many_attempts(wait: float) -> JSONResponse:
    """Answer 429 telling the client how many whole seconds it must wait before another attempt."""
    retry_after = math.ceil(wait)
    return JSONResponse(
        {"detail": f"Trop d'essais : patientez {retry_after} s avant de réessayer", "retry_after": retry_after},
        status_code=429,
        headers={"Retry-After": str(retry_after)},
    )


def _attach_session(response: Response, request: Request) -> None:
    """Create a session and set its cookie (HttpOnly, SameSite=Strict, no expiry).

    The cookie is Secure when the request arrived over HTTPS (behind the trusted reverse proxy
    in server mode, whose forwarded scheme the proxy middleware applies to the scope); over the
    local plain HTTP of the desktop application it is not, or the browser would drop it.
    Outside server mode it also records the opening date of the folder and, for a folder known
    before the update, copies its Claude token hashes to the computer (mcp_token.adopt_database_tokens).
    """
    token = security_state.create_session()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="strict",
        path="/",
        secure=request.url.scheme == "https",
    )
    _remember_browser(response, request)
    if not server_mode.enabled():
        try:
            app_settings.touch_folder_opened(database.DATA_ROOT)
        except OSError:
            # The opening itself succeeded: a settings file that cannot be written only loses the date.
            logger.warning("Recording the last opening of the data folder failed", exc_info=True)
        adopt_database_tokens()  # logs and swallows its own errors


def _replace_database(source: Path, target: Path) -> None:
    """Atomically put the encrypted copy source in place of the database target."""
    os.replace(source, target)


def _remove_database_files() -> None:
    """Delete the database file and its SQLite side files (used to undo a setup of an empty database)."""
    for suffix in ("", "-journal", "-wal", "-shm"):
        database.DB_PATH.with_name(database.DB_PATH.name + suffix).unlink(missing_ok=True)


def _remove_keyfile(keyfile: Path) -> None:
    """Delete the key file and the temporary file a failed atomic write may have left."""
    keyfile.unlink(missing_ok=True)
    keyfile.with_name(keyfile.name + ".tmp").unlink(missing_ok=True)


def _set_aside_keyfile(keyfile: Path) -> str | None:
    """Rename an existing key file to "newmoney.keys.<YYYYMMDD_HHMMSS>.json.old" in its folder; return the new name.

    Returns None when there is no key file. A key file next to a plaintext database may be the
    only password-protected copy of the key of earlier encrypted backups, so it is never
    overwritten (it holds no clear secret). A name already taken gets a "_2", "_3"... suffix.
    """
    if not keyfile.exists():
        return None
    stem = keyfile.name.removesuffix(".json")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = keyfile.with_name(f"{stem}.{stamp}.json.old")
    counter = 2
    while target.exists():
        target = keyfile.with_name(f"{stem}.{stamp}_{counter}.json.old")
        counter += 1
    keyfile.rename(target)
    return target.name


def _create_new_database(password: str) -> bytes:
    """Create an empty encrypted database under a new key, protected by password; return the key.

    The database is created and opened first, the key file written last. On any failure
    the application is locked again and both files are removed, so the state is setup again.
    """
    keyfile = keys.keyfile_path(database.DATA_DIR)
    key = keys.generate_db_key()
    try:
        database.DB_PATH.unlink(missing_ok=True)  # an empty leftover of an aborted creation
        security_state.unlock_with_key(key)
        keys.write_keyfile(keyfile, key, password)
    except Exception:
        logger.exception("Creating the encrypted database failed")
        security_state.lock()
        _remove_database_files()
        _remove_keyfile(keyfile)
        raise HTTPException(status_code=500, detail=SETUP_FAILED_MESSAGE)
    return key


def _convert_plain_database(password: str) -> tuple[bytes, str | None]:
    """Encrypt the plaintext database in place under a new key, protected by password.

    Returns the key and the name of the key file set aside (None when there was none).
    Raises ConvertedButLocked when the encrypted database could not be opened afterwards, and
    NewerDatabaseError, before anything is written, when a newer NovaCompte wrote the database.
    A plaintext safety copy is taken first. The encrypted copy is built and verified next to
    the database; only then is an existing key file renamed to .old (see _set_aside_keyfile),
    the new key file written and the database replaced. If the key file cannot be written or
    the replacement fails, the new key file is removed so the state is convert again, the
    .old file stays where it is and the plaintext database stays untouched.
    """
    keyfile = keys.keyfile_path(database.DATA_DIR)
    encrypted_copy = database.DB_PATH.with_name(ENCRYPTED_COPY_NAME)
    security_state.lock()  # make sure no engine holds the plaintext file open (Windows cannot replace it then)
    key = keys.generate_db_key()
    refuse_if_held(database.DB_PATH)  # a Mac would replace it without a word
    validate_backup_schema(database.DB_PATH, key)  # called for its refusal of a newer database only
    previous_keyfile = None
    keyfile_is_new = False  # until then, a file at keyfile is the old one and must not be removed
    try:
        create_backup(database.DB_PATH, database.BACKUPS_DIR)
        encrypt_plain_database(database.DB_PATH, encrypted_copy, key)
        previous_keyfile = _set_aside_keyfile(keyfile)
        keyfile_is_new = True
        keys.write_keyfile(keyfile, key, password)
        _replace_database(encrypted_copy, database.DB_PATH)
    except Exception:
        logger.exception("Converting the plaintext database failed")
        if keyfile_is_new:
            _remove_keyfile(keyfile)
        encrypted_copy.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=CONVERT_FAILED_MESSAGE)
    try:
        security_state.unlock_with_key(key)
    except Exception:
        logger.exception("Opening the freshly encrypted database failed")
        raise ConvertedButLocked(keys.format_recovery_key(key), previous_keyfile)
    return key, previous_keyfile


def _setup(password: str) -> SetupRead:
    """Run the setup for the current state; return the recovery key, the plaintext backup names and the key file set aside."""
    with _setup_lock:
        status = security_state.status()
        if status not in ("setup", "convert"):
            raise HTTPException(status_code=409, detail=ALREADY_CONFIGURED_MESSAGE)
        if status == "setup":
            key, previous_keyfile = _create_new_database(password), None
        else:
            key, previous_keyfile = _convert_plain_database(password)
        backups = [path.name for path in list_plaintext_backups(database.BACKUPS_DIR)]
        return SetupRead(
            recovery_key=keys.format_recovery_key(key), plaintext_backups=backups, previous_keyfile=previous_keyfile
        )


def _refuse_during_database_operation() -> None:
    """Raise ConflictError (409) while the database is being copied, restored or rebuilt.

    Those operations lock or detach the database first. Opening it again meanwhile would let
    the user write in a file that is being copied or about to be replaced. The lock is only
    probed, not held: opening the database itself may take it (leftover sweep).
    """
    with exclusive_database_operation():
        pass


def _unlock(password: str) -> None:
    """Check password against the key file and open the database when it is still locked.

    Raises HTTPException(409) for a state that cannot be unlocked (including a missing
    database, which unlocking would otherwise silently create) and WrongPasswordError for a
    wrong password. When another browser already unlocked the application, only the
    password is checked.
    """
    status = security_state.status()
    if status not in ("locked", "unlocked"):
        raise HTTPException(status_code=409, detail="Déverrouillage impossible dans l'état actuel de NovaCompte")
    try:
        key = keys.read_db_key(keys.keyfile_path(database.DATA_DIR), password)
    except keys.KeyFileError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if status == "locked":
        _refuse_during_database_operation()
        try:
            security_state.unlock_with_key(key)
        except WrongKeyError:
            raise HTTPException(status_code=409, detail=KEYFILE_MISMATCH_MESSAGE)


def _folder_details(status: str) -> dict:
    """Return the data folder fields of the status answer for status (see SecurityStatusRead)."""
    if status == "choose_folder":
        legacy_data = data_folder.has_legacy_data()
        details = {"default_data_dir": str(app_settings.default_data_dir()), "legacy_data": legacy_data}
        if legacy_data:
            details["legacy_path"] = str(data_folder.legacy_root())
        return details
    if status == "data_dir_missing":
        return {"data_dir": str(database.DATA_ROOT)}
    return {}


def _folder_name_details() -> dict:
    """Return folder_count, and folder_id / folder_name when the folder in use is listed (local, outside server mode).

    The folder in use is the one this process runs on (database.DATA_ROOT), not the data_dir
    setting: after an opening the setting already names the next folder while the old process
    still answers, and the page watches folder_id to know when the restart is done.
    """
    folders = app_settings.read_folders()
    details = {"folder_count": len(folders)}
    root = database.DATA_ROOT
    current = next((f for f in folders if data_folder.same_folder(f.path, root)), None) if root else None
    if current is not None:
        details.update(folder_id=current.id, folder_name=current.name)
    return details


@router.get("/status", response_model=SecurityStatusRead, response_model_exclude_unset=True)
def get_status(request: Request) -> SecurityStatusRead:
    """Lock state; the idle delay only for a browser holding a valid session.

    While no data folder is chosen, or the chosen one is missing, the computer running New
    Money also gets the folder details (another device of the LAN does not: they are paths of
    this computer). In server mode, the setup state also says that the first run needs the
    one-time setup token (setup_token_required); the field is absent otherwise. server_mode is
    true in every state of the server mode (absent otherwise): the lock screen shows the
    server's way out of the convert and data_dir_missing states instead of the PC's. This
    computer also gets the number of listed account folders and the name of the one in use
    (outside server mode, where the folder is fixed). While a Money import has the database out,
    a browser holding a live session is told unlocked (guard.open_during_money_import): the
    import keeps the key and the sessions, and the lock screen must not cover its wait.
    """
    status = security_state.status()
    if status != "unlocked" and open_during_money_import(request.cookies.get(SESSION_COOKIE)):
        status = "unlocked"  # a Money import has the database out; the key and this session stay
    has_session = status == "unlocked" and security_state.is_session_valid(request.cookies.get(SESSION_COOKIE))
    local = _is_local_client(request)
    details = _folder_details(status) if local else {}
    if has_session and security_state.backup_warning:
        details["backup_warning"] = security_state.backup_warning
    if local and not server_mode.enabled():
        details.update(_folder_name_details())
        language = app_settings.read_language()
        if language is not None:
            details["language"] = language
    if server_mode.enabled():
        details["server_mode"] = True
        if status == "setup":
            details["setup_token_required"] = True
    return SecurityStatusRead(
        status=status, idle_minutes=security_state.idle_minutes if has_session else None, **details
    )


def _relative_folder_message() -> str:
    """Ask for a full path, with an example of this system."""
    example = "/Users/vous/NovaCompte" if platforms.is_mac() else "C:\\Users\\vous\\Documents\\NovaCompte"
    return f"Indiquez le chemin complet du dossier, par exemple {example}"


def _chosen_folder(text: str) -> Path:
    """Return the folder typed by the user; HTTPException(422) unless it is a full path outside the code folder.

    One pair of surrounding double quotes is removed (a path pasted from the Explorer). A
    folder inside the code folder is refused: a reinstall would replace it, and the move of
    the code folder's data would copy a folder into itself. On a Mac, where it is the usual way
    of writing it, a leading ~ stands for the user folder.
    """
    text = text.strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        text = text[1:-1].strip()  # "Copier en tant que chemin d'accès" in the Windows Explorer adds quotes
    path = Path(text).expanduser() if platforms.is_mac() and text.startswith("~/") else Path(text)
    if not text or not path.is_absolute():
        raise HTTPException(status_code=422, detail=_relative_folder_message())
    code_folder = data_folder.legacy_root()
    if data_folder.is_inside(path, code_folder):
        raise HTTPException(
            status_code=422,
            detail=f"Choisissez un dossier en dehors du dossier de l'application : {code_folder}",
        )
    return path


def _restart_after(background_tasks: BackgroundTasks, message: str, notice: str | None = None) -> DataDirResult:
    """Schedule the restart (launcher, server mode) or the stop (start.bat) once the answer is sent; return the answer.

    The data folder paths are read when the process starts, so a new folder needs a new process.
    notice is a French remark for the user about what was done (or left undone).
    """
    if runtime.restarts_by_itself():
        background_tasks.add_task(runtime.request_restart)
        return DataDirResult(restart=True, notice=notice)
    background_tasks.add_task(runtime.request_stop)
    return DataDirResult(restart=True, message=message, notice=notice)


def _save_folder(path: Path) -> None:
    """Save path as the data folder setting; HTTPException(500) when the file cannot be written."""
    try:
        app_settings.write_data_dir(path)
    except OSError:
        logger.exception("Saving the data folder setting failed")
        raise HTTPException(status_code=500, detail=SETTINGS_WRITE_FAILED_MESSAGE)


def _prepare(path: Path) -> None:
    """Prepare the folder layout of path; HTTPException(422) when the folder cannot be used."""
    try:
        data_folder.prepare_folder(path)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def _move_legacy_data(path: Path) -> str | None:
    """Move the code folder's data into path and save the setting before the originals are deleted.

    Returns a notice listing the originals that could not be deleted and the files in clear
    now in path (see data_folder.plaintext_notice), None when there is neither.
    Raises HTTPException(409) when path holds an empty newmoney.db and HTTPException(500)
    when the move failed (nothing deleted then, setting not saved).
    """
    if (path / "data" / data_folder.DB_FILENAME).exists():
        raise HTTPException(status_code=409, detail=EMPTY_DATABASE_MESSAGE)
    _prepare(path)
    try:
        data_folder.migrate_legacy(path, before_delete=lambda: app_settings.write_data_dir(path))
    except data_folder.MigrationError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    notices = []
    left_behind = data_folder.remaining_legacy_files()
    if left_behind:
        notices.append(
            f"Vos données ont été déplacées, mais {len(left_behind)} fichier(s) n'ont pas pu être supprimés de "
            f"{data_folder.legacy_root()} : {', '.join(left_behind)}. Leur copie est dans le nouveau dossier ; "
            "supprimez-les vous-même une fois NovaCompte vérifié."
        )
    plaintext = data_folder.plaintext_notice(path)
    if plaintext:
        notices.append(plaintext)
    return " ".join(notices) or None


@router.post(
    "/data-dir",
    response_model=DataDirResult,
    response_model_exclude_none=True,
    dependencies=[Depends(refuse_in_server_mode)],
)
def choose_data_dir(payload: DataDirRequest, request: Request, background_tasks: BackgroundTasks):
    """Choose the data folder at first launch (state choose_folder only), then restart NovaCompte.

    Refused with 403 from another computer than the server's and 409 once a folder is chosen
    (also when it was saved by this process and the restart is pending). A path that is not
    a full path, or lies in the code folder, or cannot be written, is 422. A network folder
    is 409 with "network": true until confirm_network is sent. A folder holding a database
    is taken as it is, nothing written in it (with migrate_legacy, a notice says the code
    folder's base was left in place). Otherwise it is prepared and, with migrate_legacy,
    receives the data of the code folder: the setting is saved once every copy is verified
    and in place, before the originals are deleted (500 with nothing deleted when the move
    or the saving fails, 409 for an empty newmoney.db in the way). The answer then says to
    relaunch (start.bat) and the server stops once it is sent, or the launcher restarts it.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        if security_state.status() != "choose_folder" or app_settings.read_data_dir() is not None:
            raise HTTPException(status_code=409, detail=FOLDER_ALREADY_CHOSEN_MESSAGE)
        path = _chosen_folder(payload.path)
        if not payload.confirm_network and (warning := app_settings.folder_warning(path)):
            return JSONResponse({"detail": warning, "network": True}, status_code=409)
        move = payload.migrate_legacy and data_folder.has_legacy_data()
        notice = None
        if data_folder.has_database(path):
            logger.info("The chosen data folder already holds a database: taken as it is")
            if move:
                notice = (
                    "Le dossier choisi contient déjà une base NovaCompte : elle est utilisée telle quelle. "
                    f"La base de {data_folder.legacy_root()} n'a pas été déplacée, elle y reste."
                )
            _save_folder(path)
        elif move:
            notice = _move_legacy_data(path)
        else:
            _prepare(path)
            _save_folder(path)
    return _restart_after(background_tasks, FOLDER_SAVED_MESSAGE, notice)


@router.get("/data-dir/info", response_model=DataDirInfo, dependencies=[Depends(require_data_folder)])
def data_dir_info() -> DataDirInfo:
    """Give the data folder in use and the previous one left by the last move from Options.

    The previous folder is only given while it still exists on disk and is not the folder in use.
    """
    previous = app_settings.read_previous_data_dir()
    if previous is not None and (not previous.exists() or data_folder.same_folder(previous, database.DATA_ROOT)):
        previous = None
    return DataDirInfo(data_dir=str(database.DATA_ROOT), previous_data_dir=str(previous) if previous else None)


@router.post(
    "/data-dir/move",
    response_model=DataDirResult,
    response_model_exclude_none=True,
    dependencies=[Depends(refuse_in_server_mode), Depends(require_data_folder)],
)
def move_data_dir(payload: DataDirMoveRequest, request: Request, background_tasks: BackgroundTasks):
    """Move the data folder from Options (valid session, this computer only), then restart NovaCompte.

    The data of the folder in use is copied into the chosen folder and checked (see
    data_folder.move_root); the originals stay where they are, and the old folder is
    remembered in the settings so that delete-old can remove it later. The database is
    locked first so nothing is written during the copy: after a failure it stays locked
    (500, nothing saved, the copies removed), also when a request already using the database
    does not finish within SESSION_WAIT_SECONDS (409, nothing copied). Refused with 409 before anything is done when
    the folders lie one inside the other, the chosen one holds a database, or a Money import
    or a backup restore runs (exclusive_database_operation, held until the copy ends), and with 409
    "network": true until confirm_network is sent for a network folder. The answer carries
    old_root, and a notice when the new folder holds files in clear (data_folder.plaintext_notice);
    the server restarts (launcher) or stops (start.bat) once it is sent.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        path = _chosen_folder(payload.path)
        source = database.DATA_ROOT
        if data_folder.is_inside(path, source) or data_folder.is_inside(source, path):
            raise HTTPException(status_code=409, detail=NESTED_FOLDERS_MESSAGE)
        if not payload.confirm_network and (warning := app_settings.folder_warning(path)):
            return JSONResponse({"detail": warning, "network": True}, status_code=409)
        if (path / "data" / data_folder.DB_FILENAME).exists():
            raise HTTPException(status_code=409, detail=DATABASE_IN_THE_WAY_MESSAGE)
        _prepare(path)
        with exclusive_database_operation():  # no Money import nor restore replaces the database meanwhile
            security_state.lock()
            if not database.wait_for_idle_sessions(SESSION_WAIT_SECONDS):
                # A request that started before the lock still holds the database: copying now could miss its writes.
                raise HTTPException(status_code=409, detail=BUSY_MESSAGE)
            try:
                data_folder.move_root(
                    source, path, after_copy=lambda: app_settings.write_data_dir(path, previous=source)
                )
            except data_folder.MigrationError as exc:
                raise HTTPException(status_code=500, detail=str(exc) + MOVE_FAILED_LOCKED_NOTE)
    result = _restart_after(background_tasks, FOLDER_SAVED_MESSAGE, data_folder.plaintext_notice(path))
    result.old_root = str(source)
    return result


@router.post(
    "/data-dir/delete-old",
    response_model=DataDirDeleteResult,
    dependencies=[Depends(refuse_in_server_mode), Depends(require_data_folder)],
)
def delete_old_data_dir(payload: DataDirDeleteRequest, request: Request) -> DataDirDeleteResult:
    """Delete the old data folder left by a move from Options (valid session, this computer only).

    Only the folder remembered in the settings as previous_data_dir is accepted (403 for any
    other path), and only when it holds nothing but what was copied into the folder in use
    (409 listing the other files, nothing deleted). The memory is forgotten once it is deleted
    (or already gone).
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        previous = app_settings.read_previous_data_dir()
        if previous is None or not data_folder.same_folder(Path(payload.path), previous):
            raise HTTPException(status_code=403, detail=OLD_FOLDER_ONLY_MESSAGE)
        current = database.DATA_ROOT
        if data_folder.is_inside(previous, current) or data_folder.is_inside(current, previous):
            raise HTTPException(status_code=409, detail=OLD_FOLDER_NESTED_MESSAGE)
        try:
            data_folder.delete_old_folder(previous, current)
        except data_folder.OldFolderNotDeletable as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except data_folder.OldFolderError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        try:
            app_settings.clear_previous_data_dir()
        except OSError:
            # The folder is gone and the info route hides a previous folder that does not exist: no failure to report.
            logger.exception("Forgetting the previous data folder failed")
    return DataDirDeleteResult()


@router.post("/pick-folder", response_model=FolderPickRead, dependencies=[Depends(refuse_in_server_mode)])
def pick_folder(payload: FolderPickRequest, request: Request) -> FolderPickRead:
    """Open the folder dialog of the system on this computer and return the folder picked (None when cancelled).

    The page cannot read a full path from the browser, so the server, which runs on the
    user's computer, shows the dialog itself (backend.services.folder_picker). It only fills
    the field of the page: nothing is saved here, the usual folder routes still check the
    choice. Free (the first-run screen has no session) but refused with 403 from another
    device: the dialog would open on a screen its user cannot see. 409 while a dialog is
    already open, 501 outside Windows and the Mac application, 500 when the dialog cannot be shown.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    try:
        return FolderPickRead(path=folder_picker.pick_folder(payload.initial))
    except folder_picker.PickerBusyError:
        raise HTTPException(status_code=409, detail=PICKER_BUSY_MESSAGE)
    except folder_picker.PickerUnavailableError:
        raise HTTPException(status_code=501, detail=PICKER_UNAVAILABLE_MESSAGE)
    except Exception:  # a ctypes or shell failure: the user can still type the path
        logger.exception("The folder dialog failed")
        raise HTTPException(status_code=500, detail=PICKER_FAILED_MESSAGE)


@router.post(
    "/data-dir/reset",
    response_model=DataDirResult,
    response_model_exclude_none=True,
    dependencies=[Depends(refuse_in_server_mode)],
)
def reset_data_dir(request: Request, background_tasks: BackgroundTasks):
    """Forget the chosen data folder when it is missing (state data_dir_missing only), then restart NovaCompte.

    Refused with 403 from another computer than the server's and 409 in any other state.
    Nothing is deleted: the folder itself is out of reach. After the restart the first-run
    screen asks for a folder again.
    """
    _require_local_client(request, LOCAL_FOLDER_ONLY_MESSAGE)
    with _setup_lock:
        if security_state.status() != "data_dir_missing":
            raise HTTPException(status_code=409, detail=FOLDER_NOT_MISSING_MESSAGE)
        security_state.lock()
        app_settings.clear_data_dir()
    return _restart_after(background_tasks, FOLDER_FORGOTTEN_MESSAGE)


@router.post("/setup", response_model=SetupRead)
def setup(payload: PasswordRequest, request: Request, response: Response):
    """Create the password and the encrypted database (or encrypt the existing one), then open a session.

    Refused with 403 from another computer than the server's (in server mode: without the
    one-time setup token), 409 once configured and 422
    for a password under 12 characters. In server mode a plaintext database (state convert) is
    refused with 409 and the way through the Windows application: no token is issued in that
    state, so the 403 token message would only mislead. The recovery key in the answer is shown only here.
    previous_keyfile names the key file found next to a converted plaintext database and kept
    aside as .old (null otherwise). When the database was encrypted but cannot be opened, the
    answer is 500 with detail, recovery_key and previous_keyfile, and no session.
    """
    if server_mode.enabled() and security_state.status() == "convert":
        raise HTTPException(status_code=409, detail=SERVER_CONVERT_MESSAGE)
    _require_setup_access(request)
    try:
        keys.validate_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    try:
        result = _setup(payload.password)
    except ConvertedButLocked as exc:
        return JSONResponse(
            {
                "detail": CONVERTED_BUT_LOCKED_MESSAGE,
                "recovery_key": exc.recovery_key,
                "previous_keyfile": exc.previous_keyfile,
            },
            status_code=500,
        )
    setup_token.clear()
    _attach_session(response, request)
    return result


@router.post("/unlock")
def unlock(payload: PasswordRequest, request: Request, response: Response):
    """Open a session with the password; 429 while the client must wait or has an attempt running, 401 for a wrong password.

    The attempt slot is reserved before the Argon2 derivation, so parallel guesses from one
    client cannot share a delay window.
    """
    client = _client_id(request)
    wait = security_state.begin_attempt(client, _is_known_browser(request))
    if wait > 0:
        return _too_many_attempts(wait)
    try:
        try:
            _unlock(payload.password)
        except keys.WrongPasswordError:
            security_state.record_failure(client)
            raise HTTPException(status_code=401, detail="Mot de passe incorrect")
        security_state.record_success(client)
    finally:
        security_state.end_attempt(client)
    _attach_session(response, request)
    return {"status": "unlocked"}


@router.post("/lock", status_code=204)
def lock(request: Request, response: Response) -> None:
    """Lock the application: the database is closed and every session ends.

    Without a session only this computer may lock it (never on a server, where every request
    comes through the proxy): anyone else could throw the user and Claude out at will. Already
    locked, there is nothing to protect and the answer is 204.
    """
    trusted = not server_mode.enabled() and _is_local_client(request)
    if not trusted and security_state.has_key():
        if not security_state.is_session_valid(request.cookies.get(SESSION_COOKIE)):
            raise HTTPException(status_code=401, detail=SESSION_EXPIRED_MESSAGE)
    security_state.lock()
    response.delete_cookie(SESSION_COOKIE, path="/")


def _check_new_password(password: str) -> None:
    """Raise HTTPException(422) when password is shorter than the minimum length."""
    try:
        keys.validate_password(password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def _parse_recovery_key(text: str) -> bytes:
    """Decode the recovery key typed by the user, or raise HTTPException(400) "Clé de secours invalide"."""
    try:
        return keys.parse_recovery_key(text)
    except keys.InvalidRecoveryKey as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _recover(db_key: bytes, new_password: str) -> None:
    """Open the database with db_key (the recovery key), then protect it with new_password and unlock.

    Raises WrongKeyError when the key does not open the database, NewerDatabaseError when a
    newer NovaCompte wrote it. The key file is written only once the key is proven and the
    database readable, so a refusal changes nothing on disk.
    """
    _refuse_during_database_operation()
    connection = sqlcipher.connect(database.DB_PATH, db_key)
    try:
        database.check_schema_version(connection)
    finally:
        connection.close()
    try:
        keys.write_keyfile(keys.keyfile_path(database.DATA_DIR), db_key, new_password)
        security_state.unlock_with_key(db_key)
    except UpdateBackupError:
        raise  # its own message says what to do; the new password is already in place
    except Exception:
        logger.exception("Recovering the database failed")
        raise HTTPException(status_code=500, detail=RECOVER_FAILED_MESSAGE)


@router.post("/recover")
def recover(payload: RecoverRequest, request: Request, response: Response):
    """Open a session with the recovery key and set a new password (state locked or keyfile_missing).

    A malformed or mistyped key is 400 and is not counted as a guess; a well-formed key that
    does not open the database is 401 and delayed like a wrong password (429 while waiting).
    """
    db_key = _parse_recovery_key(payload.recovery_key)
    _check_new_password(payload.new_password)
    if security_state.status() not in ("locked", "keyfile_missing"):
        raise HTTPException(status_code=409, detail="La récupération n'est pas possible dans l'état actuel de NovaCompte")
    client = _client_id(request)
    wait = security_state.begin_attempt(client, _is_known_browser(request))
    if wait > 0:
        return _too_many_attempts(wait)
    try:
        try:
            _recover(db_key, payload.new_password)
        except WrongKeyError:
            security_state.record_failure(client)
            raise HTTPException(status_code=401, detail=RECOVERY_KEY_REFUSED_MESSAGE)
        security_state.record_success(client)
    finally:
        security_state.end_attempt(client)
    _attach_session(response, request)
    return {"status": "unlocked"}


def _rewrap_key(current_password: str, new_password: str) -> None:
    """Check current_password against the key file and rewrite the file under new_password.

    The database key itself does not change, so every backup stays readable. Raises
    WrongPasswordError for a wrong current password and HTTPException(409) for a key file
    that is unreadable or does not hold the key of the open database.
    """
    keyfile = keys.keyfile_path(database.DATA_DIR)
    try:
        key = keys.read_db_key(keyfile, current_password)
    except keys.KeyFileError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not secrets.compare_digest(key, security_state.current_key()):
        raise HTTPException(status_code=409, detail=KEYFILE_MISMATCH_MESSAGE)
    try:
        keys.write_keyfile(keyfile, key, new_password)
    except Exception:
        logger.exception("Rewriting the key file failed")
        raise HTTPException(status_code=500, detail=PASSWORD_CHANGE_FAILED_MESSAGE)


@router.post("/password", status_code=204, dependencies=[Depends(require_data_folder)])
def change_password(payload: PasswordChangeRequest, request: Request, response: Response):
    """Change the password: 401 when the current one is wrong (delayed like an unlock), 422 when the new one is short.

    Every other session ends: the reason to change a password is often that someone else knows it.
    """
    _check_new_password(payload.new_password)
    client = _client_id(request)
    wait = security_state.begin_attempt(client)
    if wait > 0:
        return _too_many_attempts(wait)
    try:
        try:
            _rewrap_key(payload.current_password, payload.new_password)
        except keys.WrongPasswordError:
            security_state.record_failure(client)
            raise HTTPException(status_code=401, detail=WRONG_CURRENT_PASSWORD_MESSAGE)
        security_state.record_success(client)
    finally:
        security_state.end_attempt(client)
    security_state.end_other_sessions(request.cookies.get(SESSION_COOKIE))
    _remember_browser(response, request)  # the new key file no longer accepts the old cookie


@router.put("/settings", response_model=IdleSettingsRead)
def update_settings(
    payload: IdleSettingsRequest, request: Request, session: Session = Depends(get_db_session)
) -> IdleSettingsRead:
    """Save the idle lock delay (5 to 120 minutes, else 422) in the database and apply it at once."""
    setting = session.get(Setting, IDLE_MINUTES_SETTING)
    if setting is None:
        setting = Setting(key=IDLE_MINUTES_SETTING, value=str(payload.idle_minutes))
    else:
        setting.value = str(payload.idle_minutes)
    session.add(setting)
    session.commit()
    security_state.touch(request.cookies.get(SESSION_COOKIE))  # saved by an active user, under either delay
    security_state.set_idle_minutes(payload.idle_minutes)
    return IdleSettingsRead(idle_minutes=payload.idle_minutes)


@router.post("/mcp-token", response_model=McpTokenRead)
def create_mcp_token(
    payload: McpTokenRequest | None = None, session: Session = Depends(get_db_session)
) -> McpTokenRead:
    """Create the MCP access token of one client, or replace it (its previous token stops working).

    The body names the client (claude_code, other_assistant, or claude_desktop, the
    default when there is no body); the other clients' tokens are kept. The token is returned here and nowhere else: only
    its hash is kept, on the computer and in the database (mcp_token.create_token).
    """
    client = payload.client if payload is not None else McpTokenRequest().client
    return McpTokenRead(token=create_token(session, client))


@router.delete("/mcp-token/{client}", status_code=204)
def delete_mcp_token(client: McpClient, session: Session = Depends(get_db_session)) -> None:
    """Delete the MCP access token of one client: it stops working at once, in every account folder.

    The other clients' tokens are kept. Deleting a token that does not exist is not an error.
    """
    delete_token(session, client)


@router.post("/activity", status_code=204)
def activity(request: Request) -> None:
    """Record user activity: restart the idle countdown of the application and of the caller's session.

    The browser is the only caller; other requests do not count.
    """
    security_state.touch(request.cookies.get(SESSION_COOKIE))


def _plaintext_backup_path(filename: str) -> Path:
    """Return the path of the plaintext backup filename, or raise HTTPException(400) when it is not one.

    Accepted: a bare newmoney_*.db name (no separator, no "..", no ":") of an existing
    regular file of the backups folder whose header is that of a plaintext SQLite database.
    """
    if (
        not _is_safe_backup_filename(filename)
        or ":" in filename
        or not filename.startswith("newmoney_")
        or not filename.endswith(".db")
    ):
        raise HTTPException(status_code=400, detail=INVALID_PLAINTEXT_BACKUP_MESSAGE)
    path = database.BACKUPS_DIR / filename
    try:
        is_plaintext = path.is_file() and is_plaintext_sqlite(path)
    except OSError:
        is_plaintext = False
    if not is_plaintext:
        raise HTTPException(status_code=400, detail=INVALID_PLAINTEXT_BACKUP_MESSAGE)
    return path


IMPORTS_COPY_PREFIX = "imports/"
"""Start of the name of a clear statement copy of the imports folder in the list of plaintext copies."""


def _clear_import_copies() -> dict[str, Path]:
    """The statement copies still in clear (kept before they were encrypted), by their listed name."""
    return {
        IMPORTS_COPY_PREFIX + path.relative_to(database.IMPORTS_DIR).as_posix(): path
        for path in import_archive.list_clear_files(database.IMPORTS_DIR)
    }


@router.get("/plaintext-backups", response_model=PlaintextBackupsRead, dependencies=[Depends(require_data_folder)])
def get_plaintext_backups() -> PlaintextBackupsRead:
    """List the copies still in clear: newmoney_*.db of the backups folder, then imports/... statements."""
    backups = [path.name for path in list_plaintext_backups(database.BACKUPS_DIR)]
    return PlaintextBackupsRead(filenames=backups + list(_clear_import_copies()))


@router.post(
    "/purge-plaintext-backups", response_model=PurgePlaintextRead, dependencies=[Depends(require_data_folder)]
)
def purge_plaintext_backups(payload: PurgePlaintextRequest) -> PurgePlaintextRead:
    """Delete the listed copies in clear (backups and statements); one bad name refuses the whole request (400).

    A statement name must be one the list gives: no path is built from the request.
    """
    filenames = list(dict.fromkeys(payload.filenames))
    copies = _clear_import_copies()
    paths = [
        copies.get(filename) or _plaintext_backup_path(filename) for filename in filenames
    ]
    deleted: list[str] = []
    for filename, path in zip(filenames, paths):
        try:
            path.unlink()
        except OSError:
            logger.exception("Deleting a plaintext copy failed")
            raise HTTPException(status_code=500, detail=PURGE_FAILED_MESSAGE)
        deleted.append(filename)
    return PurgePlaintextRead(deleted=deleted)


def _forget_migration_marker() -> None:
    """Before a base from elsewhere is installed: its Claude tokens must never reach the computer (C-247).

    HTTPException(500), nothing installed, when the settings file cannot be written.
    """
    if server_mode.enabled():
        return
    try:
        app_settings.forget_migration_marker(database.DATA_ROOT)
    except OSError:
        logger.exception("Forgetting the migration marker of the folder failed")
        raise HTTPException(status_code=500, detail=SETTINGS_WRITE_FAILED_MESSAGE)


def _store_upload(upload: UploadFile, target: Path) -> None:
    """Write the uploaded file to target (a leftover target is overwritten); 507 when the disk is full."""
    try:
        with open(target, "wb") as handle:
            shutil.copyfileobj(upload.file, handle)
    except OSError as exc:
        if exc.errno != errno.ENOSPC:
            raise
        raise HTTPException(status_code=507, detail=UPLOAD_NO_SPACE_MESSAGE) from exc


def _check_importable(path: Path, db_key: bytes) -> None:
    """Raise HTTPException(400) unless path is an encrypted NovaCompte database that db_key opens and this version reads."""
    if path.stat().st_size == 0:
        raise HTTPException(status_code=400, detail=IMPORT_INVALID_MESSAGE)
    if is_plaintext_sqlite(path):
        raise HTTPException(status_code=400, detail=IMPORT_PLAINTEXT_MESSAGE)
    try:
        valid = validate_backup_schema(path, db_key)
    except WrongKeyError:
        raise HTTPException(status_code=400, detail=IMPORT_WRONG_KEY_MESSAGE)
    except NewerDatabaseError as exc:
        raise HTTPException(status_code=400, detail=exc.message)
    except Exception:
        logger.exception("Reading the uploaded database failed")
        raise HTTPException(status_code=400, detail=IMPORT_INVALID_MESSAGE)
    if not valid:
        raise HTTPException(status_code=400, detail=IMPORT_INVALID_MESSAGE)


def _import_database(upload: UploadFile, db_key: bytes, new_password: str) -> None:
    """Install the uploaded encrypted database, protect it with new_password and unlock.

    The upload goes to "<database>.import" first and is checked there. Only then does it
    replace the database, followed by the key file. On any failure the side file, the
    database and the key file are removed again so the state stays setup.
    """
    keyfile = keys.keyfile_path(database.DATA_DIR)
    import_path = database.DB_PATH.with_name(database.DB_PATH.name + IMPORT_SUFFIX)
    try:
        _store_upload(upload, import_path)
        _check_importable(import_path, db_key)
        _remove_database_files()  # an empty leftover and its stale side files must not meet the new file
        _replace_database(import_path, database.DB_PATH)
        keys.write_keyfile(keyfile, db_key, new_password)
        security_state.unlock_with_key(db_key)
    except HTTPException:
        import_path.unlink(missing_ok=True)
        raise
    except Exception:
        logger.exception("Importing the existing database failed")
        security_state.lock()
        import_path.unlink(missing_ok=True)
        _remove_database_files()
        _remove_keyfile(keyfile)
        raise HTTPException(status_code=500, detail=IMPORT_FAILED_MESSAGE)


@router.post("/import-existing")
def import_existing(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    recovery_key: str = Form(...),
    new_password: str = Form(...),
):
    """Adopt an encrypted NovaCompte database and its recovery key on a fresh install (state setup only).

    Refused with 403 from another computer than the server's (in server mode: without the
    one-time setup token). A plaintext file is refused
    with the way to have it converted instead; a file the key does not open is refused with
    400. On success the key file is created and a session opened.
    """
    _require_setup_access(request)
    db_key = _parse_recovery_key(recovery_key)
    _check_new_password(new_password)
    with _setup_lock:
        if security_state.status() != "setup":
            raise HTTPException(status_code=409, detail=ALREADY_CONFIGURED_MESSAGE)
        _forget_migration_marker()
        _import_database(file, db_key, new_password)
    setup_token.clear()
    _attach_session(response, request)
    return {"status": "unlocked"}


@router.post("/restore-export")
def restore_export(request: Request, response: Response, file: UploadFile = File(...), password: str = Form(...)):
    """Install a full export in the empty data folder (state setup only) and unlock with its password.

    password is the one in use when the export was made. The archive is unpacked and checked
    in a work folder of the data folder first (400 with the reason, nothing installed, when it
    is not an export, the password is wrong or the base is damaged). Refused with 403 from
    another computer than the server's (in server mode: without the one-time setup token) and
    409 once a base exists.
    """
    _require_setup_access(request)
    with _setup_lock:
        if security_state.status() != "setup":
            raise HTTPException(status_code=409, detail=ALREADY_CONFIGURED_MESSAGE)
        _forget_migration_marker()
        workdir = Path(tempfile.mkdtemp(prefix="_restore_", dir=database.DATA_ROOT))
        try:
            archive_path = workdir / "export.zip"
            _store_upload(file, archive_path)
            try:
                db_key = full_export.unpack_and_check(archive_path, password, workdir / "unpacked")
            except full_export.ArchiveError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            try:
                full_export.install_unpacked(workdir / "unpacked", database.DATA_ROOT)
                security_state.unlock_with_key(db_key)
            except Exception:
                logger.exception("Installing the full export failed")
                security_state.lock()
                _remove_database_files()
                _remove_keyfile(keys.keyfile_path(database.DATA_DIR))
                raise HTTPException(status_code=500, detail=IMPORT_FAILED_MESSAGE)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    setup_token.clear()
    _attach_session(response, request)
    return {"status": "unlocked"}
