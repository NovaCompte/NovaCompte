"""Read a Microsoft Money (.mny) file into memory through the Java tool tools/mny/MnyExtract (stream mode).

The upload is copied to a private folder of the system temp folder (Java needs a file), MnyExtract
is run on the copy with the password on the first line of its stdin, and the tables it writes on
stdout (one "#TABLE name" line, then one JSON object per row) are collected in memory. Nothing
extracted is ever written to disk: the copy is the user's own file, deleted in every case (and swept
at the next unlock when it cannot be deleted at once).

The password goes through stdin only: never on the command line, in the environment, in a log or in
an error message. Java's own output is never logged either, except the single "ECHEC ..." line it
writes on stderr when it fails.
"""

import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from backend.security.state import security_state
from backend.services.errors import ServiceError, ValidationError
from backend.services.mny_import import normalize_tables

logger = logging.getLogger(__name__)

RUNTIME_ENV = "NEWMONEY_MNY_RUNTIME"
WORK_PREFIX = "newmoney-mny-"
MAX_MNY_BYTES = 500 * 1024 * 1024
MAX_OUTPUT_BYTES = 500 * 1024 * 1024
EXTRACT_TIMEOUT_SECONDS = 300
MAX_PASSWORD_CHARS = 1024
TOUCH_INTERVAL_SECONDS = 30
"""Every this many seconds the idle lock is pushed back, so a long extraction cannot lock the application."""
COPY_CHUNK_BYTES = 1024 * 1024
STDERR_LINE_LIMIT = 64 * 1024
LOG_LINE_LIMIT = 300
CLEANUP_ATTEMPTS = 5
CLEANUP_DELAY_SECONDS = 0.3
"""A sync client, indexer or antivirus can hold a file for a moment: removing a folder is retried."""

TABLE_NAMES = ("ACCT", "XACCT", "CAT", "PAY", "TRN", "TRN_SPLIT", "TRN_XFER", "CRNC", "SEC", "SP", "TRN_INV", "LOT", "SEC_SPLIT")
"""The Money tables MnyExtract writes. Exports made before 3.0.0 have no securities table."""
REQUIRED_TABLES = ("ACCT", "TRN")

APP_ROOT = Path(__file__).resolve().parents[2]
"""The folder that holds backend/ (the application root); tests replace it."""

WRONG_PASSWORD_MESSAGE = "Le mot de passe du fichier Money est incorrect."
NOT_MONEY_MESSAGE = (
    "Ce fichier n'est pas un fichier Microsoft Money lisible. "
    "Vérifiez que Money est fermé et que vous avez choisi le fichier .mny."
)
TOO_LARGE_MESSAGE = "Ce fichier Money est trop volumineux."
NO_JAVA_MESSAGE = "La reprise Money n'est pas disponible dans cette installation."
PASSWORD_REFUSED_MESSAGE = "Ce mot de passe ne peut pas être celui d'un fichier Money (trop long ou caractères non valides)."
EXTRACT_FAILED_MESSAGE = "La lecture du fichier Money a échoué. Votre base actuelle est conservée."

EXIT_WRONG_PASSWORD = 3
EXIT_NOT_MONEY = 4

_active_lock = threading.Lock()
_active_extractions = 0
"""Number of extractions running: the sweep leaves the temp folder alone while it is not zero."""


class MoneyExtractError(ServiceError):
    """The Money file could not be read for a reason on this computer (no Java, Java failure); HTTP 500."""

    status_code = 500


@dataclass(frozen=True)
class MnyRuntime:
    """What it takes to run MnyExtract: the java binary, the class path and the main class or source file."""

    java: Path
    class_path: str
    main: str


def remove_tree(path: Path, attempts: int | None = None, delay: float | None = None) -> bool:
    """Delete the folder at path, retrying (CLEANUP_ATTEMPTS times by default); return whether it is gone.

    attempts and delay can be given by a caller that owns its own tuning (mny_rebuild does).
    """
    attempts = CLEANUP_ATTEMPTS if attempts is None else attempts
    delay = CLEANUP_DELAY_SECONDS if delay is None else delay
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            return True
        except OSError:
            if attempt + 1 < attempts:
                time.sleep(delay)
        else:
            return True
    return not path.exists()


