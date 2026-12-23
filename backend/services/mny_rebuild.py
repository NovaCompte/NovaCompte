"""Rebuild the database from a Microsoft Money file: the shared core of scripts/import_mny.py and the Import tab.

rebuild builds the new encrypted database from the tables next to the live one and swaps it in.
import_money_file does the whole job for the route: take the exclusive lock, refuse a database that
already holds data, read the uploaded .mny file in memory (mny_extract), swap the engine, and leave
the application open on the new database with the same key. Nothing extracted is written to disk
outside the new database itself.
"""

import logging
import os
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterator

from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from backend import database
from backend.models import Account, Transaction
from backend.security import sqlcipher
from backend.security.state import security_state
from backend.services import mny_extract
from backend.services.backup import create_backup
from backend.services.balances import compute_account_balance
from backend.services.database_file import refuse_if_held
from backend.services.errors import ConflictError, ServiceError, ValidationError
from backend.services.mny_extract import REQUIRED_TABLES, TABLE_NAMES  # noqa: F401  defined there, re-exported here
from backend.services.mny_import import import_money_extract

logger = logging.getLogger(__name__)

IDLE_WAIT_SECONDS = 10.0
REPLACE_ATTEMPTS = 20
REPLACE_DELAY_SECONDS = 0.5
"""Replacing the live database is retried for about 10 s: an antivirus or a sync client that scans
newmoney.db right after the backup copy holds it open for a moment, and Windows refuses the
replacement meanwhile (seen on a user's computer, WinError 5 at every attempt without retries)."""
WORK_DIR_PREFIX = "money-"
"""Prefix of the imports/ folders earlier versions unpacked an export into; they are only swept now."""

NOT_EMPTY_MESSAGE = (
    "L'import depuis Money n'est possible que sur une base sans compte ni opération : "
    "celle-ci contient déjà des données."
)
BUSY_MESSAGE = "Une opération est en cours : réessayez dans un instant"
FAILED_MESSAGE = "L'import a échoué : votre base actuelle est conservée."
REOPEN_FAILED_MESSAGE = (
    "L'import a réussi, mais NovaCompte n'a pas pu rouvrir la base ensuite : "
    "saisissez de nouveau votre mot de passe pour la retrouver."
)
FILE_IN_USE_MESSAGE = (
    "L'import a échoué : Windows refuse de remplacer le fichier de la base, un autre programme "
    "le garde ouvert (antivirus, logiciel de synchronisation ou de sauvegarde du dossier). "
    "Votre base actuelle est conservée. Excluez le dossier de données de ce programme ou "
    "déplacez vos données hors du dossier Documents (Options, Sécurité, Déplacer mes données), "
    "puis relancez l'import."
)
LOCKED_DURING_MESSAGE = (
    "L'import a réussi, mais NovaCompte s'est verrouillé pendant l'opération : "
    "saisissez de nouveau votre mot de passe pour retrouver la base."
)

_import_lock = threading.Lock()
"""Held for the whole of an import or a restore: two of them at once would fight over the engine and the files."""

_money_import_running = threading.Event()
"""Set for the whole of a Money import (Java read, rebuild, swap); see import_running."""


def import_running() -> bool:
    """Tell whether a Money import is running, without touching the database.

    GET /imports/money/available answers from it while the import has the database out (the swap
    takes the engine away for the whole rebuild): a page whose answer was lost (proxy timeout) can
    then wait for the end instead of reading the swap as a lock. A dedicated flag rather than
    _import_lock, which the restores and the data folder moves hold too.
    """
    return _money_import_running.is_set()


def _log_failure(message: str, exc: BaseException) -> None:
    """Log message with the type of exc and of its causes and where they were raised, never their texts.

    The texts of the errors met while rebuilding can hold the user's data: a SQLAlchemy
    StatementError lists the row being written, a KeyError names the payee or the account it
    missed. The frames (file, line, function and source line) are enough to diagnose.
    """
    parts = []
    seen = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        frames = "".join(traceback.format_tb(current.__traceback__))
        parts.append(f"{type(current).__module__}.{type(current).__qualname__} (text not logged)\n{frames}")
        current = current.__cause__ or current.__context__
    logger.error("%s: %s", message, "caused by ".join(parts))


class DatabaseFileInUse(OSError):
    """The live database file could not be replaced: another program keeps it open."""


class ImportFailedError(ServiceError):
    """The import could not be completed for a reason on this computer (disk, file in use, database error); HTTP 500."""

    status_code = 500


@contextmanager
def exclusive_database_operation() -> Iterator[None]:
    """Hold the lock shared by the Money import and the backup restores; raise ConflictError (409) when it is taken."""
    if not _import_lock.acquire(blocking=False):
        raise ConflictError(BUSY_MESSAGE)
    try:
        yield
    finally:
        _import_lock.release()


