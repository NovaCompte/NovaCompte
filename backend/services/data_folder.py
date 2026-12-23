"""Data folder: preparation, the move of the code folder's data into it, and the move from Options.

Before version 2.1 the data lived in the code folder (data/, backups/, imports/ next to
backend/). The first launch of 2.1 offers to move them into the chosen folder. The move is a
copy into a staging folder, a check of every copy (same size, same SHA-256), the rename of
the copies into place, the saving of the setting, and only then the deletion of the
originals: when anything goes wrong before that, nothing is deleted and the copies are removed.

Changing the folder later, from Options, runs the same copy (move_root) but keeps the
originals; the old folder is deleted only on request (delete_old_folder), and only when it
holds nothing but what was copied.
"""

import gc
import hashlib
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Callable

from backend.security.convert import list_plaintext_backups
from backend.security.keys import KEYFILE_NAME
from backend.services import import_archive

logger = logging.getLogger(__name__)

DB_FILENAME = "newmoney.db"
FOLDER_LAYOUT = ("data", "backups", "imports", "logs")
"""Sub-folders of a data folder."""
LEGACY_TREES = ("data", "backups", "imports")
"""Folders of the code folder that are moved into the chosen data folder."""
DB_RELATIVE = f"data/{DB_FILENAME}"
KEYFILE_RELATIVE = f"data/{KEYFILE_NAME}"
LIVE_FILES = (DB_RELATIVE, KEYFILE_RELATIVE)
"""Files that the running application keeps writing: the copy left in an old folder is allowed to differ."""
LOGS_FOLDER = "logs"
STAGING_NAME = ".newmoney-move"
"""Folder inside the chosen folder where the copies are made and checked before being renamed into place."""
NETWORK_MESSAGE = (
    "Une base sur un partage réseau peut s'abîmer si la connexion coupe pendant une écriture. "
    "Préférez un disque de cet ordinateur et mettez vos sauvegardes sur le réseau."
)
MONEY_EXTRACT_FOLDER = "data/mny_extract"
"""Where tools/mny/extract.ps1 writes a Money extraction (JSON Lines, in clear)."""
IMPORT_CACHE_FOLDER = "data/import_cache"
"""Uploads waiting for their commit; the .json next to each is NovaCompte's own note about it."""
MONEY_WORK_PREFIX = "money-"
"""Folders of imports/ where a Money import unpacks its .nmx (normally removed once the import ends)."""
IN_USE_MESSAGE = "Fermez l'ancien NovaCompte avant de déplacer vos données."
_IN_USE_ATTEMPTS = 3
_IN_USE_DELAY_SECONDS = 0.2
_DIGEST_CHUNK = 1024 * 1024


class MigrationError(Exception):
    """The move of the data failed; nothing was deleted. The message is French, for the user."""


class OldFolderError(Exception):
    """The old data folder could not be deleted. The message is French, for the user."""


class OldFolderNotDeletable(OldFolderError):
    """The old data folder holds something that is not a copy in the new folder; nothing was deleted."""


class FolderNotDeletable(Exception):
    """A listed account folder holds something that is not NovaCompte's own; nothing was deleted. French message."""


class FolderDeleteError(Exception):
    """A listed account folder was only partly deleted (a file is held open). French message, for the user."""


def legacy_root() -> Path:
    """Return the code folder (the repository or the installation folder)."""
    return Path(__file__).resolve().parent.parent.parent


def has_database(folder: Path) -> bool:
    """Tell whether folder holds a NovaCompte database: a non-empty data/newmoney.db."""
    path = folder / "data" / DB_FILENAME
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def has_legacy_data() -> bool:
    """Tell whether the code folder still holds a database to move (a non-empty data/newmoney.db)."""
    return has_database(legacy_root())