def _java_binary(folder: Path) -> Path | None:
    """Return the java binary of a runtime folder (jre first, then jdk), or None."""
    name = "java.exe" if os.name == "nt" else "java"
    for kind in ("jre", "jdk"):
        candidate = folder / kind / "bin" / name
        if candidate.is_file():
            return candidate
    return None


def _runtime_in(folder: Path) -> MnyRuntime | None:
    """Build the runtime described by one folder (java, lib/*.jar, MnyExtract.jar or the source), or None."""
    java = _java_binary(folder)
    lib = folder / "lib"
    if java is None or not lib.is_dir() or not any(lib.glob("*.jar")):
        return None
    class_path = os.path.join(str(lib), "*")
    jar = folder / "MnyExtract.jar"
    if jar.is_file():
        return MnyRuntime(java, class_path + os.pathsep + str(jar), "MnyExtract")
    if (lib / "MnyExtract.jar").is_file():
        return MnyRuntime(java, class_path, "MnyExtract")
    source = APP_ROOT / "tools" / "mny" / "MnyExtract.java"
    if java.parent.parent.name == "jdk" and source.is_file():
        return MnyRuntime(java, class_path, str(source))  # a JDK launches a single source file directly
    return None


def find_runtime() -> MnyRuntime | None:
    """Locate the Java runtime for MnyExtract, or None when this installation has none.

    Looked up in order: the folder named by NEWMONEY_MNY_RUNTIME, <application root>/money, then
    <application root>/tools/mny/.runtime. A folder holds jre/ or jdk/ (bin/java) and lib/*.jar; with
    MnyExtract.jar the class is run from the jar, otherwise a JDK runs tools/mny/MnyExtract.java.
    """
    folders = []
    from_env = os.environ.get(RUNTIME_ENV)
    if from_env:
        folders.append(Path(from_env))
    folders += [APP_ROOT / "money", APP_ROOT / "tools" / "mny" / ".runtime"]
    for folder in folders:
        runtime = _runtime_in(folder)
        if runtime is not None:
            return runtime
    return None


def _command(runtime: MnyRuntime, copy: Path) -> list[str]:
    """The command line that runs MnyExtract in stream mode on copy (the only place it is built)."""
    return [str(runtime.java), "-cp", runtime.class_path, runtime.main, str(copy), "--stream"]


def sweep_leftover_copies() -> None:
    """Remove the newmoney-mny-* folders of the system temp folder (an earlier crash or a locked file).

    They hold a copy of the user's Money file. Nothing is done while an extraction is running (its
    own folder must stay); errors are only logged, the next unlock tries again.
    """
    with _active_lock:
        if _active_extractions:
            return
        try:
            for leftover in Path(tempfile.gettempdir()).glob(f"{WORK_PREFIX}*"):
                if leftover.is_dir() and not remove_tree(leftover):
                    logger.warning("Could not remove the leftover Money copy %s", leftover)
        except OSError:
            logger.exception("Sweeping the leftover Money copies failed")


def _copy_upload(upload: BinaryIO, target: Path) -> None:
    """Copy the upload to target by chunks; raise ValidationError (TOO_LARGE_MESSAGE) past MAX_MNY_BYTES."""
    written = 0
    with target.open("wb") as handle:
        while chunk := upload.read(COPY_CHUNK_BYTES):
            written += len(chunk)
            if written > MAX_MNY_BYTES:
                raise ValidationError(TOO_LARGE_MESSAGE)
            handle.write(chunk)


def _drain_stderr(stream: BinaryIO, seen: dict) -> None:
    """Read stderr to the end (so Java never blocks on it); keep in seen only its "ECHEC ..." line and whether "OK" came."""
    while True:
        line = stream.readline(STDERR_LINE_LIMIT)
        if not line:
            return
        text = line.decode("utf-8", errors="replace").strip()
        if text.startswith("ECHEC"):
            seen["echec"] = text[:LOG_LINE_LIMIT]
        elif text == "OK":
            seen["ok"] = True


