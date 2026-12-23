"""Database backups: copies of the (encrypted) database file in the backups folder.

A backup is taken at startup, before each import commit and before a restore. A restore
accepts an encrypted backup (checked with the database key) or a plaintext one, which is
encrypted on the way in.
"""

import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from backend import database
from backend.security import sqlcipher
from backend.security.convert import ConversionError, encrypt_plain_database
from backend.security.sqlcipher import WrongKeyError, is_plaintext_sqlite
from backend.services.database_file import refuse_if_held

REQUIRED_TABLES = {"accounts", "transactions", "categories", "persons"}
WRONG_KEY_MESSAGE = "sauvegarde chiffrée avec une autre clé : utilisez la clé de secours de cette base"
INVALID_BACKUP_MESSAGE = "Fichier de sauvegarde invalide ou schema incompatible"
MIN_PAGE_SIZE = 512
"""Smallest SQLite page size; an encrypted database size is a multiple of it."""


MAX_LABEL_LENGTH = 60
"""Longest backup name kept, so the file name stays well under the Windows path limits."""
LABEL_SEPARATOR = "__"
"""Between the timestamp and the name in a file name: newmoney_<timestamp>__<name>.db."""
_FORBIDDEN_LABEL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_BACKUP_NAME = re.compile(r"^newmoney_(?P<stamp>.+?)(?:__(?P<label>.*))?\.db$")


class BackupNameTakenError(ValueError):
    """Another backup already has the name a rename asks for."""


def clean_label(label: str | None) -> str:
    """Return label made safe to be part of a file name ('' when nothing usable is left).

    The name lives in the file name (not in a side file) so it follows the file when it is
    downloaded and stored elsewhere. Characters Windows refuses in a file name are replaced
    by '-', runs of spaces collapse, '..' is shortened to '.' (the routes reject it as a path
    escape), a trailing dot or space is dropped (Windows strips it) and the length is capped.
    """
    cleaned = _FORBIDDEN_LABEL_CHARS.sub("-", label or "")
    cleaned = re.sub(r"\.{2,}", ".", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:MAX_LABEL_LENGTH].rstrip(". ")


def backup_label(filename: str) -> str | None:
    """Return the name carried by the backup file name, or None when it has none (or is not a backup name)."""
    match = _BACKUP_NAME.match(filename)
    return (match.group("label") or None) if match else None


def _backup_filename(stamp: str, label: str) -> str:
    """Build newmoney_<stamp>.db, or newmoney_<stamp>__<label>.db when label is not empty."""
    return f"newmoney_{stamp}{LABEL_SEPARATOR + label if label else ''}.db"


@contextmanager
def _commits_held_off(db_path: Path) -> Iterator[None]:
    """Keep every writer of the open database from touching db_path for the duration of the block.

    A large write moves changed pages into the database file before its commit: a copy taken
    then would mix old and new rows, without the journal that could undo them. A read
    transaction (SQLite's SHARED lock) forbids any write to the file; a writer only prepares
    its changes meanwhile, so a caller holding pending writes of its own is not blocked. It
    waits for a commit already writing. Nothing to hold when the application's engine is not
    on db_path (locked, or a Money import has the database out: no writer then). The
    connection is closed afterwards, not pooled: an open file cannot be replaced on Windows.
    """
    engine = database.engine
    if engine is None or Path(engine.url.database) != db_path:
        yield
        return
    connection = engine.connect()
    try:
        connection.exec_driver_sql("BEGIN")
        connection.exec_driver_sql("SELECT count(*) FROM sqlite_master").fetchone()
        yield
    finally:
        connection.invalidate()
        connection.close()


def create_backup(db_path: Path, backups_dir: Path, label: str | None = None) -> Path:
    """Copy the database to backups_dir/newmoney_<YYYYMMDD_HHMMSS_microseconds>[__<label>].db and return that path.

    label is cleaned with clean_label; the timestamp stays first, so files sort by date and
    two backups never share a name even when they share a label. The file is dated when the
    backup is taken, not when the database was last written: the list and the cleanup sort by
    that date. It is written under a side name first, so a full disk leaves no truncated backup.
    """
    backups_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = backups_dir / _backup_filename(timestamp, clean_label(label))
    staging_path = backup_path.with_name(backup_path.name + ".part")
    try:
        with _commits_held_off(db_path):
            shutil.copyfile(db_path, staging_path)
        os.replace(staging_path, backup_path)
    finally:
        staging_path.unlink(missing_ok=True)
    return backup_path


def rename_backup(backups_dir: Path, filename: str, label: str | None) -> Path:
    """Change the name of the backup filename (its timestamp is kept) and return its new path.

    An empty label removes the name. Raises FileNotFoundError when the backup does not exist,
    ValueError when filename is not a newmoney_*.db name, BackupNameTakenError (a ValueError) when
    another file already has the target name. Renaming to the name it already has is a no-op.
    """
    match = _BACKUP_NAME.match(filename)
    if not match:
        raise ValueError("Nom de sauvegarde invalide")
    source_path = backups_dir / filename
    if not source_path.is_file():
        raise FileNotFoundError(filename)
    target_path = backups_dir / _backup_filename(match.group("stamp"), clean_label(label))
    if target_path == source_path:
        return source_path
    if target_path.exists():
        raise BackupNameTakenError("Une sauvegarde porte déjà ce nom")
    source_path.rename(target_path)
    return target_path


