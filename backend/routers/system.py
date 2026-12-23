"""REST routes for backups (/backup, /backups): create, list, download, restore, and where the files are."""

import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from backend import database, runtime
from backend.schemas import (
    BackupCreateRead,
    BackupLabelWrite,
    BackupListItem,
    BackupPruneRead,
    BackupPruneWrite,
    RestoreResult,
)
from backend.security import keys
from backend.security.state import security_state
from backend.services import full_export
from backend.services.backup import (
    BackupNameTakenError,
    backup_label,
    create_backup,
    prune_automatic_backups,
    rename_backup,
    restore_from_file,
)
from backend.services.database_file import refuse_if_held
from backend.services.mny_rebuild import exclusive_database_operation

RESTORE_WAIT_SECONDS = 10.0
"""How long a full-export restore waits for requests still using the database before giving up."""
RESTORE_BUSY_MESSAGE = "NovaCompte est occupé : réessayez dans un instant"

# Every route reads the data paths: without a usable data folder they answer 423, never a 500 on None.
router = APIRouter(tags=["system"], dependencies=[Depends(database.require_data_folder)])


def _restore(source_path: Path) -> Path:
    """Restore source_path with the current key and return the safety backup path.

    The engine is taken out (new requests are refused as when locked) and the running ones are
    waited for (409 after RESTORE_WAIT_SECONDS), so nothing uses the file being replaced:
    Windows refuses to replace an open file, Linux would replace it under a writer. Pooled
    connections are closed too. It cannot overlap a Money import, which replaces the database
    as well (409 while one runs).
    """
    with exclusive_database_operation():
        key = security_state.current_key()
        engine = security_state.detach_engine()
        try:
            if not database.wait_for_idle_sessions(RESTORE_WAIT_SECONDS):
                raise HTTPException(status_code=409, detail=RESTORE_BUSY_MESSAGE)
            if engine is not None:
                engine.dispose()
            return restore_from_file(source_path, database.DB_PATH, database.BACKUPS_DIR, key)
        finally:
            if engine is not None:
                security_state.reattach_engine(engine)


RESTORED_STOPPED_MESSAGE = "Restauration effectuée : NovaCompte s'est arrêté, relancez-le"


def _restart_after_restore(background_tasks: BackgroundTasks, restored_from: str, safety_backup: Path) -> dict:
    """Schedule the restart (launcher, server mode) or the stop (start.bat) once the answer is sent; return the answer.

    A restored database is only read cleanly by a new process (the engine, the key checks and
    every cache start from it), so NovaCompte restarts by itself instead of asking the user to.
    """
    answer = {"restored_from": restored_from, "safety_backup": safety_backup.name, "restart_required": True}
    if runtime.restarts_by_itself():
        background_tasks.add_task(runtime.request_restart)
        return {**answer, "restart": True}
    background_tasks.add_task(runtime.request_stop)
    return {**answer, "restart": True, "message": RESTORED_STOPPED_MESSAGE}


def _is_safe_backup_filename(filename: str) -> bool:
    """Reject names with a path separator or '..', so a restore cannot leave the backups folder."""
    return "/" not in filename and "\\" not in filename and ".." not in filename


@router.post("/backup", response_model=BackupCreateRead)
def create_backup_endpoint(payload: BackupLabelWrite | None = None) -> dict:
    """Take a backup now, optionally with a name (the body is optional; see BackupLabelWrite)."""
    backup_path = create_backup(database.DB_PATH, database.BACKUPS_DIR, payload.label if payload else None)
    created_at = datetime.fromtimestamp(backup_path.stat().st_mtime).isoformat(timespec="seconds")
    return {"filename": backup_path.name, "created_at": created_at, "label": backup_label(backup_path.name)}