def _feed_stdin(stdin: BinaryIO, data: bytes) -> None:
    """Write the password line to Java and close its stdin, from its own thread.

    A thread, so a child that never reads stdin cannot block the reading of its stdout (deadlock).
    A broken pipe only means Java already exited: its exit code tells why.
    """
    try:
        stdin.write(data)
        stdin.close()
    except OSError:
        pass


def _keep_lock_away(stop: threading.Event) -> None:
    """Push the idle lock back at start and every TOUCH_INTERVAL_SECONDS until stop is set.

    A failing touch is logged once and never ends the loop: the extraction must not depend on it.
    """
    logged = False
    while True:
        try:
            security_state.keep_sessions_alive()
        except Exception:
            if not logged:
                logger.exception("Could not push back the idle lock during the Money extraction")
                logged = True
        if stop.wait(TOUCH_INTERVAL_SECONDS):
            return


def _check_password(password: str) -> bytes:
    """Return the UTF-8 bytes of the stdin line for password, or raise ValidationError when it cannot be sent.

    Java reads one line: a line break would silently cut the password, a lone surrogate cannot be
    encoded, and a huge value has no use. The message never repeats the password.
    """
    if len(password) > MAX_PASSWORD_CHARS or "\n" in password or "\r" in password:
        raise ValidationError(PASSWORD_REFUSED_MESSAGE)
    try:
        return (password + "\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValidationError(PASSWORD_REFUSED_MESSAGE) from exc


def _read_tables(stream: BinaryIO, kill) -> tuple[dict[str, list[dict]], str | None]:
    """Read the stdout of MnyExtract into {table: rows}; return (tables, problem).

    problem is None, "too_large" (output past MAX_OUTPUT_BYTES) or "invalid" (an unknown table, a row
    before any table, a line that is not a JSON object); in both cases kill() was called. Reading
    stops at the cap even inside a line, so memory stays bounded.
    """
    tables: dict[str, list[dict]] = {}
    current: list[dict] | None = None
    total = 0
    while True:
        line = stream.readline(MAX_OUTPUT_BYTES - total + 1)
        if not line:
            return tables, None
        total += len(line)
        if total > MAX_OUTPUT_BYTES:
            kill()
            return tables, "too_large"
        try:
            text = line.decode("utf-8").strip()
            if not text:
                continue
            if text.startswith("#TABLE "):
                name = text[len("#TABLE "):]
                if name not in TABLE_NAMES or name in tables:
                    raise ValueError("unknown or repeated table")
                current = tables[name] = []
                continue
            row = json.loads(text)
            if current is None or not isinstance(row, dict):
                raise ValueError("row outside a table or not an object")
            current.append(row)
        except (ValueError, RecursionError):  # UnicodeDecodeError and JSONDecodeError are ValueErrors
            kill()
            return tables, "invalid"


def _run_extract(runtime: MnyRuntime, copy: Path, line: bytes, work: Path) -> dict[str, list[dict]]:
    """Run MnyExtract on copy, the password line on its stdin, and return the raw tables; raise the error that fits what went wrong."""
    env = {key: value for key, value in os.environ.items() if key != "MNY_PASSWORD"}
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    seen: dict = {"echec": "", "ok": False}
    timed_out = threading.Event()
    stop = threading.Event()
    try:
        process = subprocess.Popen(
            _command(runtime, copy), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=work, env=env, creationflags=flags,
        )
    except OSError as exc:
        logger.error("Could not start the Money reader: %s", type(exc).__name__)
        raise MoneyExtractError(EXTRACT_FAILED_MESSAGE) from exc

    def kill() -> None:
        """Kill the Java process (idempotent; it may already be gone)."""
        try:
            process.kill()
        except OSError:
            pass

    def on_timeout() -> None:
        """Mark the run as timed out and kill Java."""
        timed_out.set()
        kill()

    timer = threading.Timer(EXTRACT_TIMEOUT_SECONDS, on_timeout)
    timer.daemon = True
    helpers = [
        threading.Thread(target=_drain_stderr, args=(process.stderr, seen), name="mny-stderr", daemon=True),
        threading.Thread(target=_keep_lock_away, args=(stop,), name="mny-touch", daemon=True),
        threading.Thread(target=_feed_stdin, args=(process.stdin, line), name="mny-stdin", daemon=True),
    ]
    problem = None
    tables: dict[str, list[dict]] = {}
    try:
        with process:
            try:
                timer.start()
                for helper in helpers:
                    helper.start()
                tables, problem = _read_tables(process.stdout, kill)
                code = process.wait()
            finally:
                # Java must be dead before Popen.__exit__ closes the pipes: closing stderr waits for the
                # drain thread, which stays blocked on a living child (an exception here would hang).
                timer.cancel()
                stop.set()
                kill()
                for helper in helpers:
                    if helper.is_alive():
                        helper.join(timeout=5)
    finally:
        kill()
    if problem == "too_large":
        raise ValidationError(TOO_LARGE_MESSAGE)
    if timed_out.is_set():
        logger.error("The Money reader exceeded %s s and was stopped", EXTRACT_TIMEOUT_SECONDS)
        raise MoneyExtractError(EXTRACT_FAILED_MESSAGE)
    if problem == "invalid":  # checked before the exit code: we killed Java ourselves, so the code means nothing
        raise ValidationError(NOT_MONEY_MESSAGE)
    if code == EXIT_WRONG_PASSWORD:
        raise ValidationError(WRONG_PASSWORD_MESSAGE)
    if code == EXIT_NOT_MONEY:
        raise ValidationError(NOT_MONEY_MESSAGE)
    if code != 0:
        logger.error("The Money reader failed (exit code %s) %s", code, seen["echec"])
        raise MoneyExtractError(EXTRACT_FAILED_MESSAGE)
    if not seen["ok"]:  # a successful run ends with the "OK" line: without it the output may be cut short
        logger.error("The Money reader exited 0 without its OK line")
        raise MoneyExtractError(EXTRACT_FAILED_MESSAGE)
    if not all(name in tables for name in REQUIRED_TABLES):
        raise ValidationError(NOT_MONEY_MESSAGE)
    return tables


def extract_tables(upload: BinaryIO, password: str) -> dict[str, list[dict]]:
    """Read the uploaded .mny file and return its tables as {table name: list of row dicts}, in memory only.

    password is the Money file password ("" for none). Raises ValidationError (422) for a password that
    cannot be sent (line break, lone surrogate, over MAX_PASSWORD_CHARS), a wrong
    password, a file that is not a readable Money file, or one that is too large; MoneyExtractError
    (500) when Java is missing or fails or times out. The copy of the file is deleted in every case.
    Whatever was read before a failure is discarded: Java flushes its output by blocks, so a failing
    run can have written part of the tables.
    """
    global _active_extractions
    line = _check_password(password)
    runtime = find_runtime()
    if runtime is None:
        raise MoneyExtractError(NO_JAVA_MESSAGE)
    # Counted before the folder exists: an unlock in another tab in between would sweep it otherwise.
    with _active_lock:
        _active_extractions += 1
    try:
        work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX))
    except OSError as exc:
        with _active_lock:
            _active_extractions -= 1
        logger.error("Could not create the Money work folder: %s", type(exc).__name__)
        raise MoneyExtractError(EXTRACT_FAILED_MESSAGE) from exc
    try:
        copy = work / "money.mny"
        _copy_upload(upload, copy)
        return normalize_tables(_run_extract(runtime, copy, line, work))
    finally:
        if not remove_tree(work):
            logger.error("Could not remove the Money copy %s: delete it yourself, it holds your data", work)
        with _active_lock:
            _active_extractions -= 1
