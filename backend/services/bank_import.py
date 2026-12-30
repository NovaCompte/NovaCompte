"""Bank statement import (bank QIF, OFX and CSV): analyze to a cached preview, then commit with categorization."""

import json
import logging
import os
import re
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from sqlmodel import Session, select

from backend import database
from backend.security.state import security_state
from backend.models import Account, Category, ImportBatch, Transaction
from backend.services import csv_statement, import_archive, suggestions_service
from backend.services.card_checks import sign_notice
from backend.services.categorizer import (
    Categorization,
    MatchInput,
    applicable_rules,
    closed_account_ids,
    categorize_with_source,
    feed_payee_memory,
    get_thresholds,
    load_active_rules,
)
from backend.services.classifier import get_model
from backend.services.dedup import (
    compute_dedup_hash,
    find_existing_external_ids,
    find_existing_hash_counts,
    find_mirrors_to_adopt,
    find_probable_duplicates,
    take_duplicate,
)
from backend.services.csv_statement import CsvMapping
from backend.services.locale_detect import detect_encoding
from backend.services.ofx_parser import decode_ofx, is_ofx, parse_ofx
from backend.services.payee_normalize import normalize_payee
from backend.services.qif_parser import parse_qif_money
from backend.services.reconciliation import normalize_cleared
from backend.services.suggestions_service import category_path
from backend.services.errors import NotFoundError, ValidationError
from backend.services.transfer_matcher import assign_transfer, link_bracket_transfers



def cache_dir() -> Path:
    """Return the folder that holds uploads waiting for their commit, read from the data folder at call time."""
    if database.DATA_DIR is None:
        raise database.DatabaseLocked()
    return database.DATA_DIR / "import_cache"


def imports_dir() -> Path:
    """Return the folder where committed import files are archived, read from the data folder at call time."""
    if database.IMPORTS_DIR is None:
        raise database.DatabaseLocked()
    return database.IMPORTS_DIR

_TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")

logger = logging.getLogger(__name__)

# Longest stem kept for an archived file: with the timestamp it stays far below the 255
# characters a file name may have.
_ARCHIVE_STEM_MAX = 100


def _safe_filename(filename: str) -> str:
    """File name kept for the imports folder: the base name only, or import.dat when it could escape the folder."""
    name = Path(filename).name
    if not name or name in (".", "..") or re.search(r"[\\/]", name):
        return "import.dat"
    return name[:_ARCHIVE_STEM_MAX] + Path(name).suffix[:10] if len(name) > _ARCHIVE_STEM_MAX else name


def archive_import_file(source: Path, folder: Path, filename: str) -> None:
    """Keep an encrypted copy of a committed import file in `folder`, then delete the cached file.

    Called after the operations are committed: an error here (file held by a sync client, disk
    full, application locked meanwhile) is logged, never raised, since it would tell the user
    the import failed when it is done. The cached file is deleted even when no copy could be
    written: a statement never stays in clear (C-270), and the user still has the original.
    """
    try:
        _write_copy(source.read_bytes(), folder, filename)
    except (OSError, database.DatabaseLocked):
        logger.warning("Could not archive the imported file", exc_info=True)
    try:
        source.unlink(missing_ok=True)
    except OSError:  # removed at the next lock or start (purge_stale_analyses)
        logger.warning("Could not delete the cached import file", exc_info=True)


def _write_copy(data: bytes, folder: Path, filename: str) -> None:
    """Write the encrypted copy of data as <timestamp>_<filename>.enc, whole or not at all."""
    content = import_archive.encrypt(data, security_state.current_key())
    folder.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = folder / f"{timestamp}_{_safe_filename(filename)}{import_archive.SUFFIX}"
    staging = target.with_name(target.name + ".part")
    try:
        staging.write_bytes(content)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def _line_categorizer(session: Session, account_id: int) -> Callable[..., Categorization]:
    """Rules, classifier model and thresholds are loaded once per file, not per line.

    Transfer rules aimed at the imported account itself, or at a closed account, are dropped
    so that the preview and the commit agree and lower priority rules can still apply.
    """
    rules = applicable_rules(load_active_rules(session), account_id, closed_account_ids(session))
    model = get_model(session)
    thresholds = get_thresholds(session)

    def categorize(
        normalized_payee: str, raw_payee: str, memo: str | None, amount: float
    ) -> Categorization:
        """Categorization of one line with the rules, model and thresholds loaded for the file."""
        item = MatchInput(
            account_id=account_id,
            normalized_payee=normalized_payee,
            raw_payee=raw_payee,
            memo=memo,
            amount=amount,
        )
        return categorize_with_source(
            session, item, rules=rules, model=model, thresholds=thresholds
        )

    return categorize


