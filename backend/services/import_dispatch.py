"""Single entry point for imports: picks the right importer for a file and a token.

Four formats exist: OFX, CSV, bank QIF and the QIF exported by Microsoft Money. Analysis
caches the parsed file and returns a token; commit replays that token.
"""

import json
import logging
import re
import threading
import time

from sqlmodel import Session

from backend import database
from backend.services import bank_import, csv_statement, qif_money_import
from backend.services.backup import create_backup
from backend.services.csv_statement import CsvMapping
from backend.services.errors import ValidationError
from backend.services.locale_detect import MONTH_FIRST, BankFileError, detect_encoding
from backend.services.ofx_parser import is_ofx
from backend.services.qif_parser import parse_qif_money, qif_date_order

logger = logging.getLogger(__name__)

# Mirrors the token pattern enforced by bank_import.commit_bank_import and
# qif_money_import.commit_money_import (copied, not imported, since each
# module's _TOKEN_RE is a private implementation detail, not a shared API).
_TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")

# One commit at a time: two requests for the same token (a retry, a second tab) would both read
# the cached file before either removed it, and write it twice. The second one now finds it gone.
_commit_lock = threading.Lock()

MAX_IMPORT_BYTES = 10 * 1024 * 1024
"""Largest statement analyzed (route and MCP tool): decades of one account stay far below."""
TOO_LARGE_MESSAGE = "Fichier trop volumineux : 10 Mo au maximum."

STALE_ANALYSIS_SECONDS = 24 * 3600
"""Age past which an unlock deletes a cached analysis that was never committed (purge_stale_analyses)."""


def is_money_dialect(raw_bytes: bytes) -> bool:
    """Tell whether a QIF file comes from a Microsoft Money export.

    Money exports start with an "Solde initial" (opening balance) record; bank QIF files do not.
    """
    encoding = detect_encoding(raw_bytes)
    records = parse_qif_money(raw_bytes.decode(encoding))
    return bool(records) and records[0]["is_opening_balance"]


def analyze_import(
    session: Session, account_id: int, filename: str, raw_bytes: bytes, csv_mapping: CsvMapping | None = None
) -> dict:
    """Parse an uploaded file and return its import preview, without writing transactions.

    OFX and CSV go to bank_import, Money QIF to qif_money_import, any other QIF to bank_import.
    The returned dict carries the token that commit_import expects. csv_mapping gives the columns of
    a CSV; without it they are remembered or guessed, and the answer says how ("csv" key).
    A file the parsers cannot read (a date written month first, an unknown date shape, a
    malformed amount...) raises ValueError deep in the parsers; it is turned into a
    ValidationError (422 with a message) because it is a fault of the file, not of the server.
    """
    try:
        if is_ofx(raw_bytes):
            return bank_import.analyze_bank_import(session, account_id, filename, raw_bytes)
        csv_statement.refuse_unreadable(filename or "", raw_bytes)
        if csv_statement.is_csv(raw_bytes):
            return _with_date_notice(
                bank_import.analyze_bank_import(session, account_id, filename, raw_bytes, csv_mapping)
            )
        if is_money_dialect(raw_bytes):
            result = qif_money_import.analyze_money_import(session, account_id, filename, raw_bytes)
        else:
            result = bank_import.analyze_bank_import(session, account_id, filename, raw_bytes)
        result["date_notice"] = qif_date_notice(raw_bytes)
        return result
    except BankFileError as exc:
        detail = f"Fichier illisible : {exc}"
        raise ValidationError(detail, detail) from exc
    except ValueError as exc:
        # The REST detail is shown as is by the Import page: it is written in French.
        detail = (
            f"Fichier illisible : {exc}. Dates acceptées : jour en premier (JJ/MM/AAAA, JJ/MM/AA, "
            "JJ/MM'AA) ou mois en premier (MM/JJ/AAAA), un seul format par fichier."
        )
        raise ValidationError(detail, detail) from exc


def analyze_csv_columns(session: Session, token: str, mapping: CsvMapping) -> dict:
    """Read an analyzed CSV again with the columns chosen by the user (bank_import.analyze_csv_columns)."""
    try:
        return _with_date_notice(bank_import.analyze_csv_columns(session, token, mapping))
    except ValueError as exc:
        detail = f"Fichier illisible : {exc}"
        raise ValidationError(detail, detail) from exc


def _with_date_notice(analysis: dict) -> dict:
    """Turn how the dates of a CSV were read into the notice of the preview."""
    order, ambiguous = analysis.pop("date_order"), analysis.pop("dates_ambiguous")
    return {**analysis, "date_notice": _date_notice(order, ambiguous)}


