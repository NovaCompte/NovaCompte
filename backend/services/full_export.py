"""Full export: one zip file holding everything needed to get the user's data back.

The archive holds the encrypted database (every account, transaction, category, rule,
saved view, dashboard block and setting lives in it), the key file that wraps the database
key with the password, a manifest, and the import files the user chose to keep (the newest
ones, possibly none). Backups are left out: the archive is itself a backup.

Because the key file travels with the database, the archive opens with the password that
was in use when it was made, on any installation and in any folder: no recovery key needed.
The key file only holds the database key wrapped with that password, so shipping it next to
the database does not weaken the encryption.
"""

import errno
import json
import os
import shutil
import zipfile
import zlib
from datetime import datetime
from pathlib import Path, PurePosixPath

from backend.security import keys
from backend.security.sqlcipher import WrongKeyError, is_plaintext_sqlite
from backend.services.backup import validate_backup_schema
from backend.services.database_file import refuse_if_held
from backend.services.errors import NewerDatabaseError
from backend.version import get_version

FORMAT_NAME = "newmoney-export"
FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
DB_MEMBER = "data/newmoney.db"
KEYFILE_MEMBER = f"data/{keys.KEYFILE_NAME}"
IMPORTS_PREFIX = "imports/"
MAX_UNCOMPRESSED_BYTES = 4 * 1024**3
"""Refuse archives that would unpack to more than this: a guard against a crafted zip, far above real use."""

INVALID_ARCHIVE_MESSAGE = "Ce fichier n'est pas un export complet de NovaCompte"
NEWER_FORMAT_MESSAGE = "Cet export vient d'une version plus récente de NovaCompte : mettez NovaCompte à jour"
WRONG_PASSWORD_MESSAGE = "Mot de passe incorrect pour cet export (c'est celui utilisé au moment de l'export)"
DAMAGED_ARCHIVE_MESSAGE = "La base contenue dans cet export est illisible ou abîmée"
DISK_FULL_MESSAGE = "Espace disque insuffisant pour ouvrir cet export : libérez de la place puis réessayez"
_UNREADABLE_MEMBER_ERRORS = (zlib.error, EOFError, RuntimeError, NotImplementedError)
"""What zipfile raises, besides BadZipFile, for a member it cannot unpack (damaged, encrypted, unknown compression)."""


class ArchiveError(ValueError):
    """The file is not a usable full export; the message is in French, for the user."""


def list_import_files(imports_dir: Path | None) -> list[Path]:
    """Return the files of the imports folder (subfolders included), newest first.

    A missing folder gives an empty list. The order decides which files a "keep the N
    newest" choice takes.
    """
    if imports_dir is None or not imports_dir.is_dir():
        return []
    files = [path for path in imports_dir.rglob("*") if path.is_file()]
    return sorted(files, key=lambda path: (path.stat().st_mtime, path.name), reverse=True)


def export_filename(now: datetime | None = None) -> str:
    """Return the download name, NovaCompte-export-<YYYYMMDD_HHMMSS>.zip."""
    return f"NovaCompte-export-{(now or datetime.now()).strftime('%Y%m%d_%H%M%S')}.zip"


def build_archive(
    db_copy: Path, keyfile: Path, imports_dir: Path | None, imports_count: int, target: Path
) -> dict:
    """Write the full export to target and return its manifest.

    db_copy is a copy of the database taken for this export (never the live file, which may
    be written meanwhile); keyfile is the key file in use. imports_count is how many of the
    newest import files to include (0 for none, more than there are for all of them).
    The archive is written to a side file first and renamed, so target is never half written.
    """
    chosen = list_import_files(imports_dir)[: max(imports_count, 0)]
    import_names = [path.relative_to(imports_dir).as_posix() for path in chosen]
    manifest = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "app_version": get_version(),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "imports": import_names,
    }
    staging = target.with_name(target.name + ".part")
    try:
        with zipfile.ZipFile(staging, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.write(db_copy, DB_MEMBER)
            archive.write(keyfile, KEYFILE_MEMBER)
            for path, name in zip(chosen, import_names):
                archive.write(path, IMPORTS_PREFIX + name)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    return manifest


def _safe_member(name: str) -> bool:
    """Tell whether a member name stays inside the folder it is unpacked to (no absolute path, no '..')."""
    path = PurePosixPath(name)
    return bool(name) and "\\" not in name and not path.is_absolute() and ".." not in path.parts and ":" not in name


def read_manifest(archive_path: Path) -> dict:
    """Open archive_path and return its manifest after checking the archive is a usable full export.

    Raises ArchiveError when it is not a zip, has no valid manifest, comes from a newer
    format, lacks the database or the key file, holds an unsafe member name, or would
    unpack to more than MAX_UNCOMPRESSED_BYTES.
    """
    try:
        with zipfile.ZipFile(archive_path) as archive:
            infos = archive.infolist()
            names = {info.filename for info in infos}
            if MANIFEST_NAME not in names:
                raise ArchiveError(INVALID_ARCHIVE_MESSAGE)
            manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
    except (zipfile.BadZipFile, OSError, UnicodeDecodeError, ValueError, *_UNREADABLE_MEMBER_ERRORS) as exc:
        if isinstance(exc, ArchiveError):
            raise
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE) from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT_NAME:
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE)
    version = manifest.get("version")
    if not isinstance(version, int):
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE)
    if version > FORMAT_VERSION:
        raise ArchiveError(NEWER_FORMAT_MESSAGE)
    if DB_MEMBER not in names or KEYFILE_MEMBER not in names:
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE)
    if not all(_safe_member(name) for name in names):
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE)
    if sum(info.file_size for info in infos) > MAX_UNCOMPRESSED_BYTES:
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE)
    return manifest