def _category_labeler(session: Session) -> Callable[[Categorization], str | None]:
    """Label of the category a preview line will get, for the Category column of the Import page.

    "Parent > Child" for a category, "Virement : <account>" for a transfer rule, None when
    the line stays uncategorized. Categories and accounts are loaded once per file. Distinct
    from category_path, which is the bank's own category of the file (never stored).
    """
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    account_names = {account.id: account.name for account in session.exec(select(Account)).all()}

    def label(result: Categorization) -> str | None:
        """Category label of a line: "Parent > Child", "Virement : <account>" or None."""
        if result.transfer_account_id is not None:
            return f"Virement : {account_names.get(result.transfer_account_id, '?')}"
        category = categories.get(result.category_id) if result.category_id is not None else None
        return category_path(category, categories) if category else None

    return label


def _category_fields(result: Categorization) -> dict:
    """Preview-line fields of a categorization result (category, source, confidence, suggestion, transfer target)."""
    return {
        "category_id": result.category_id,
        # Set when the winning rule targets a transfer: applied after the batch is saved.
        "transfer_account_id": result.transfer_account_id,
        "category_source": result.source,
        "confidence": result.confidence,
        "suggested_category_id": result.suggested_category_id,
        "suggested_confidence": result.suggested_confidence,
    }


def _build_qif_bank_lines(session: Session, account_id: int, records: list[dict]) -> list[dict]:
    """Preview lines of a bank QIF or CSV: duplicate flag, normalized payee and cleared status, auto-categorization.

    A CSV has no unique id per operation either: both formats share the fingerprint, so a statement
    already imported as a QIF is recognized in CSV when the bank writes the same label.
    """
    # QIF fingerprint dedup (compute_dedup_hash/find_existing_hashes) and OFX
    # FITID dedup (find_existing_external_ids, see _build_ofx_lines below)
    # are independent mechanisms that never cross-reference each other. If
    # the same account is imported once as QIF and once as OFX, every
    # transaction will be imported twice. This is a deliberate scope
    # boundary of Phase 6, not a bug -- see the plan's Global Constraints.
    existing_hashes = find_existing_hash_counts(session, account_id)
    categorize = _line_categorizer(session, account_id)
    label = _category_labeler(session)
    lines = []
    for record in records:
        if record["is_opening_balance"]:
            continue

        dedup_hash = compute_dedup_hash(account_id, record["date"], record["amount"], record["raw_payee"])
        normalized_payee = normalize_payee(record["raw_payee"])
        result = categorize(normalized_payee, record["raw_payee"], record["memo"], record["amount"])
        lines.append(
            {
                "dedup_hash": dedup_hash,
                "external_id": None,
                "date": record["date"].isoformat(),
                "amount": record["amount"],
                "payee": record["raw_payee"],
                "memo": record["memo"],
                "cleared_status": normalize_cleared(record["cleared_status"]),
                # Bank categories (the QIF "L" field / OFX has none at all)
                "category_path": None,
                "category_label": label(result),
                **_category_fields(result),
                # Transfer detection is Phase 8 -- still a deliberate scope
                # boundary, unrelated to categorization.
                "is_transfer": result.transfer_account_id is not None,
                "transfer_target": None,
                "is_split": False,
                "splits": [],
                "is_duplicate": take_duplicate(existing_hashes, dedup_hash),
                "is_uncategorized": result.category_id is None and result.transfer_account_id is None,
            }
        )
    find_mirrors_to_adopt(session, account_id, lines)
    find_probable_duplicates(session, account_id, lines)
    return lines


