"""In-memory security state: lock status, database key, on-demand engine, sessions, idle lock, throttle.

A single server process holds everything here, never on disk. The engine lives in
backend.database.engine and exists only while the application is unlocked; locking disposes
it and forgets the key. Requests run in a thread pool while the idle watcher runs on the
event loop, so every mutation goes through one reentrant lock.
"""

import errno
import hashlib
import logging
import secrets
import threading
import time
from pathlib import Path
from typing import Callable, Literal

from sqlalchemy.engine import Engine
from sqlmodel import Session

from backend import database
from backend.database import DatabaseLocked
from backend.models import Setting
from backend.security import keys
from backend.security.clock import elapsed
from backend.security.sqlcipher import is_plaintext_sqlite
from backend.services.backup import create_backup
from backend.services.errors import UpdateBackupError

logger = logging.getLogger(__name__)

Status = Literal[
    "choose_folder", "data_dir_missing", "setup", "convert", "locked", "unlocked", "keyfile_missing", "database_missing"
]

IDLE_MINUTES_SETTING = "security.idle_minutes"
DEFAULT_IDLE_MINUTES = 15
MIN_IDLE_MINUTES = 5
MAX_IDLE_MINUTES = 120
THROTTLE_BASE_SECONDS = 1.0
THROTTLE_MAX_SECONDS = 30.0
IN_FLIGHT_RETRY_SECONDS = 1.0
GLOBAL_ATTEMPT_BURST = 30
"""Failed attempts that unknown browsers may make, all addresses together, before they must wait."""
GLOBAL_ATTEMPT_REFILL_SECONDS = 10.0
"""One attempt comes back every so often: the longest wait the global cap ever asks."""
UPDATE_BACKUP_LABEL = "avant mise à jour de la base"
"""Name of the copy made before a schema update; a named backup is never cleaned up on its own."""
BACKUP_DISK_FULL_MESSAGE = (
    "La sauvegarde automatique à l'ouverture n'a pas été faite : espace disque insuffisant. "
    "Libérez de la place, puis créez une sauvegarde dans Options."
)
BACKUP_FAILED_MESSAGE = (
    "La sauvegarde automatique à l'ouverture n'a pas pu être écrite. "
    "Vérifiez le dossier des sauvegardes, puis créez une sauvegarde dans Options."
)


def _valid_idle_minutes(minutes: int) -> bool:
    """Tell whether minutes is inside the allowed idle delay range."""
    return MIN_IDLE_MINUTES <= minutes <= MAX_IDLE_MINUTES


def _file_present(path: Path | None) -> bool:
    """Tell whether path is a non-empty file (an empty one is a leftover of an aborted creation).

    None (no data folder chosen yet) is not a file.
    """
    return path is not None and path.is_file() and path.stat().st_size > 0