def is_inside(path: Path, folder: Path) -> bool:
    """Tell whether path is folder or lies under it (case-insensitive on Windows, no disk access)."""
    candidate = Path(os.path.normcase(os.path.abspath(path)))
    container = Path(os.path.normcase(os.path.abspath(folder)))
    return candidate == container or container in candidate.parents


def same_folder(first: Path, second: Path) -> bool:
    """Tell whether first and second name the same folder (case-insensitive on Windows, no disk access)."""
    return is_inside(first, second) and is_inside(second, first)


def prepare_folder(path: Path) -> None:
    """Create the data, backups, imports and logs folders of path and check that it is writable.

    The check writes a witness file at the top of path, then deletes it. Raises ValueError
    with a French message when a folder cannot be created or the witness cannot be written.
    """
    try:
        for name in FOLDER_LAYOUT:
            (path / name).mkdir(parents=True, exist_ok=True)
        witness = path / f".newmoney-write-test-{uuid.uuid4().hex}"
        witness.write_bytes(b"")
        witness.unlink()
    except OSError as exc:
        raise ValueError(
            f"Impossible d'utiliser ce dossier : {path}. Vérifiez qu'il est accessible en écriture, "
            "ou choisissez-en un autre."
        ) from exc


def _legacy_files(source: Path) -> list[Path]:
    """Return every file under the data, backups and imports folders of source, relative to source, sorted."""
    files = []
    for name in LEGACY_TREES:
        tree = source / name
        if tree.is_dir():
            files.extend(path.relative_to(source) for path in tree.rglob("*") if path.is_file())
    return sorted(files, key=lambda path: path.as_posix())