def _build_ofx_lines(session: Session, account_id: int, transactions: list[dict]) -> list[dict]:
    """Preview lines of an OFX file: FITID duplicate flag, normalized payee and auto-categorization."""
    # See the comment in _build_qif_bank_lines above: this FITID-based dedup
    # and QIF's fingerprint-based dedup are independent and do not
    # cross-reference each other, by design for this phase.
    existing_external_ids = find_existing_external_ids(session, account_id)
    # A line without FITID (the specification requires one, some files miss it) falls back on
    # the QIF fingerprint, so reading the same file again does not import it twice.
    existing_hashes = find_existing_hash_counts(session, account_id)
    categorize = _line_categorizer(session, account_id)
    label = _category_labeler(session)
    lines = []
    for txn in transactions:
        normalized_payee = normalize_payee(txn["name"])
        dedup_hash = None
        if txn["fitid"] is None:
            dedup_hash = compute_dedup_hash(account_id, txn["date"], txn["amount"], txn["name"])
            is_duplicate = take_duplicate(existing_hashes, dedup_hash)
        else:
            is_duplicate = txn["fitid"] in existing_external_ids
        result = categorize(normalized_payee, txn["name"], txn["memo"], txn["amount"])
        lines.append(
            {
                "dedup_hash": dedup_hash,
                "external_id": txn["fitid"],
                "date": txn["date"].isoformat(),
                "amount": txn["amount"],
                "payee": txn["name"],
                "memo": txn["memo"],
                "cleared_status": None,
                # OFX has no category field at all; transfer detection is
                # still Phase 8, a scope boundary unrelated to categorization.
                "category_path": None,
                "category_label": label(result),
                **_category_fields(result),
                "is_transfer": result.transfer_account_id is not None,
                "transfer_target": None,
                "is_split": False,
                "splits": [],
                "is_duplicate": is_duplicate,
                "is_uncategorized": result.category_id is None and result.transfer_account_id is None,
            }
        )
    find_mirrors_to_adopt(session, account_id, lines)
    find_probable_duplicates(session, account_id, lines)
    return lines


def _summarize(lines: list[dict]) -> dict:
    """Counters of the import preview: total, new, duplicates, probable_duplicates, mirrors, uncategorized, transfers.

    new leaves out exact and probable duplicates (not imported by default) and the lines that
    take the place of a transfer mirror created by the app (mirrors, see find_mirrors_to_adopt).
    """
    return {
        "total": len(lines),
        "new": sum(
            1
            for line in lines
            if not line["is_duplicate"] and not line["is_probable_duplicate"] and not line["mirror_of"]
        ),
        "duplicates": sum(1 for line in lines if line["is_duplicate"]),
        "probable_duplicates": sum(1 for line in lines if line["is_probable_duplicate"]),
        "mirrors": sum(1 for line in lines if line["mirror_of"]),
        "uncategorized": sum(1 for line in lines if line["is_uncategorized"]),
        "transfers": sum(1 for line in lines if line["is_transfer"]),
    }


_EXTENSIONS = {"ofx": ".ofx", "csv": ".csv", "qif_bank": ".qif"}
"""Extension of the cached file for each kind written in the meta file."""


def _analyze_csv(session: Session, account_id: int, raw_bytes: bytes, chosen: CsvMapping | None) -> dict:
    """Preview fields of a CSV statement: lines, summary, dates to check, balance and "csv" (its columns).

    The columns are those chosen by the user, else those of the last file of the same layout, else
    guessed. No line is returned while the columns are unknown, or while the file holds several
    accounts and none was chosen: importing two accounts into one cannot be undone line by line.
    """
    table = csv_statement.read_table(raw_bytes)
    origin = "chosen"
    mapping = chosen
    if mapping is not None and max(mapping.columns()) >= table.width:
        raise ValidationError("Colonne inconnue dans ce fichier.")
    if mapping is None:
        mapping = csv_statement.remembered_mapping(session, table)
        origin = "remembered"
    if mapping is None:
        mapping, sure = csv_statement.guess_mapping(table)
        origin = "missing" if mapping is None else "guessed" if sure else "doubtful"

    accounts = csv_statement.account_values(table, mapping)
    several = len(accounts) > 1 and mapping.account_value not in accounts
    reading = None
    if mapping is not None and not several:
        reading = csv_statement.read_operations(table, mapping)
    lines = _build_qif_bank_lines(session, account_id, reading.records) if reading else []
    return {
        "sign_notice": sign_notice(session, account_id, lines, is_csv=True),
        "summary": _summarize(lines),
        "lines": lines,
        "ledger_balance": reading.closing_balance if reading else None,
        "ledger_balance_date": reading.closing_date.isoformat() if reading and reading.closing_date else None,
        "date_order": reading.date_order if reading else None,
        "dates_ambiguous": reading.dates_ambiguous if reading else False,
        "csv": csv_statement.describe(table, mapping, reading, origin),
    }


def _write_meta(token: str, meta: dict) -> None:
    """Write the meta file of an analysis, which commit_bank_import reads back."""
    (cache_dir() / f"{token}.json").write_text(json.dumps(meta))