class SecurityState:
    """Lock status machine and the secrets that exist only while the application is unlocked."""

    def __init__(self, clock: Callable[[], float] = elapsed) -> None:
        """Start locked; clock is injectable so tests can simulate the passing of time."""
        self.clock = clock
        self.startup_backup_done = False
        self._lock = threading.RLock()
        self._key: bytes | None = None
        self.backup_warning: str | None = None
        """French reason why the startup backup of this run could not be written, else None."""
        self._sessions: dict[str, float] = {}
        """SHA-256 of each session token to the time of its last user activity."""
        self._idle_seconds = DEFAULT_IDLE_MINUTES * 60
        self._deadline: float | None = None
        self._failures: dict[str, int] = {}
        self._blocked_until: dict[str, float] = {}
        self._attempts_in_flight: set[str] = set()
        self.reset_global_attempts()

    def status(self) -> Status:
        """Return the current state, reading the database and key file locations on disk.

        The data folder is checked first, before any other state (unlocked included):
        choose_folder: no data folder chosen yet. data_dir_missing: the chosen folder is absent
        (nothing is ever created in its place; the check is reused for FOLDER_CHECK_SECONDS).
        Then, inside the folder:
        setup: neither the database nor the key file exists. convert: plaintext database (with
        or without a key file: one found next to a plaintext database does not open it; the
        conversion renames it to .old).
        keyfile_missing: encrypted database without key file (recovery key only).
        database_missing: key file without database. Otherwise locked or unlocked.
        """
        if database.DATA_ROOT is None:
            return "choose_folder"
        if database.data_folder_missing(database.FOLDER_CHECK_SECONDS):
            return "data_dir_missing"
        with self._lock:
            if database.engine is not None and self._key is not None:
                return "unlocked"
        has_database = _file_present(database.DB_PATH)
        if has_database and is_plaintext_sqlite(database.DB_PATH):
            return "convert"  # whatever the key file says: the setup keeps an existing one aside as .old
        has_keyfile = database.DATA_DIR is not None and keys.keyfile_path(database.DATA_DIR).is_file()
        if has_database and has_keyfile:
            return "locked"
        if has_keyfile:
            return "database_missing"
        if not has_database:
            return "setup"
        return "keyfile_missing"

    def unlock_with_key(self, key: bytes) -> None:
        """Open the database with key, migrate it, take the startup backup, arm the idle deadline.

        The new engine is validated (a wrong key raises WrongKeyError, a database written by a
        newer NovaCompte raises NewerDatabaseError before any write) before anything is swapped
        in, so a failure leaves the previous state untouched. The startup backup is taken once
        per process, at the first successful unlock. When it cannot be written (full disk), the
        application opens all the same, backup_warning says so and the next unlock tries again:
        refusing would keep the user away from their own data, and from the screen where they
        can delete old backups. A base with an older schema is copied before its migrations
        instead (_back_up_before_update), and is not opened without that copy.
        """
        with self._lock:
            existing = (
                database.DB_PATH is not None and database.DB_PATH.exists() and database.DB_PATH.stat().st_size > 0
            )
            new_engine = database.create_db_engine(database.DB_PATH, key)
            try:
                if existing and not self.startup_backup_done:
                    self._back_up_before_update(new_engine)
                database.init_db(new_engine)
                idle_minutes = self._read_idle_minutes(new_engine)
                if not self.startup_backup_done and database.DB_PATH.exists():
                    self._take_startup_backup()
            except BaseException:
                new_engine.dispose()
                raise
            previous = database.engine
            database.engine = new_engine
            self._key = key
            self._idle_seconds = idle_minutes * 60
            self._deadline = self.clock() + self._idle_seconds
            if previous is not None and previous is not new_engine:
                previous.dispose()
        self._sweep_import_leftovers()

    def _back_up_before_update(self, engine: Engine) -> None:
        """Copy the base under UPDATE_BACKUP_LABEL when its schema number is below SCHEMA_VERSION (I-283).

        A backup taken after the migrations carries the new number, which the NovaCompte in use
        until now refuses: this copy is the way back. It stands for the startup backup, so a
        migration that fails and is tried again makes no second copy. Raises UpdateBackupError
        when it cannot be written: unlike an ordinary opening, what follows cannot be undone.
        """
        connection = engine.raw_connection()
        try:
            version = database.check_schema_version(connection)
        finally:
            connection.close()
        if version == database.SCHEMA_VERSION:
            return
        try:
            create_backup(database.DB_PATH, database.BACKUPS_DIR, UPDATE_BACKUP_LABEL)
        except OSError as exc:
            logger.exception("The backup before the schema update failed")
            raise UpdateBackupError() from exc
        self.startup_backup_done = True
        self.backup_warning = None

    def _take_startup_backup(self) -> None:
        """Write the startup backup, or record in backup_warning why it could not be written."""
        try:
            create_backup(database.DB_PATH, database.BACKUPS_DIR)
        except OSError as exc:
            logger.exception("The startup backup failed")
            full = exc.errno == errno.ENOSPC
            self.backup_warning = BACKUP_DISK_FULL_MESSAGE if full else BACKUP_FAILED_MESSAGE
        else:
            self.startup_backup_done = True
            self.backup_warning = None

    @staticmethod
    def _sweep_import_leftovers() -> None:
        """Remove the unpacked Money exports an interrupted import left behind (they hold data in clear).

        Imported here because the Money import service itself uses this state.
        """
        from backend.services.import_dispatch import purge_stale_analyses
        from backend.services.mny_rebuild import sweep_leftover_work_folders

        try:
            sweep_leftover_work_folders()
        except Exception:
            logger.exception("Sweeping the leftover import folders failed")
        try:
            purge_stale_analyses()
        except Exception:
            logger.exception("Purging the abandoned import analyses failed")

    def detach_engine(self) -> Engine | None:
        """Take the active engine out (new requests are then refused as when locked) and return it.

        The key and the sessions stay: the caller puts the engine back (reattach_engine) or opens
        a new one (unlock_with_key). Used to replace the database file while the user stays logged in.
        """
        with self._lock:
            engine = database.engine
            database.engine = None
            return engine

    def reattach_engine(self, engine: Engine) -> None:
        """Put back an engine taken by detach_engine, unless the application was locked or reopened meanwhile."""
        with self._lock:
            if database.engine is None and self._key is not None:
                database.engine = engine
            elif database.engine is not engine:
                engine.dispose()

    @staticmethod
    def _read_idle_minutes(engine: Engine) -> int:
        """Read security.idle_minutes from the settings table; the default when absent or invalid."""
        with Session(engine) as session:
            row = session.get(Setting, IDLE_MINUTES_SETTING)
        if row is None:
            return DEFAULT_IDLE_MINUTES
        try:
            minutes = int(row.value)
        except ValueError:
            return DEFAULT_IDLE_MINUTES
        return minutes if _valid_idle_minutes(minutes) else DEFAULT_IDLE_MINUTES

    def lock(self) -> None:
        """Dispose the engine, forget the key and every session, delete the cached statements. Safe when locked."""
        with self._lock:
            engine = database.engine
            database.engine = None
            self._key = None
            self._sessions.clear()
            self._deadline = None
            if engine is not None:
                engine.dispose()
        self._forget_money_import_result()
        self.purge_import_cache()

    @staticmethod
    def purge_import_cache() -> None:
        """Delete every cached statement analysis (in clear): called at lock and at server start.

        Imported here because the import services themselves use this state.
        """
        from backend.services.import_dispatch import purge_stale_analyses

        if database.DATA_DIR is None:
            return
        try:
            purge_stale_analyses(max_age_seconds=None)
        except Exception:
            logger.exception("Purging the cached import analyses failed")

    @staticmethod
    def _forget_money_import_result() -> None:
        """Forget the summary of the last Money import (it holds account names and balances).

        Imported here because the Money import service itself uses this state.
        """
        from backend.services.mny_rebuild import clear_last_result

        try:
            clear_last_result()
        except Exception:
            logger.exception("Forgetting the last Money import result failed")

    def current_key(self) -> bytes:
        """Return the database key; raise DatabaseLocked when the application is locked."""
        with self._lock:
            if self._key is None:
                raise DatabaseLocked()
            return self._key

    def create_session(self) -> str:
        """Create a session and return its token; only the SHA-256 of the token is kept."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[hashlib.sha256(token.encode()).hexdigest()] = self.clock()
        return token

    def is_session_valid(self, token: str | None) -> bool:
        """Tell whether token belongs to a live session.

        A session whose browser showed no activity for the idle delay is over, even when
        something else (an assistant, another device) keeps the application unlocked.
        """
        if not token:
            return False
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            last_activity = self._sessions.get(digest)
            if last_activity is None:
                return False
            if self.clock() - last_activity >= self._idle_seconds:
                del self._sessions[digest]
                return False
            return True

    def end_other_sessions(self, token: str | None) -> None:
        """Forget every session but the one of token (all of them when token is None or unknown)."""
        kept = hashlib.sha256(token.encode()).hexdigest() if token else None
        with self._lock:
            self._sessions = {digest: at for digest, at in self._sessions.items() if digest == kept}

    def has_key(self) -> bool:
        """Tell whether the application holds the database key: unlocked, or a Money import has the database out."""
        with self._lock:
            return self._key is not None

    def touch(self, token: str | None = None) -> None:
        """Record activity: push the idle deadline back by the full delay (no-op when locked).

        token is the session cookie of the browser whose user is active: only that session is
        extended. Without it (an accepted assistant call) no session is.
        """
        with self._lock:
            if self._deadline is not None:
                self._deadline = self.clock() + self._idle_seconds
            if self.is_session_valid(token):
                self._sessions[hashlib.sha256(token.encode()).hexdigest()] = self.clock()

    def keep_sessions_alive(self) -> None:
        """Push back the deadline and every live session while the server works for a waiting page.

        Used by the long Money import: its page sends no activity while the user waits.
        """
        with self._lock:
            self.touch()
            now = self.clock()
            for digest, last_activity in list(self._sessions.items()):
                if now - last_activity < self._idle_seconds:
                    self._sessions[digest] = now

    def lock_if_idle(self) -> bool:
        """Lock when the idle deadline has passed; return True when this call locked."""
        with self._lock:
            if self._deadline is None or self.clock() < self._deadline:
                return False
            self.lock()
            return True

    @property
    def idle_minutes(self) -> int:
        """The idle delay in minutes (the default until a database was unlocked)."""
        with self._lock:
            return self._idle_seconds // 60

    def set_idle_minutes(self, minutes: int) -> None:
        """Change the idle delay (5 to 120 minutes) and, when unlocked, restart the countdown."""
        if not _valid_idle_minutes(minutes):
            raise ValueError(f"Le délai doit être compris entre {MIN_IDLE_MINUTES} et {MAX_IDLE_MINUTES} minutes")
        with self._lock:
            self._idle_seconds = minutes * 60
            self.touch()

    def check_throttle(self, client: str) -> float:
        """Return the seconds client must still wait before another attempt (0 when allowed)."""
        with self._lock:
            blocked_until = self._blocked_until.get(client)
            if blocked_until is None:
                return 0.0
            return max(0.0, blocked_until - self.clock())

    def reset_global_attempts(self) -> None:
        """Give the global budget of attempts back in full (start of the process, tests)."""
        with self._lock:
            self._global_tokens = float(GLOBAL_ATTEMPT_BURST)
            self._global_refilled: float | None = None
            self._global_held: set[str] = set()

    def _refill_global_attempts(self) -> None:
        """Add to the global budget what the time elapsed since the last look gives back."""
        now = self.clock()
        if self._global_refilled is not None:
            gained = max(0.0, now - self._global_refilled) / GLOBAL_ATTEMPT_REFILL_SECONDS
            self._global_tokens = min(float(GLOBAL_ATTEMPT_BURST), self._global_tokens + gained)
        self._global_refilled = now

    def begin_attempt(self, client: str, known_browser: bool = True) -> float:
        """Atomically check the throttle and reserve the single attempt slot of client.

        Returns 0 when the attempt may run (the slot is then held until end_attempt), else the
        seconds to wait: the remaining delay, or IN_FLIGHT_RETRY_SECONDS when an attempt of
        this client is already running. This stops parallel requests from sharing one window
        of guesses and from running many Argon2 derivations at once.

        known_browser False (no proof that this browser ever unlocked) also draws on a budget
        shared by all such callers, so that changing address does not buy unlimited guesses.
        Trade-off: during an attack a browser never seen before competes for the attempt that
        comes back every GLOBAL_ATTEMPT_REFILL_SECONDS and may need several tries; a browser
        that already unlocked (backend.security.device) is not concerned at all.
        """
        with self._lock:
            wait = self.check_throttle(client)
            if wait > 0:
                return wait
            if client in self._attempts_in_flight:
                return IN_FLIGHT_RETRY_SECONDS
            if not known_browser:
                self._refill_global_attempts()
                if self._global_tokens < 1:
                    return (1 - self._global_tokens) * GLOBAL_ATTEMPT_REFILL_SECONDS
                self._global_tokens -= 1
                self._global_held.add(client)
            self._attempts_in_flight.add(client)
            return 0.0

    def end_attempt(self, client: str) -> None:
        """Release the attempt slot taken by begin_attempt (call it in a finally)."""
        with self._lock:
            self._attempts_in_flight.discard(client)
            if client in self._global_held:  # not a wrong guess: the shared attempt comes back
                self._global_held.discard(client)
                self._global_tokens = min(float(GLOBAL_ATTEMPT_BURST), self._global_tokens + 1)

    def record_failure(self, client: str) -> None:
        """Count a failed attempt and start the wait: 1, 2, 4, 8, 16 s, then 30 s, never a hard block."""
        with self._lock:
            failures = self._failures.get(client, 0) + 1
            self._failures[client] = failures
            self._global_held.discard(client)  # a wrong guess spends the shared attempt for good
            delay = min(THROTTLE_BASE_SECONDS * 2 ** min(failures - 1, 10), THROTTLE_MAX_SECONDS)
            self._blocked_until[client] = self.clock() + delay

    def record_success(self, client: str) -> None:
        """Forget the failures of client."""
        with self._lock:
            self._failures.pop(client, None)
            self._blocked_until.pop(client, None)


security_state = SecurityState()