def sweep_leftover_work_folders() -> None:
    """Remove what an earlier or interrupted Money import left in clear: the copies of the .mny file and the old work folders.

    The copies are the newmoney-mny-* folders of the system temp folder (mny_extract.sweep_leftover_copies,
    which leaves a running extraction alone). The money-* folders of the imports folder come from the
    versions that unpacked an export there; nothing is done on them while an import or a restore is
    running. Errors are only logged: the next unlock tries again.
    """
    mny_extract.sweep_leftover_copies()
    imports_dir = database.IMPORTS_DIR
    if imports_dir is None or not imports_dir.is_dir() or not _import_lock.acquire(blocking=False):
        return
    try:
        for leftover in imports_dir.glob(f"{WORK_DIR_PREFIX}*"):
            if leftover.is_dir() and not mny_extract.remove_tree(leftover):
                logger.warning("Could not remove the leftover import folder %s", leftover)
    except OSError:
        logger.exception("Sweeping the leftover import folders failed")
    finally:
        _import_lock.release()


def database_is_empty(session: Session) -> bool:
    """Tell whether the database holds no account and no transaction (seeded categories do not count)."""
    return (
        session.exec(select(Account.id).limit(1)).first() is None
        and session.exec(select(Transaction.id).limit(1)).first() is None
    )


def rebuild(tables: dict[str, list[dict]], db_path: Path, backups_dir: Path, key: bytes) -> dict:
    """Build a new database from the Money tables ({table name: rows}), check it, then swap it in place of db_path.

    The new base is written to "<db_path>.new" and must pass PRAGMA integrity_check before
    the current base is backed up and replaced (os.replace). The new base is encrypted with
    key. Building next to the live file instead of deleting it first means a failure never
    leaves the user without a database.
    The SQLite side files (-wal, -shm, -journal) of the old base are removed so no stale
    journal is replayed onto the new one.
    The summary holds the import counters, "balances" (name, balance, is_closed per account)
    and "backup" (the path of the backup of the replaced base, or None when there was none).
    DatabaseHeld when another program holds the current base open on a Mac: the base stays as it is.
    """
    refuse_if_held(db_path)
    new_path = Path(f"{db_path}.new")
    for leftover in (new_path, Path(f"{new_path}-journal")):
        if leftover.exists():
            leftover.unlink()
    engine = database.create_db_engine(new_path, key, hide_parameters=True)
    try:
        database.init_db(engine)
        with Session(engine) as session:
            summary = import_money_extract(session, tables)
            summary["balances"] = [
                (account.name, round(compute_account_balance(session, account), 2) + 0.0, account.is_closed)
                for account in session.exec(select(Account).order_by(Account.sort_order)).all()
            ]
    finally:
        engine.dispose()

    check = sqlcipher.connect(new_path, key)
    try:
        status = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if status != "ok":
        raise RuntimeError(f"Nouvelle base invalide ({status}), base actuelle conservee : {new_path}")

    refuse_if_held(db_path)  # asked again: building the new base may have taken minutes
    summary["backup"] = str(create_backup(db_path, backups_dir)) if db_path.exists() else None
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(f"{db_path}{suffix}")
        if side.exists():
            side.unlink()
    _replace_database_file(new_path, db_path)
    return summary


def _replace_database_file(new_path: Path, db_path: Path) -> None:
    """Move new_path over db_path, retrying REPLACE_ATTEMPTS times while Windows refuses it.

    PermissionError is what Windows raises when another program (antivirus, sync client) holds
    the target open. After the last attempt the new file is removed (it is rebuilt by the next
    import) and DatabaseFileInUse is raised; the live database is untouched.
    """
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(new_path, db_path)
        except PermissionError as exc:
            if attempt + 1 < REPLACE_ATTEMPTS:
                time.sleep(REPLACE_DELAY_SECONDS)
                continue
            logger.warning("The database file %s stayed in use after %d attempts", db_path, REPLACE_ATTEMPTS)
            try:
                new_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove %s", new_path)
            raise DatabaseFileInUse(str(exc)) from exc
        else:
            return


def _check_empty(engine: Engine) -> None:
    """Raise ConflictError (409) when the database behind engine holds an account or a transaction."""
    with Session(engine) as session:
        if not database_is_empty(session):
            raise ConflictError(NOT_EMPTY_MESSAGE)