def _csv_result(token: str, meta: dict, analysis: dict) -> dict:
    """Answer of a CSV analysis; the columns used are kept in its meta file for the commit."""
    ready = bool(analysis["lines"])
    _write_meta(token, {**meta, "mapping": analysis["csv"]["mapping"] if ready else None})
    return {"token": token, "filename": meta["filename"], **analysis}


def analyze_csv_columns(session: Session, token: str, mapping: CsvMapping) -> dict:
    """Read a CSV already analyzed again, with the columns the user chose; same token, new preview.

    Raises FileNotFoundError for an unknown token or one that is not a CSV.
    """
    if not _TOKEN_RE.match(token):
        raise FileNotFoundError(f"Unknown import token: {token}")
    meta_path = cache_dir() / f"{token}.json"
    data_path = cache_dir() / f"{token}.csv"
    if not meta_path.exists() or not data_path.exists():
        raise FileNotFoundError(f"Unknown import token: {token}")
    meta = json.loads(meta_path.read_text())
    return _csv_result(token, meta, _analyze_csv(session, meta["account_id"], data_path.read_bytes(), mapping))


def analyze_bank_import(
    session: Session, account_id: int, filename: str, raw_bytes: bytes, csv_mapping: CsvMapping | None = None
) -> dict:
    """Parse a bank file (OFX, QIF or CSV) for an account and return its preview, without writing operations.

    The file and its meta data are cached under a token that commit_bank_import replays. Each
    line carries its duplicate flag, the category it will get (category_label) and the
    transfer target of a winning transfer rule. An OFX also gives the bank's ledger balance, a CSV
    too when its balance column proves the amounts. csv_mapping: columns of a CSV, found when None.
    sign_notice: what to check when a card statement seems to write its purchases as incomes, or None.
    """
    ledger_balance = None
    ledger_balance_date = None

    if is_ofx(raw_bytes):
        kind = "ofx"
        text, encoding = decode_ofx(raw_bytes)
        ofx_data = parse_ofx(text)
        lines = _build_ofx_lines(session, account_id, ofx_data["transactions"])
        ledger_balance = ofx_data["ledger_balance"]
        ledger_balance_date = ofx_data["ledger_balance_date"].isoformat() if ofx_data["ledger_balance_date"] else None
    elif csv_statement.is_csv(raw_bytes):
        analysis = _analyze_csv(session, account_id, raw_bytes, csv_mapping)
        token = uuid.uuid4().hex
        cache_dir().mkdir(parents=True, exist_ok=True)
        (cache_dir() / f"{token}.csv").write_bytes(raw_bytes)
        encoding = csv_statement.read_table(raw_bytes).encoding
        return _csv_result(
            token, {"account_id": account_id, "filename": filename, "encoding": encoding, "kind": "csv"}, analysis
        )
    else:
        kind = "qif_bank"
        encoding = detect_encoding(raw_bytes)
        records = parse_qif_money(raw_bytes.decode(encoding))
        lines = _build_qif_bank_lines(session, account_id, records)

    token = uuid.uuid4().hex
    cache_dir().mkdir(parents=True, exist_ok=True)
    (cache_dir() / f"{token}{_EXTENSIONS[kind]}").write_bytes(raw_bytes)
    _write_meta(token, {"account_id": account_id, "filename": filename, "encoding": encoding, "kind": kind})

    result = {
        "token": token,
        "filename": filename,
        "summary": _summarize(lines),
        "lines": lines,
        "sign_notice": sign_notice(session, account_id, lines, is_csv=False),
    }
    if kind == "ofx":
        result["ledger_balance"] = ledger_balance
        result["ledger_balance_date"] = ledger_balance_date
    return result


def _check_transfer_target(session: Session, account_id: int, target_account_id: object) -> None:
    """Refuse a transfer target typed in the preview before anything is written.

    Unlike a rule's transfer (silently left ordinary when its target is unusable), a target the
    user just picked must exist, be open and differ from the imported account: otherwise the
    line would be imported as an ordinary operation without the user noticing.
    Raises ValidationError.
    """
    target = session.get(Account, target_account_id) if isinstance(target_account_id, int) else None
    if target is None:
        raise ValidationError(f"Compte de virement inconnu : {target_account_id}")
    if target.is_closed:
        raise ValidationError(f"Le compte {target.name} est clos : pas de virement vers lui")
    if target.id == account_id:
        raise ValidationError("Un virement ne peut pas viser le compte importé")