@router.put("/backups/{filename}/label", response_model=BackupCreateRead)
def rename_backup_endpoint(filename: str, payload: BackupLabelWrite) -> dict:
    """Give a backup a name, change it, or remove it (empty label).

    The name is part of the file name (newmoney_<timestamp>__<name>.db), so it stays with the
    file when it is downloaded. The timestamp is kept, so the date and the order do not change.
    """
    if not _is_safe_backup_filename(filename):
        raise HTTPException(status_code=400, detail="Nom de fichier invalide")
    try:
        new_path = rename_backup(database.BACKUPS_DIR, filename, payload.label)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Sauvegarde introuvable") from exc
    except BackupNameTakenError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    created_at = datetime.fromtimestamp(new_path.stat().st_mtime).isoformat(timespec="seconds")
    return {"filename": new_path.name, "created_at": created_at, "label": backup_label(new_path.name)}


@router.get("/backups", response_model=list[BackupListItem])
def list_backups_endpoint() -> list[dict]:
    """Backups available in the backups folder, newest first."""
    if not database.BACKUPS_DIR.exists():
        return []
    files = sorted(
        database.BACKUPS_DIR.glob("newmoney_*.db"),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    return [
        {
            "filename": f.name,
            "label": backup_label(f.name),
            "created_at": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"),
            "size_bytes": f.stat().st_size,
        }
        for f in files
    ]


@router.post("/backups/prune", response_model=BackupPruneRead)
def prune_backups_endpoint(payload: BackupPruneWrite) -> dict:
    """Delete the automatic backups beyond the `keep` newest (Options > Sauvegardes, "Nettoyer").

    Named backups are never touched. With dry_run nothing is deleted: the page shows the count
    and the size in its confirmation first.
    """
    return prune_automatic_backups(database.BACKUPS_DIR, payload.keep, payload.dry_run)


@router.get("/backup/location")
def backup_location_endpoint() -> dict:
    """Where the data lives on this computer: the database file, the backups folder, the data folder and the key file.

    The data folder and the key file are read from the server's configuration, so the page
    never has to know where an installation keeps them.
    """
    return {
        "database_path": str(database.DB_PATH.resolve()),
        "backups_dir": str(database.BACKUPS_DIR.resolve()),
        "data_dir": str(database.DATA_DIR.resolve()),
        "keyfile_path": str(keys.keyfile_path(database.DATA_DIR).resolve()),
    }


@router.get("/backups/{filename}/download")
def download_backup_endpoint(filename: str) -> FileResponse:
    """Send a backup of the backups folder as a file to save (the way to export the database).

    Only the files the list shows can be downloaded: a name with a path, or one that is not
    a newmoney_*.db backup, is refused, so the route cannot read anything else on the disk.
    """
    if (
        not _is_safe_backup_filename(filename)
        or not filename.startswith("newmoney_")
        or not filename.endswith(".db")
    ):
        raise HTTPException(status_code=400, detail="Nom de fichier invalide")
    source_path = database.BACKUPS_DIR / filename
    if not source_path.is_file():
        raise HTTPException(status_code=404, detail="Sauvegarde introuvable")
    return FileResponse(source_path, media_type="application/octet-stream", filename=filename)


@router.post("/backups/{filename}/restore", response_model=RestoreResult)
def restore_backup_endpoint(filename: str, background_tasks: BackgroundTasks) -> dict:
    """Restore a backup from the backups folder.

    A safety backup of the current database is taken first. NovaCompte then restarts by
    itself (launcher) or stops (start.bat): see _restart_after_restore.
    """
    if not _is_safe_backup_filename(filename):
        raise HTTPException(status_code=400, detail="Nom de fichier invalide")
    source_path = database.BACKUPS_DIR / filename
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="Sauvegarde introuvable")
    try:
        safety_backup_path = _restore(source_path)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _restart_after_restore(background_tasks, filename, safety_backup_path)


@router.get("/export/imports")
def export_imports_endpoint() -> dict:
    """How many import files the full export can include (the newest first), for the choice on the page."""
    return {"count": len(full_export.list_import_files(database.IMPORTS_DIR))}