def _swap_database(tables: dict[str, list[dict]]) -> dict:
    """Replace the open database by one built from tables and reopen it with the same key.

    New requests are refused (the engine is taken out under the security state's lock) and the
    running ones are waited for, up to IDLE_WAIT_SECONDS (409 otherwise), so nothing writes during
    the replacement. The user's session stays valid. The database is checked empty again once
    nothing else touches it. After a failure before the replacement the previous engine is put
    back: the old database is still in place (ImportFailedError, 500, for a failure on this
    computer). If the database cannot be reopened afterwards, or the application was locked
    meanwhile, the application stays locked and ImportFailedError says to enter the password again.
    """
    key = security_state.current_key()
    security_state.keep_sessions_alive()
    engine = security_state.detach_engine()
    if engine is None:
        raise database.DatabaseLocked()
    try:
        if not database.wait_for_idle_sessions(IDLE_WAIT_SECONDS):
            raise ConflictError(BUSY_MESSAGE)
        _check_empty(engine)
        engine.dispose()  # on Windows an open database file cannot be replaced
        try:
            summary = rebuild(tables, database.DB_PATH, database.BACKUPS_DIR, key)
        except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
            _log_failure("Money import failed on the content of the file", exc)
            raise ValidationError(mny_extract.NOT_MONEY_MESSAGE) from exc
        except DatabaseFileInUse as exc:
            _log_failure("Money import failed: database file in use", exc)
            raise ImportFailedError(FILE_IN_USE_MESSAGE) from exc
        except (OSError, RuntimeError, SQLAlchemyError, sqlcipher.sqlcipher_dbapi.Error) as exc:
            _log_failure("Money import failed", exc)
            raise ImportFailedError(FAILED_MESSAGE) from exc
    except BaseException:
        security_state.reattach_engine(engine)
        raise
    try:
        try:
            still_open = security_state.current_key() == key
        except database.DatabaseLocked:
            still_open = False
        if not still_open:  # locked meanwhile (idle delay): never reopen without the password
            raise ImportFailedError(LOCKED_DURING_MESSAGE)
        security_state.unlock_with_key(key)
    except ImportFailedError:
        raise
    except Exception as exc:
        _log_failure("Reopening the database after the Money import failed", exc)
        security_state.lock()
        raise ImportFailedError(REOPEN_FAILED_MESSAGE) from exc
    return summary


_last_result_lock = threading.Lock()
_last_result: dict | None = None
"""Summary of the last successful import, kept for the page that was reloaded meanwhile (take_last_result)."""


def take_last_result() -> dict | None:
    """Return the summary of the last successful import and forget it (None when there is none).

    Given once, so the figures are not kept around: the page asks for it when it reopens after the
    import swapped the database. It is also forgotten when the application locks (security_state.lock).
    """
    global _last_result
    with _last_result_lock:
        result, _last_result = _last_result, None
    return result


def clear_last_result() -> None:
    """Forget the summary kept by the last import; called when the application locks."""
    global _last_result
    with _last_result_lock:
        _last_result = None


def _forget_if_locked_meanwhile(key: bytes) -> None:
    """Forget the stored summary when the application no longer holds key (it was locked after the swap).

    Called after the summary is stored, never while holding _last_result_lock (lock_if_idle calls
    clear_last_result under the security state's lock: nesting the two would deadlock).
    SecurityState.lock drops the key before it clears the summary, so either the key is gone here
    and the summary is cleared now, or the lock's own clear comes after the store.
    """
    try:
        still_open = security_state.current_key() == key
    except database.DatabaseLocked:
        still_open = False
    if not still_open:
        clear_last_result()


def import_money_file(upload: BinaryIO, password: str) -> dict:
    """Import an uploaded Money (.mny) file into the empty open database and return the summary.

    The order matters: the exclusive lock is taken, the open database is checked empty (409 before
    Java is ever started), the file is read in memory with its password (mny_extract.extract_tables),
    then the database is swapped. Raises ConflictError (409) when the database holds data or an
    operation is running, ValidationError (422) for a wrong password or a file that is not a Money
    file, MoneyExtractError or ImportFailedError (500) when the reading or the import fails on this
    computer. The summary: accounts, categories, transactions, splits, transfers_linked,
    uncategorized, skipped, rows and portfolio (see import_money_extract), backup and balances
    (a list of {name, balance, is_closed} per account); it is also kept for take_last_result.
    import_running() is true from the moment the lock is taken until the end, whatever the outcome.
    """
    global _last_result
    with exclusive_database_operation():
        _money_import_running.set()
        try:
            with database.track_session():
                engine = database.engine
                if engine is None:
                    raise database.DatabaseLocked()
                _check_empty(engine)
            key = security_state.current_key()
            tables = mny_extract.extract_tables(upload, password)
            summary = _swap_database(tables)
            summary["balances"] = [
                {"name": name, "balance": balance, "is_closed": is_closed} for name, balance, is_closed in summary["balances"]
            ]
            with _last_result_lock:
                _last_result = summary
            _forget_if_locked_meanwhile(key)
            return summary
        finally:
            # Cleared after the summary is stored: a page that sees the flag drop finds the result waiting.
            _money_import_running.clear()