def _apply_line_edits(
    session: Session, account_id: int, lines: list[dict], edits: list[dict] | None
) -> set[int]:
    """Apply the user's corrections from the preview to the rebuilt lines, in place.

    Each edit is {"position": int, "category_id"?: int | None, "transfer_account_id"?: int,
    "memo"?: str | None}; a key that is absent leaves that field as analyzed. A chosen category
    (or None for "sans categorie") replaces the automatic result, so the line loses its transfer
    rule and its classifier suggestion and is marked "manual". A chosen transfer account makes
    the line a transfer to that account after the batch is saved (linked to the other side or
    left pending, like a transfer rule); it takes precedence over category_id when both are sent.
    The memo is stripped, an empty one becomes None.
    Returns the positions whose category the user chose, to feed the payee memory once the
    transactions exist. Raises ValidationError for a position outside the file, an unknown
    category or an unusable transfer account, before anything is written.
    """
    chosen: set[int] = set()
    for edit in edits or []:
        position = edit.get("position")
        if not isinstance(position, int) or not 0 <= position < len(lines):
            raise ValidationError(f"Ligne d'import inconnue : {position}")
        line = lines[position]
        if edit.get("transfer_account_id") is not None:
            target_account_id = edit["transfer_account_id"]
            _check_transfer_target(session, account_id, target_account_id)
            # A transfer carries no category: same shape as a line won by a transfer rule.
            line["transfer_account_id"] = target_account_id
            line["category_id"] = None
            line["category_source"] = None
            line["suggested_category_id"] = None
            line["suggested_confidence"] = None
        elif "category_id" in edit:
            category_id = edit["category_id"]
            if category_id is not None and session.get(Category, category_id) is None:
                raise ValidationError(f"Catégorie inconnue : {category_id}")
            line["category_id"] = category_id
            line["category_source"] = "manual" if category_id is not None else None
            line["transfer_account_id"] = None
            line["suggested_category_id"] = None
            line["suggested_confidence"] = None
            if category_id is not None:
                chosen.add(position)
        if "memo" in edit:
            memo = (edit["memo"] or "").strip()
            line["memo"] = memo or None
    return chosen


def _adopt_mirror(session: Session, line: dict) -> None:
    """Give a transfer mirror the bank's data of the preview line that matches it (I-034); does not commit.

    The mirror keeps its id, its link to the other side and its transfer state (no category);
    it takes the line's date, payee, cleared status, fingerprint and FITID, so the next import
    of the same statement sees it as an exact duplicate. The line's memo replaces the mirror's
    only when the line has one. import_batch_id stays empty on purpose: undoing the batch
    deletes its operations, and it must not take away one side of a transfer that existed
    before the import.
    """
    mirror = session.get(Transaction, line["mirror_of"]["id"])
    mirror.date = date.fromisoformat(line["date"])
    mirror.raw_payee = line["payee"]
    mirror.payee = line["payee"]
    mirror.normalized_payee = normalize_payee(line["payee"])
    if line["memo"]:
        mirror.memo = line["memo"]
    mirror.cleared_status = line["cleared_status"]
    mirror.dedup_hash = line["dedup_hash"]
    mirror.external_id = line["external_id"]
    mirror.updated_at = datetime.now(timezone.utc)
    session.add(mirror)