def _file_digest(path: Path) -> str:
    """Return the SHA-256 of the content of path, in hexadecimal."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_DIGEST_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _same_file(original: Path, copy: Path) -> bool:
    """Tell whether copy has the size and the SHA-256 of original."""
    return original.stat().st_size == copy.stat().st_size and _file_digest(original) == _file_digest(copy)


def _is_original_itself(original: Path, destination: Path) -> bool:
    """Tell whether destination is the very file original (same file on disk, e.g. through a junction)."""
    try:
        return os.path.samefile(original, destination)
    except OSError:
        return False


def _create_parents(folder: Path, created: list[Path]) -> None:
    """Create folder and its missing parents, appending each folder created to created (outermost first)."""
    missing = []
    current = folder
    while not current.exists():
        missing.append(current)
        current = current.parent
    for path in reversed(missing):
        path.mkdir()
        created.append(path)


def _remove_copies(files: list[Path], folders: list[Path]) -> None:
    """Delete the copied files, then the folders created for them (innermost first); errors are logged."""
    for path in files:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Removing the copy %s failed", path)
    for path in reversed(folders):
        try:
            path.rmdir()
        except OSError:
            logger.exception("Removing the folder %s failed", path)


def _remove_originals(source: Path, files: list[Path]) -> set[str]:
    """Delete the moved files from source, then the folders of source they leave empty.

    Every copy is verified and in place by then, so a file that cannot be deleted only stays
    behind: it is logged and the move goes on. Returns the files left behind (relative POSIX paths).
    """
    left_behind = set()
    for relative in files:
        try:
            (source / relative).unlink()
        except OSError:
            logger.warning("The moved file %s could not be deleted from %s", relative.as_posix(), source)
            left_behind.add(relative.as_posix())
    for name in LEGACY_TREES:
        tree = source / name
        if not tree.is_dir():
            continue
        folders = sorted((path for path in tree.rglob("*") if path.is_dir()), key=lambda path: len(path.parts))
        for folder in [*reversed(folders), tree]:
            try:
                folder.rmdir()
            except OSError:
                pass  # not empty: something that was not moved stays there
    return left_behind


def remaining_legacy_files() -> list[str]:
    """Return the files still in data/, backups/ and imports/ of the code folder (relative POSIX paths)."""
    return [relative.as_posix() for relative in _legacy_files(legacy_root())]


def _files_to_copy(source: Path, target: Path, files: list[Path]) -> list[Path]:
    """Return the files of source that target does not hold yet; raise MigrationError for a different file in the way.

    A file of target identical to its original (same size and SHA-256) was put there by an
    interrupted move: it is kept and not copied again. Any other file at a destination stops
    the move before anything is copied (nothing is ever overwritten). A destination that is
    the original itself (a junction or a link makes the two folders share files) is no copy
    at all: it stops the move too.
    """
    to_copy = []
    for relative in files:
        destination = target / relative
        if not destination.exists():
            to_copy.append(relative)
        elif _is_original_itself(source / relative, destination):
            raise MigrationError(
                f"Le fichier {relative.as_posix()} de {target} est le fichier d'origine lui-même (lien ou jonction) : "
                "rien n'a été déplacé. Choisissez un autre dossier."
            )
        elif not (destination.is_file() and _same_file(source / relative, destination)):
            raise MigrationError(
                f"Le fichier {relative.as_posix()} existe déjà dans {target} : rien n'a été déplacé. "
                "Choisissez un autre dossier."
            )
    return to_copy


def _copy_verified(source: Path, staging: Path, files: list[Path]) -> None:
    """Copy files from source into staging, then check every copy; raise MigrationError on a difference."""
    for relative in files:
        copy = staging / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, copy)
    for relative in files:
        if not _same_file(source / relative, staging / relative):
            raise MigrationError(f"La copie de {relative.as_posix()} ne correspond pas à l'original")


def _discard_staging(staging: Path) -> None:
    """Delete the staging folder, left over by an interrupted move when it exists (only copies are in it)."""
    if staging.exists():
        logger.warning("Removing the copies left by an interrupted move: %s", staging)
        shutil.rmtree(staging)


def _open_exclusively(path: Path) -> bool:
    """Try to open path for reading with no sharing at all; return whether it worked (the handle is closed at once).

    On Windows a CreateFileW call with a share mode of 0 fails with a sharing violation while
    any other handle on the file is open, whatever its own share mode. Nothing is renamed or
    written, so a crash during the check cannot affect the file. Elsewhere (tests on another
    system) the check falls back to a plain open, which always succeeds.
    """
    if os.name != "nt":
        with open(path, "rb"):
            return True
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
        return False
    kernel32.CloseHandle(handle)
    return True


def _check_not_in_use(database_file: Path) -> None:
    """Raise MigrationError when another program holds database_file open (an older NovaCompte still running).

    The database is opened with no sharing (see _open_exclusively): that fails while another
    handle is open. The file is never renamed, so a crash or a power cut during the check leaves
    it untouched. A few attempts run, with the garbage collector in between: a database
    connection handed back after its engine was disposed only closes its file once collected. A
    database that does not exist is no concern.
    """
    if not database_file.is_file():
        return
    for attempt in range(_IN_USE_ATTEMPTS):
        if _open_exclusively(database_file):
            return
        if attempt + 1 < _IN_USE_ATTEMPTS:
            gc.collect()
            time.sleep(_IN_USE_DELAY_SECONDS)
    raise MigrationError(
        f"La base {database_file} est ouverte par un autre programme : rien n'a été déplacé. {IN_USE_MESSAGE}"
    )


def _copy_into(source: Path, target: Path, after_copy: Callable[[], None] | None) -> list[Path]:
    """Copy data/, backups/ and imports/ of source into target, checked; return the files copied (relative paths).

    The files are copied into a staging folder inside target (STAGING_NAME) and checked there
    (size and SHA-256). Only then are they renamed into place, the database last, so an
    interruption never leaves an incomplete database where has_database would accept it; a
    later attempt discards the staging folder and keeps the files already in place when they
    are identical to their originals. after_copy runs once every copy is in place. The
    originals are never touched here.
    Raises MigrationError, with the copies of this attempt removed, when target already holds a
    database or a different file at a destination, when another program holds the database of
    source open (see _check_not_in_use), when either folder cannot be read, or when a copy, a
    check, a rename or after_copy fails.
    """
    try:
        if (target / "data" / DB_FILENAME).exists():
            raise MigrationError(f"Ce dossier contient déjà une base NovaCompte : {target}. Rien n'a été déplacé.")
        _check_not_in_use(source / DB_RELATIVE)
        files = _legacy_files(source)
        to_copy = _files_to_copy(source, target, files)
    except OSError as exc:
        logger.error("Reading the data to move from %s to %s failed: %s", source, target, exc)
        raise MigrationError(
            f"Lecture impossible dans {source} ou dans {target} : rien n'a été déplacé ni supprimé. "
            "Vérifiez le disque, puis réessayez."
        ) from exc
    staging = target / STAGING_NAME
    placed: list[Path] = []
    created_folders: list[Path] = []
    try:
        _discard_staging(staging)
        _copy_verified(source, staging, to_copy)
        for relative in sorted(to_copy, key=lambda path: path.as_posix() == DB_RELATIVE):  # the database last
            destination = target / relative
            _create_parents(destination.parent, created_folders)
            (staging / relative).rename(destination)
            placed.append(destination)
        if after_copy is not None:
            after_copy()
    except Exception as exc:
        logger.error("Moving the data of %s to %s failed: %s", source, target, exc)
        _remove_copies(placed, created_folders)
        shutil.rmtree(staging, ignore_errors=True)
        raise MigrationError(
            f"Le déplacement de vos données a échoué : rien n'a été supprimé, elles sont toujours dans {source}. "
            "Réessayez ou choisissez un autre dossier."
        ) from exc
    shutil.rmtree(staging, ignore_errors=True)
    return files


def migrate_legacy(target: Path, before_delete: Callable[[], None] | None = None) -> list[str]:
    """Move data/, backups/ and imports/ of the code folder into target; return the moved files.

    The returned names are relative POSIX paths ("data/newmoney.db"); a file whose original
    could not be deleted is left out (it stays in the code folder, see remaining_legacy_files).
    The copy is the checked one of _copy_into. before_delete (saving the setting) runs next,
    and only after it succeeded are the originals deleted.
    Raises MigrationError, with nothing deleted and the copies of this attempt removed, when
    the copy fails (see _copy_into) or before_delete does.
    """
    source = legacy_root()
    files = _copy_into(source, target, before_delete)
    left_behind = _remove_originals(source, files)
    logger.info("Moved %d files from %s to %s", len(files) - len(left_behind), source, target)
    return [relative.as_posix() for relative in files if relative.as_posix() not in left_behind]


def move_root(source: Path, target: Path, after_copy: Callable[[], None] | None = None) -> list[str]:
    """Copy data/, backups/ and imports/ of the data folder source into target; the originals are kept.

    Used to change the data folder from Options: the old folder is only deleted on request
    (delete_old_folder). The copy is the checked one of _copy_into; after_copy (saving the
    setting) runs once every copy is in place, and its failure removes the copies. Returns the
    files copied (relative POSIX paths).
    Raises MigrationError when target and source lie one inside the other, when target already
    holds a database, or when the copy fails.
    """
    if is_inside(target, source) or is_inside(source, target):
        raise MigrationError(
            f"Les dossiers {source} et {target} sont l'un dans l'autre : rien n'a été déplacé. "
            "Choisissez un dossier séparé."
        )
    files = _copy_into(source, target, after_copy)
    logger.info("Copied %d files from %s to %s", len(files), source, target)
    return [relative.as_posix() for relative in files]


def _files_under(folder: Path) -> list[Path]:
    """Return every file under folder (none when it does not exist)."""
    return [path for path in folder.rglob("*") if path.is_file()] if folder.is_dir() else []


def plaintext_notice(root: Path) -> str | None:
    """Return the French notice that lists, by kind, the files in clear of the data folder root; None when there is none.

    The database and its backups are encrypted, but a data folder can also hold, in clear: a
    Money extraction (data/mny_extract, and the leftovers of a Money import in imports/money-*),
    the bank statements imported (data/import_cache and imports) and plaintext backups (made
    before the 2.0 conversion). The encrypted copies of the statements (import_archive) do not
    count. Nothing is deleted here: the user decides, once the base is checked.
    """
    try:
        return _plaintext_kinds_notice(root)
    except OSError:
        logger.warning("Looking for files in clear in %s failed", root, exc_info=True)
        return None  # a mere warning: it must not turn a finished move into an error


def _plaintext_kinds_notice(root: Path) -> str | None:
    """Do the reading of plaintext_notice; OSError when a folder cannot be read."""
    imports = root / "imports"
    money_work = [path for path in imports.glob(f"{MONEY_WORK_PREFIX}*") if path.is_dir()] if imports.is_dir() else []
    money_files = _files_under(root / MONEY_EXTRACT_FOLDER) + [file for folder in money_work for file in _files_under(folder)]
    statements = [path for path in _files_under(root / IMPORT_CACHE_FOLDER) if path.suffix.lower() != ".json"]
    statements += [
        path
        for path in _files_under(imports)
        if not any(folder in path.parents for folder in money_work) and not import_archive.is_encrypted(path)
    ]
    plain_backups = list_plaintext_backups(root / "backups")
    kinds = []
    if money_files:
        kinds.append(f"{len(money_files)} fichier(s) d'extraction Money (data\\mny_extract et imports\\money-*)")
    if statements:
        kinds.append(f"{len(statements)} relevé(s) bancaire(s) importé(s) (data\\import_cache et imports)")
    if plain_backups:
        kinds.append(f"{len(plain_backups)} sauvegarde(s) en clair (backups)")
    if not kinds:
        return None
    return (
        f"Ces fichiers de {root} ne sont pas chiffrés : {', '.join(kinds)}. "
        "Ils contiennent vos données en clair : vous pouvez les supprimer une fois votre base vérifiée."
    )


def _is_link(path: str) -> bool:
    """Tell whether path is a symbolic link or a junction (never followed when deleting a folder)."""
    return os.path.islink(path) or os.path.isjunction(path)


def folders_overlap(first: Path, second: Path) -> bool:
    """Tell whether first and second are the same folder on disk or one lies inside the other, once resolved.

    The text of the paths is not enough: a junction, a subst drive, a mapped drive or a short
    8.3 name can make two different paths reach the same files. A path that cannot be read
    counts as overlapping (nothing is deleted on a doubt).
    """
    try:
        if os.path.samefile(first, second):
            return True
        return is_inside(first.resolve(), second.resolve()) or is_inside(second.resolve(), first.resolve())
    except OSError:
        return True


def _old_listing_failed(error: OSError) -> None:
    """Raise OldFolderNotDeletable for a folder that cannot be listed (os.walk would report it as empty)."""
    raise OldFolderNotDeletable(
        f"Le contenu de {error.filename} n'a pas pu être lu ({error.strerror}) : rien n'a été supprimé."
    ) from error


def old_folder_problems(old: Path, new: Path) -> list[str]:
    """List what stops the deletion of the old data folder old, as relative POSIX paths; empty when it is safe.

    old may hold only what move_root copied into new: every file of its data, backups and
    imports folders must exist in new with the same size and SHA-256, except the database
    and the key file (LIVE_FILES), which the application keeps writing and only have to exist
    in new. The logs folder is not data and may go. Any other file, and any link or junction,
    is listed, as is a file that is missing or different in new, and a file that is the very
    file of old reached through new (a junction in new): it is no copy at all.
    """
    problems = []
    if _is_link(str(old)):
        return [f"{old} (lien ou jonction)"]
    for folder, folder_names, file_names in os.walk(old, followlinks=False, onerror=_old_listing_failed):
        here = Path(folder).relative_to(old)
        for name in list(folder_names):
            if _is_link(os.path.join(folder, name)):
                problems.append(f"{(here / name).as_posix()} (lien ou jonction)")
                folder_names.remove(name)
        for name in file_names:
            relative = here / name
            if _is_link(os.path.join(folder, name)):
                problems.append(f"{relative.as_posix()} (lien ou jonction)")
            elif relative.parts[0] == LOGS_FOLDER:
                continue
            elif relative.parts[0] not in LEGACY_TREES:
                problems.append(relative.as_posix())
            elif not (new / relative).is_file():
                problems.append(relative.as_posix())
            elif _is_original_itself(old / relative, new / relative):
                problems.append(f"{relative.as_posix()} (même fichier dans les deux dossiers)")
            elif relative.as_posix() not in LIVE_FILES and not _same_file(old / relative, new / relative):
                problems.append(relative.as_posix())
    return sorted(problems)


def delete_old_folder(old: Path, new: Path) -> None:
    """Delete the old data folder old after a move to new, only when it holds nothing but what was copied.

    The check of old_folder_problems is made again here, right before deleting: nothing is
    deleted when it lists anything (OldFolderNotDeletable), nor when old and new are the same
    folder on disk or nested once resolved (folders_overlap). The tree is listed first and a
    link or junction met on the way refuses everything: none is ever followed. Files are then
    deleted, then the folders from the inside out; what cannot be deleted (a file held open by
    another program) is listed by OldFolderError, the rest being deleted anyway. A folder that
    does not exist is already gone: no-op.
    """
    if not old.exists() and not os.path.islink(old):
        return
    if folders_overlap(old, new):
        raise OldFolderNotDeletable(
            f"L'ancien dossier {old} et le dossier actuel {new} sont le même dossier sur le disque, "
            "ou l'un est dans l'autre : rien n'a été supprimé."
        )
    problems = old_folder_problems(old, new)
    if problems:
        shown = ", ".join(problems[:10]) + (f" et {len(problems) - 10} autre(s)" if len(problems) > 10 else "")
        raise OldFolderNotDeletable(
            f"L'ancien dossier {old} contient autre chose que ce qui a été copié : {shown}. "
            "Rien n'a été supprimé. Une sauvegarde absente du nouveau dossier peut venir de la rotation normale "
            "des sauvegardes : après vérification, vous pouvez supprimer l'ancien dossier vous-même."
        )
    files, folders = [], []
    for folder, folder_names, file_names in os.walk(old, followlinks=False, onerror=_old_listing_failed):
        if any(_is_link(os.path.join(folder, name)) for name in [*folder_names, *file_names]):
            raise OldFolderNotDeletable(f"L'ancien dossier {old} contient un lien ou une jonction : rien n'a été supprimé.")
        folders.append(Path(folder))
        files.extend(Path(folder) / name for name in file_names)
    stuck = []
    for path in files:
        try:
            path.unlink()
        except OSError:
            logger.warning("The file %s of the old data folder could not be deleted", path)
            stuck.append(path.relative_to(old).as_posix())
    for folder in reversed(folders):
        try:
            folder.rmdir()
        except OSError:
            if not stuck:
                logger.warning("The folder %s of the old data folder could not be deleted", folder)
                stuck.append(f"{folder.relative_to(old).as_posix()}/")
    if not stuck and os.path.lexists(old):  # never claim success while the folder is still there
        stuck.append("le dossier lui-même")
    if stuck:
        raise OldFolderError(
            f"Ces éléments de l'ancien dossier {old} n'ont pas pu être supprimés : {', '.join(sorted(stuck))}. "
            "Fermez les programmes qui les utilisent et réessayez."
        )
    logger.info("Deleted the old data folder %s", old)


def _count_files(folder: Path) -> int:
    """Count the files under folder, sub-folders included, links not followed (0 when it does not exist)."""
    return sum(len(file_names) for _, _, file_names in os.walk(folder, followlinks=False))


def folder_contents(folder: Path) -> dict[str, int | bool]:
    """Describe what deleting the account folder would destroy, for the confirmation shown to the user.

    Returns whether it holds a database and a key file, and the number of files (sub-folders
    included) in its backups, imports and logs folders.
    """
    return {
        "database": has_database(folder),
        "keyfile": (folder / KEYFILE_RELATIVE).is_file(),
        "backups": _count_files(folder / "backups"),
        "imports": _count_files(folder / "imports"),
        "logs": _count_files(folder / LOGS_FOLDER),
    }


def _is_foreign_root_entry(name: str, is_folder: bool) -> bool:
    """Tell whether an entry of an account folder's root is not NovaCompte's own.

    Only the folders of FOLDER_LAYOUT and the staging folder of a move belong there: a file,
    even one named like a layout folder, is foreign. Shared by the listing and the deletion walk.
    """
    return not is_folder or name not in (*FOLDER_LAYOUT, STAGING_NAME)


def _listing_failed(error: OSError) -> None:
    """Raise FolderNotDeletable for a folder that cannot be listed (os.walk would swallow it and report an empty tree)."""
    raise FolderNotDeletable(
        f"Le contenu de {error.filename} n'a pas pu être lu ({error.strerror}) : rien n'a été supprimé."
    ) from error


def foreign_entries(folder: Path) -> list[str]:
    """List what in folder is not NovaCompte's own, as sorted relative POSIX paths; empty when nothing is foreign.

    Foreign: any entry of the root other than the folders of FOLDER_LAYOUT and the staging
    folder of a move (a file bearing one of these names counts as foreign), and any link or
    junction at any level, suffixed " (lien ou jonction)" (none is followed). A root that is
    itself a link is listed by its full path. A folder that does not exist has no entry.
    """
    if _is_link(str(folder)):
        return [f"{folder} (lien ou jonction)"]
    if not folder.is_dir():
        return []
    found = []
    for current, folder_names, file_names in os.walk(folder, followlinks=False, onerror=_listing_failed):
        here = Path(current).relative_to(folder)
        for name in list(folder_names):
            if _is_link(os.path.join(current, name)):
                found.append(f"{(here / name).as_posix()} (lien ou jonction)")
                folder_names.remove(name)  # never walk into a link
            elif not here.parts and _is_foreign_root_entry(name, True):
                found.append(name)
                folder_names.remove(name)  # a foreign folder is listed as one entry, not walked
        for name in file_names:
            if _is_link(os.path.join(current, name)):
                found.append(f"{(here / name).as_posix()} (lien ou jonction)")
            elif not here.parts and _is_foreign_root_entry(name, False):
                found.append(name)  # a file at the root, even one named like a layout folder
    return sorted(found)


def release_log_files(folder: Path) -> None:
    """Detach and close every file handler of the root logger whose log file lies under folder.

    Windows refuses to delete a file that a handler holds open, so the log of an account
    folder must be released before the folder is deleted. Handlers elsewhere are left alone.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        filename = getattr(handler, "baseFilename", None)
        if filename and is_inside(Path(filename), folder):
            root.removeHandler(handler)
            handler.close()