def _has_required_tables(table_names: set[str]) -> bool:
    """Tell whether table_names include every table a NovaCompte database holds."""
    return REQUIRED_TABLES.issubset(table_names)


def validate_backup_schema(path: Path, key: bytes) -> bool:
    """Tell whether path is a NovaCompte database: plaintext, or encrypted with key.

    A plaintext file is opened read-only with stdlib sqlite3. Any other file is opened
    through SQLCipher with key. Raises WrongKeyError when an encrypted file cannot be
    opened with key, and NewerDatabaseError when a newer NovaCompte wrote it (only once the
    tables are recognised: another program's file may carry any number). A file that cannot
    be an encrypted database at all (empty, or a size that is not a multiple of the smallest
    page size) returns False rather than raising.
    """
    if is_plaintext_sqlite(path):
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        try:
            connection = sqlite3.connect(uri, uri=True)
            try:
                cursor = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
                valid = _has_required_tables({row[0] for row in cursor.fetchall()})
                if valid:
                    database.check_schema_version(connection)
            finally:
                connection.close()
        except sqlite3.DatabaseError:
            return False
        return valid
    if path.stat().st_size == 0 or path.stat().st_size % MIN_PAGE_SIZE != 0:
        return False
    connection = sqlcipher.connect(path, key)
    try:
        table_names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        valid = _has_required_tables(table_names)
        if valid:
            database.check_schema_version(connection)
    finally:
        connection.close()
    return valid


def restore_from_file(source_path: Path, db_path: Path, backups_dir: Path, key: bytes) -> Path:
    """Replace the database with source_path, after backing up the current one.

    A plaintext source is encrypted with key into a side file that then replaces the
    database; an encrypted source must open with key and is copied. Raises ValueError when
    the file is not a valid NovaCompte database (with WRONG_KEY_MESSAGE when it is encrypted
    with another key) or cannot be converted, NewerDatabaseError when a newer NovaCompte wrote
    it, DatabaseHeld when another program holds the database open (on a Mac, where the system would
    not refuse by itself): nothing is touched then. Returns the path of the safety backup.
    """
    try:
        valid = validate_backup_schema(source_path, key)
    except WrongKeyError as exc:
        raise ValueError(WRONG_KEY_MESSAGE) from exc
    if not valid:
        raise ValueError(INVALID_BACKUP_MESSAGE)
    refuse_if_held(db_path)
    safety_backup_path = create_backup(db_path, backups_dir)
    staging_path = db_path.with_name(db_path.name + ".restore")
    try:
        if is_plaintext_sqlite(source_path):
            encrypt_plain_database(source_path, staging_path, key)
        else:
            shutil.copy2(source_path, staging_path)
        os.replace(staging_path, db_path)
    except ConversionError as exc:
        raise ValueError(f"Conversion de la sauvegarde impossible : {exc}") from exc
    finally:
        staging_path.unlink(missing_ok=True)
    return safety_backup_path


def automatic_backups(backups_dir: Path) -> list[Path]:
    """Return the automatic backups of backups_dir (newmoney_<timestamp>.db, no name), newest first.

    A named backup (newmoney_<timestamp>__<name>.db) was named by the user or by an action that
    wanted it kept (export, category merge, restore): it is never counted here, so never pruned.
    Sorted like the list of Options (GET /backups): file date, then name, so "the newest" are the
    ones the user sees on top. The date is normally the timestamp of the name, unless the file
    was copied back into the folder.
    """
    if not backups_dir.is_dir():
        return []
    files = [
        path
        for path in backups_dir.glob("newmoney_*.db")
        if path.is_file() and _BACKUP_NAME.match(path.name) and backup_label(path.name) is None
    ]
    return sorted(files, key=lambda path: (path.stat().st_mtime, path.name), reverse=True)


def prune_automatic_backups(backups_dir: Path, keep: int, dry_run: bool = False) -> dict:
    """Delete the automatic backups beyond the `keep` newest and return what was (or would be) removed.

    keep must be at least 1, so the latest automatic backup always survives. With dry_run the
    files are only counted. Returns {"kept": int, "deleted": [file names], "deleted_bytes": int}.
    A file that cannot be removed (open elsewhere) is skipped and left out of "deleted".
    """
    if keep < 1:
        raise ValueError("Il faut garder au moins une sauvegarde automatique")
    candidates = automatic_backups(backups_dir)
    old = candidates[keep:]
    deleted: list[str] = []
    deleted_bytes = 0
    for path in old:
        size = path.stat().st_size
        if not dry_run:
            try:
                path.unlink()
            except OSError:
                continue
        deleted.append(path.name)
        deleted_bytes += size
    return {"kept": len(candidates) - len(old), "deleted": deleted, "deleted_bytes": deleted_bytes}