def commit_bank_import(
    session: Session,
    token: str,
    include_lines: list[int] | None = None,
    edits: list[dict] | None = None,
) -> dict:
    """Save the analyzed bank file (QIF, OFX or CSV) as a new import batch, then link transfers.

    Exact duplicates are always skipped. Probable duplicates (see dedup.find_probable_duplicates)
    are skipped too, except those whose position in the preview lines is in include_lines: the
    user ticked "Importer quand meme" for them. The lines are rebuilt from the cached file, so
    positions are those of the preview as long as the account did not change in between. edits
    are the category, transfer and memo corrections typed in the preview (see _apply_line_edits); a
    category chosen there feeds the payee memory like a manual choice. After the batch is saved, pending transfers are linked to their
    counterparts, lines whose rule targets a transfer account become transfers (unless already
    linked above), and classifier suggestions are proposed. Returns the batch id and a summary.
    """
    if not _TOKEN_RE.match(token):
        raise FileNotFoundError(f"Unknown import token: {token}")

    meta_path = cache_dir() / f"{token}.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"Unknown import token: {token}")

    meta = json.loads(meta_path.read_text())
    account_id = meta["account_id"]
    filename = meta["filename"]
    encoding = meta["encoding"]
    kind = meta["kind"]
    data_path = cache_dir() / f"{token}{_EXTENSIONS[kind]}"
    raw_bytes = data_path.read_bytes()

    if kind == "ofx":
        ofx_data = parse_ofx(decode_ofx(raw_bytes)[0])
        lines = _build_ofx_lines(session, account_id, ofx_data["transactions"])
    elif kind == "csv":
        if not meta.get("mapping"):
            raise ValidationError("Choisissez d'abord les colonnes du fichier CSV.")
        table = csv_statement.read_table(raw_bytes)
        mapping = CsvMapping.model_validate(meta["mapping"])
        lines = _build_qif_bank_lines(session, account_id, csv_statement.read_operations(table, mapping).records)
        csv_statement.remember_mapping(session, table, mapping)
    else:
        records = parse_qif_money(raw_bytes.decode(encoding))
        lines = _build_qif_bank_lines(session, account_id, records)
    chosen_categories = _apply_line_edits(session, account_id, lines, edits)

    batch = ImportBatch(
        account_id=account_id,
        filename=filename,
        format={"ofx": "OFX", "csv": "CSV"}.get(kind, "QIF"),
        detected_locale=None,
        detected_encoding=encoding,
        count_total=len(lines),
    )
    session.add(batch)
    session.flush()

    forced = set(include_lines or [])
    count_new = 0
    count_duplicates = 0
    count_probable = 0
    count_mirrors = 0
    count_uncategorized = 0
    to_suggest: list[tuple[Transaction, dict]] = []
    to_transfer: list[tuple[Transaction, int]] = []

    for position, line in enumerate(lines):
        if line["is_duplicate"]:
            count_duplicates += 1
            continue
        if line["is_probable_duplicate"] and position not in forced:
            count_probable += 1
            continue
        if line["mirror_of"] and position not in forced:
            _adopt_mirror(session, line)
            count_mirrors += 1
            continue

        transaction = Transaction(
            account_id=account_id,
            date=date.fromisoformat(line["date"]),
            amount=line["amount"],
            raw_payee=line["payee"],
            payee=line["payee"],
            normalized_payee=normalize_payee(line["payee"]),
            memo=line["memo"],
            category_id=line["category_id"],
            category_source=line["category_source"],
            is_split=False,
            is_transfer=False,
            transfer_target_name=None,
            cleared_status=line["cleared_status"],
            import_batch_id=batch.id,
            external_id=line["external_id"],
            dedup_hash=line["dedup_hash"],
        )
        session.add(transaction)
        if position in chosen_categories:
            feed_payee_memory(session, transaction.normalized_payee, line["category_id"])
        if line["suggested_category_id"] is not None:
            to_suggest.append((transaction, line))
        if line["transfer_account_id"] is not None:
            to_transfer.append((transaction, line["transfer_account_id"]))
        elif line["category_id"] is None:
            count_uncategorized += 1
        count_new += 1

    batch.count_new = count_new
    # The batch keeps one duplicate counter: exact and probable duplicates left out alike.
    batch.count_duplicates = count_duplicates + count_probable
    batch.count_uncategorized = count_uncategorized
    session.add(batch)
    session.commit()
    session.refresh(batch)
    link_bracket_transfers(session)
    # Rules that target a transfer: link to the other side if it exists, else wait for it.
    # A rule aimed at the account being imported (or a closed one) leaves the line ordinary.
    for transaction, target_account_id in to_transfer:
        if transaction.is_transfer:
            continue  # already linked above to a pending operation of the other account
        try:
            assign_transfer(session, transaction.id, target_account_id, commit=False)
        except (NotFoundError, ValidationError):
            continue
    session.commit()
    # After linking, so propose() refuses rows that just became transfers.
    suggested_count = 0
    if to_suggest:
        proposed = suggestions_service.propose(
            session,
            [
                suggestions_service.classifier_item(
                    transaction.id, line["suggested_category_id"], line["suggested_confidence"]
                )
                for transaction, line in to_suggest
            ],
            source="classifier",
        )
        suggested_count = len(proposed["accepted"])

    archive_import_file(data_path, imports_dir(), filename)
    meta_path.unlink(missing_ok=True)

    return {
        "import_batch_id": batch.id,
        "summary": {
            "total": len(lines),
            "new": count_new,
            "duplicates": count_duplicates,
            "probable_duplicates": count_probable,
            "mirrors": count_mirrors,
            "uncategorized": count_uncategorized,
        },
        "suggested_count": suggested_count,
    }