def unpack_and_check(archive_path: Path, password: str, workdir: Path) -> bytes:
    """Unpack archive_path into workdir, check it opens with password, and return the database key.

    workdir receives data/newmoney.db, data/newmoney.keys.json and imports/... as in the
    archive. Raises ArchiveError (French message) when the archive is unusable, the password
    is wrong, or the database is not a NovaCompte database that the key opens and this
    version can read.
    """
    read_manifest(archive_path)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                destination = workdir.joinpath(*PurePosixPath(info.filename).parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, open(destination, "wb") as handle:
                    shutil.copyfileobj(source, handle)
    except OSError as exc:
        message = DISK_FULL_MESSAGE if exc.errno == errno.ENOSPC else INVALID_ARCHIVE_MESSAGE
        raise ArchiveError(message) from exc
    except zipfile.BadZipFile as exc:
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE) from exc
    except _UNREADABLE_MEMBER_ERRORS as exc:
        raise ArchiveError(DAMAGED_ARCHIVE_MESSAGE) from exc
    db_path = workdir / DB_MEMBER
    try:
        db_key = keys.read_db_key(workdir / KEYFILE_MEMBER, password)
    except keys.WrongPasswordError as exc:
        raise ArchiveError(WRONG_PASSWORD_MESSAGE) from exc
    except keys.KeyFileError as exc:
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE) from exc
    if is_plaintext_sqlite(db_path):
        raise ArchiveError(INVALID_ARCHIVE_MESSAGE)
    try:
        valid = validate_backup_schema(db_path, db_key)
    except WrongKeyError as exc:
        raise ArchiveError(DAMAGED_ARCHIVE_MESSAGE) from exc
    except NewerDatabaseError as exc:
        raise ArchiveError(exc.message) from exc
    except Exception as exc:  # SQLCipher reports a damaged file in several ways
        raise ArchiveError(DAMAGED_ARCHIVE_MESSAGE) from exc
    if not valid:
        raise ArchiveError(DAMAGED_ARCHIVE_MESSAGE)
    return db_key


def install_unpacked(workdir: Path, data_root: Path) -> list[str]:
    """Move the unpacked database and key file into data_root, add the import files; return the imports added.

    The database goes in first, then the key file: each with os.replace, so a file is either
    the old one or the new one. When the key file cannot be replaced (held by an antivirus or
    a sync client), the previous database is put back: a new database next to the old key file
    would open with no password at all. An import file whose name already exists in data_root/imports
    is kept as it is (same statement re-exported) and not listed. DatabaseHeld, with nothing touched,
    when another program holds the database open on a Mac.
    """
    data_dir = data_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    refuse_if_held(data_dir / "newmoney.db")
    for name in ("newmoney.db-wal", "newmoney.db-shm", "newmoney.db-journal"):
        (data_dir / name).unlink(missing_ok=True)  # stale side files of the old base must not meet the new one
    database_file = data_dir / "newmoney.db"
    previous = data_dir / "newmoney.db.previous"
    had_database = database_file.exists()
    try:
        if had_database:
            shutil.copyfile(database_file, previous)
        os.replace(workdir / DB_MEMBER, database_file)
        try:
            os.replace(workdir / KEYFILE_MEMBER, keys.keyfile_path(data_dir))
        except OSError:
            if had_database:
                os.replace(previous, database_file)
            else:
                database_file.unlink()
            raise
    finally:
        previous.unlink(missing_ok=True)
    added = []
    unpacked_imports = workdir / "imports"
    if unpacked_imports.is_dir():
        for source in sorted(path for path in unpacked_imports.rglob("*") if path.is_file()):
            relative = source.relative_to(unpacked_imports)
            destination = data_root / "imports" / relative
            if destination.exists():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), destination)
            added.append(relative.as_posix())
    return added