@router.get("/export/full")
def export_full_endpoint(background_tasks: BackgroundTasks, imports: int = Query(default=0, ge=0)) -> FileResponse:
    """Download the full export: database, key file, manifest and the `imports` newest import files.

    The database is copied with create_backup first, so the archive never reads the live file.
    That copy is deleted as soon as the zip holds it: the export is itself the backup, and
    keeping a second copy in the backups folder at every export only used disk space. The zip
    is built in the backups folder under a temporary name and removed once sent.
    """
    database.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    db_copy = create_backup(database.DB_PATH, database.BACKUPS_DIR, "export complet")
    filename = full_export.export_filename()
    target = database.BACKUPS_DIR / f"_export_tmp_{filename}"
    try:
        full_export.build_archive(db_copy, keys.keyfile_path(database.DATA_DIR), database.IMPORTS_DIR, imports, target)
    except BaseException:
        target.unlink(missing_ok=True)  # a partial archive would stay in the backups folder for good
        raise
    finally:
        db_copy.unlink(missing_ok=True)
    background_tasks.add_task(target.unlink, missing_ok=True)
    return FileResponse(target, media_type="application/zip", filename=filename)


def _set_aside_current_keyfile() -> Path | None:
    """Copy the key file in use to the backups folder (newmoney.keys_<timestamp>.json) and return the copy.

    A full-export restore replaces the key file too: this copy, with the safety backup of the
    database, lets the user go back to the base and password used before the restore.
    """
    keyfile = keys.keyfile_path(database.DATA_DIR)
    if not keyfile.is_file():
        return None
    copy = database.BACKUPS_DIR / f"newmoney.keys_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json"
    shutil.copy2(keyfile, copy)
    return copy


@router.post("/export/restore", response_model=RestoreResult)
def restore_full_export_endpoint(
    background_tasks: BackgroundTasks, file: UploadFile = File(...), password: str = Form(...)
) -> dict:
    """Replace the data in use with a full export, then restart NovaCompte.

    password is the one in use when the export was made: it opens the archive's key file,
    which replaces the current one, so after the restart NovaCompte asks for that password.
    The archive is unpacked and checked in a work folder first (400 with the reason when it
    is not an export, the password is wrong or the base is damaged: nothing touched). Then a
    safety backup of the database and a copy of the key file go to the backups folder, the
    database is locked, and the files are put in place. Import files already present are kept.

    A plain function, run in a worker thread: it derives a key, copies files and waits for the
    running requests, which need the event loop to finish.
    """
    database.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="_restore_", dir=database.BACKUPS_DIR))
    archive_path = workdir / "export.zip"
    try:
        with open(archive_path, "wb") as handle:
            shutil.copyfileobj(file.file, handle)
        try:
            full_export.unpack_and_check(archive_path, password, workdir / "unpacked")
        except full_export.ArchiveError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        with exclusive_database_operation():
            # Closed only once the running requests ended: a connection they still hold would
            # outlive an earlier dispose and keep the database file open.
            engine = security_state.detach_engine()
            idle = database.wait_for_idle_sessions(RESTORE_WAIT_SECONDS)
            security_state.lock()
            if engine is not None:
                engine.dispose()
            if not idle:
                raise HTTPException(status_code=409, detail=RESTORE_BUSY_MESSAGE)
            refuse_if_held(database.DB_PATH)
            safety_backup = create_backup(database.DB_PATH, database.BACKUPS_DIR, "avant restauration export")
            _set_aside_current_keyfile()
            full_export.install_unpacked(workdir / "unpacked", database.DATA_ROOT)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return _restart_after_restore(background_tasks, file.filename or "export", safety_backup)


@router.post("/backups/restore-upload", response_model=RestoreResult)
def restore_backup_upload_endpoint(background_tasks: BackgroundTasks, file: UploadFile = File(...)) -> dict:
    """Restore an uploaded backup file, after the same checks and safety backup, then restart like a restore.

    A plain function like the full restore. The working copy gets a name of its own: the one
    sent by the browser may not be usable as a file name here.
    """
    if not file.filename or not _is_safe_backup_filename(file.filename):
        raise HTTPException(status_code=400, detail="Nom de fichier invalide")
    database.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix="_upload_tmp_", suffix=".db", dir=database.BACKUPS_DIR)
    temp_path = Path(name)
    try:
        with open(descriptor, "wb") as handle:
            shutil.copyfileobj(file.file, handle)
        try:
            safety_backup_path = _restore(temp_path)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        temp_path.unlink(missing_ok=True)
    return _restart_after_restore(background_tasks, file.filename, safety_backup_path)