def delete_folder_forever(folder: Path, others: list[Path]) -> None:
    """Delete the account folder for good, only when it holds nothing but NovaCompte files.

    Nothing is deleted (FolderNotDeletable) when folder is the same folder on disk as one of
    others, or nested with one (folders_overlap), nor when foreign_entries lists anything:
    a folder the user chose may also hold their own files, which are never touched. The
    tree is listed first and a link or junction met on the way refuses everything, then
    files are deleted, the database first, then the folders from the inside out, the root
    last. A database that cannot be deleted (still held by a request) refuses everything
    (FolderNotDeletable): deleting the key file and the backups first would leave a base that
    can no longer be opened nor restored. Any other file that cannot be deleted is listed by
    FolderDeleteError, the rest being deleted anyway; the message says the folder stays in the
    list, since a retry may be impossible once the key file is gone. A folder that does not
    exist is already gone: no-op. delete_old_folder is deliberately not reused: it has its own
    rules (what was copied) and stays as it is.
    """
    if not folder.exists() and not os.path.islink(folder):
        return
    for other in others:
        if folders_overlap(folder, other):
            raise FolderNotDeletable(
                f"Le dossier {folder} est le même dossier que {other} sur le disque, ou l'un est dans l'autre : "
                "rien n'a été supprimé."
            )
    if not _is_link(str(folder)) and not folder.is_dir():
        raise FolderNotDeletable(f"{folder} n'est pas un dossier : rien n'a été supprimé.")
    foreign = foreign_entries(folder)
    if foreign:
        shown = ", ".join(foreign[:10]) + (f" et {len(foreign) - 10} autre(s)" if len(foreign) > 10 else "")
        raise FolderNotDeletable(
            f"Le dossier {folder} contient autre chose que des fichiers NovaCompte : {shown}. "
            "Rien n'a été supprimé. Déplacez ou supprimez ces éléments vous-même, ou retirez simplement le dossier de la liste."
        )
    files, folders = [], []
    for current, folder_names, file_names in os.walk(folder, followlinks=False, onerror=_listing_failed):
        if any(_is_link(os.path.join(current, name)) for name in [*folder_names, *file_names]):
            raise FolderNotDeletable(f"Le dossier {folder} contient un lien ou une jonction : rien n'a été supprimé.")
        if Path(current) == folder and (
            any(_is_foreign_root_entry(name, True) for name in folder_names)
            or any(_is_foreign_root_entry(name, False) for name in file_names)
        ):  # something appeared at the root since foreign_entries ran: check again before unlinking anything
            raise FolderNotDeletable(f"Le dossier {folder} a changé pendant la vérification : rien n'a été supprimé.")
        folders.append(Path(current))
        files.extend(Path(current) / name for name in file_names)
    database_file = folder / DB_RELATIVE
    if database_file in files:
        try:
            database_file.unlink()
        except OSError:
            logger.warning("The database %s of the account folder could not be deleted", database_file)
            raise FolderNotDeletable(
                f"La base {database_file} est encore utilisée par NovaCompte ou un autre programme : "
                "rien n'a été supprimé."
            )
        files.remove(database_file)
    stuck = []
    for path in files:
        try:
            path.unlink()
        except OSError:
            logger.warning("The file %s of the account folder could not be deleted", path)
            stuck.append(path.relative_to(folder).as_posix())
    for path in reversed(folders):
        try:
            path.rmdir()
        except OSError:
            if not stuck:
                logger.warning("The folder %s of the account folder could not be deleted", path)
                stuck.append(f"{path.relative_to(folder).as_posix()}/")
    if not stuck and os.path.lexists(folder):  # never claim success while the folder is still there
        stuck.append("le dossier lui-même")
    if stuck:
        raise FolderDeleteError(
            f"Suppression incomplète : ces éléments du dossier {folder} n'ont pas pu être supprimés : "
            f"{', '.join(sorted(stuck))}. Tout le reste a été supprimé. Le dossier reste dans la liste : "
            "fermez les programmes qui utilisent ces éléments et supprimez-les vous-même, "
            "puis retirez le dossier de la liste."
        )
    logger.info("Deleted the account folder %s", folder)


def warn_if_legacy_data_ignored(data_root: Path | None) -> None:
    """Log a warning when the code folder still holds a database that the chosen data folder leaves unused."""
    if data_root is None or not has_legacy_data() or is_inside(legacy_root(), data_root):
        return
    logger.warning(
        "Ignored: the code folder %s still holds a database; NovaCompte uses the data folder %s",
        legacy_root(),
        data_root,
    )