def qif_date_notice(raw_bytes: bytes) -> str | None:
    """French notice for the import preview about how the dates of a QIF file were read.

    None when the file proves day first (the usual French case, nothing to say). A file proven
    month first is imported as such and says so; a file that no date can settle is read day
    first, and the notice asks the user to check the dates of the preview before importing,
    since a wrong guess swaps day and month without any error.
    """
    return _date_notice(*qif_date_order(raw_bytes.decode(detect_encoding(raw_bytes))))


def _date_notice(order: str | None, ambiguous: bool) -> str | None:
    """The sentence for dates read month first, or readable both ways; None when there is nothing to check."""
    if order == MONTH_FIRST:
        return "Dates lues mois en premier (MM/JJ/AAAA, format américain) : vérifiez-les dans l'aperçu."
    if ambiguous:
        return (
            "Les dates de ce fichier peuvent se lire jour en premier ou mois en premier (aucun jour "
            "au-dessus de 12). Elles ont été lues jour en premier (JJ/MM/AAAA) : vérifiez-les dans "
            "l'aperçu avant d'importer."
        )
    return None


def commit_import(
    session: Session,
    token: str,
    include_lines: list[int] | None = None,
    edits: list[dict] | None = None,
) -> dict:
    # qif_money_import and bank_import share the same physical cache folder and
    # both cache bank-QIF/money-QIF uploads under a ".qif" extension, so a
    # "try money, fall back to bank on FileNotFoundError" approach would
    # find the *wrong* importer's meta+data files sitting in the same
    # directory and silently commit through the wrong code path (e.g. a bank
    # QIF token would satisfy qif_money_import's file-existence checks too).
    # Routing must instead read the cached meta and check for the "kind"
    # key, which only bank_import's meta JSON writes.
    #
    # Validate the token before building any filesystem path from it -- both
    # inner committers reject malformed tokens too, but that check must not
    # be the first line of defense, since we build and probe a path here
    # before either of them gets a chance to run.
    """Write the transactions of a previously analyzed file, identified by its token.

    Commits run one at a time (_commit_lock); a token is consumed by the first one.

    include_lines: preview positions of the probable duplicates to import anyway (bank files
    only; the Money QIF importer has no probable duplicates and ignores it).
    edits: category, transfer and memo corrections per preview position (bank files only, see
    bank_import._apply_line_edits; ignored for a Money QIF).
    Raises FileNotFoundError for a malformed or unknown token. A database backup is taken
    before any write. The importer is chosen from the cached meta file (see comments below).
    """
    with _commit_lock:
        if not _TOKEN_RE.match(token):
            raise FileNotFoundError(f"Unknown import token: {token}")

        meta_path = bank_import.cache_dir() / f"{token}.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"Unknown import token: {token}")

        # Back up the database after the token is known to be valid and before
        # any write. database paths are read at call time so tests can patch them.
        if database.DB_PATH.exists():
            create_backup(database.DB_PATH, database.BACKUPS_DIR)

        meta = json.loads(meta_path.read_text())
        if "kind" in meta:
            return bank_import.commit_bank_import(session, token, include_lines, edits)
        return qif_money_import.commit_money_import(session, token)


def discard_analysis(token: str) -> int:
    """Delete the cached files of an analysis that will not be committed; return how many were removed.

    Called by the Annuler button of the Import page and when a new analysis replaces the one on
    screen. Every file named <token>.* goes: the uploaded statement (.ofx, .qif or .csv) and its .json
    meta. A malformed token removes nothing (it could otherwise build a path outside the folder);
    an unknown or already committed token removes nothing either, which is not an error.
    """
    if not _TOKEN_RE.match(token):
        return 0
    folder = bank_import.cache_dir()
    if not folder.is_dir():
        return 0
    removed = 0
    for path in folder.glob(f"{token}.*"):
        if path.is_file():
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def purge_stale_analyses(
    max_age_seconds: float | None = STALE_ANALYSIS_SECONDS, now: float | None = None
) -> int:
    """Delete the cached analyses older than max_age_seconds (all of them when None); return how many.

    A cached file is the bank statement in clear (C-270). Commit and Annuler delete it; an
    analysis abandoned otherwise (screen left, window closed) is removed when the application
    locks and when the server starts (None), and at each unlock after a day, which leaves a
    preview still on screen time to be committed. A file that cannot be deleted (held by an
    antivirus) is left for the next time without stopping the others. now is for tests.
    """
    folder = bank_import.cache_dir()
    if not folder.is_dir():
        return 0
    limit = None
    if max_age_seconds is not None:
        limit = (time.time() if now is None else now) - max_age_seconds
    removed = 0
    for path in folder.iterdir():
        try:
            if path.is_file() and (limit is None or path.stat().st_mtime < limit):
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            logger.warning("Could not delete a cached import file", exc_info=True)
    return removed
