"""Microsoft Money QIF import: analyze to a cached preview, then commit with categories, splits and transfers."""

import json
import re
import uuid
from datetime import date
from pathlib import Path
from typing import Optional

from sqlmodel import Session

from backend import database
from backend.models import ImportBatch, Transaction, TransactionSplit
from backend.services.categorizer import feed_payee_memory
from backend.services.category_resolver import resolve_category_path
from backend.services.dedup import compute_dedup_hash, find_existing_hash_counts, take_duplicate
from backend.services.locale_detect import detect_encoding
from backend.services.payee_normalize import normalize_payee
from backend.services.qif_parser import parse_qif_money
from backend.services.reconciliation import normalize_cleared
from backend.services.transfer_matcher import link_bracket_transfers
from backend.services import bank_import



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


def _decode(raw_bytes: bytes) -> tuple[str, str]:
    """Text of a QIF file and the encoding found (UTF-8, else Windows cp1252)."""
    encoding = detect_encoding(raw_bytes)
    return raw_bytes.decode(encoding), encoding


def _build_preview_lines(session: Session, account_id: int, records: list[dict]) -> list[dict]:
    """Preview lines of a Money QIF: category resolved by path, normalized cleared status, transfer and duplicate flags."""
    existing_hashes = find_existing_hash_counts(session, account_id)
    lines = []

    for record in records:
        if record["is_opening_balance"]:
            continue

        dedup_hash = compute_dedup_hash(account_id, record["date"], record["amount"], record["raw_payee"])
        is_duplicate = take_duplicate(existing_hashes, dedup_hash)

        splits_preview = [
            {
                "category_path": split["category_path"],
                "category_id": resolve_category_path(session, split["category_path"]),
                "amount": split["amount"],
            }
            for split in record["splits"]
        ]

        category_id: Optional[int] = None
        if not record["splits"] and not record["transfer_target"]:
            category_id = resolve_category_path(session, record["category_path"])

        lines.append(
            {
                "dedup_hash": dedup_hash,
                "date": record["date"].isoformat(),
                "amount": record["amount"],
                "payee": record["raw_payee"],
                "memo": record["memo"],
                "cleared_status": normalize_cleared(record["cleared_status"]),
                "category_path": record["category_path"],
                "category_id": category_id,
                "is_transfer": record["transfer_target"] is not None,
                "transfer_target": record["transfer_target"],
                "is_split": len(record["splits"]) > 0,
                "splits": splits_preview,
                "is_duplicate": is_duplicate,
                "is_uncategorized": (
                    category_id is None and not record["splits"] and not record["transfer_target"]
                ),
            }
        )

    return lines


def _summarize(lines: list[dict]) -> dict:
    """Counters of the import preview: total, new, duplicates, uncategorized and transfers."""
    return {
        "total": len(lines),
        "new": sum(1 for line in lines if not line["is_duplicate"]),
        "duplicates": sum(1 for line in lines if line["is_duplicate"]),
        "uncategorized": sum(1 for line in lines if line["is_uncategorized"]),
        "transfers": sum(1 for line in lines if line["is_transfer"]),
    }


def analyze_money_import(session: Session, account_id: int, filename: str, raw_bytes: bytes) -> dict:
    """Parse a QIF exported by Microsoft Money for an account and return its preview, without writing operations.

    The file is cached under a token that commit_money_import replays; Money categories are
    matched to the category tree.
    """
    text, encoding = _decode(raw_bytes)
    records = parse_qif_money(text)
    lines = _build_preview_lines(session, account_id, records)

    token = uuid.uuid4().hex
    cache_dir().mkdir(parents=True, exist_ok=True)
    (cache_dir() / f"{token}.qif").write_bytes(raw_bytes)
    (cache_dir() / f"{token}.json").write_text(
        json.dumps({"account_id": account_id, "filename": filename, "encoding": encoding})
    )

    return {"token": token, "filename": filename, "summary": _summarize(lines), "lines": lines}


def commit_money_import(session: Session, token: str) -> dict:
    """Write the operations of an analyzed Money QIF as a new import batch, then link the transfers.

    Raises FileNotFoundError for a malformed or unknown token. Duplicates are skipped; the
    file is kept encrypted in the imports folder and its cache removed.
    """
    if not _TOKEN_RE.match(token):
        raise FileNotFoundError(f"Unknown import token: {token}")

    meta_path = cache_dir() / f"{token}.json"
    qif_path = cache_dir() / f"{token}.qif"
    if not meta_path.exists() or not qif_path.exists():
        raise FileNotFoundError(f"Unknown import token: {token}")

    meta = json.loads(meta_path.read_text())
    account_id = meta["account_id"]
    filename = meta["filename"]
    raw_bytes = qif_path.read_bytes()

    text, encoding = _decode(raw_bytes)
    records = parse_qif_money(text)
    lines = _build_preview_lines(session, account_id, records)

    batch = ImportBatch(
        account_id=account_id,
        filename=filename,
        format="QIF",
        detected_locale="FR",
        detected_encoding=encoding,
        count_total=len(lines),
    )
    session.add(batch)
    session.flush()

    count_new = 0
    count_duplicates = 0
    count_uncategorized = 0

    for line in lines:
        if line["is_duplicate"]:
            count_duplicates += 1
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
            category_source="import" if line["category_id"] is not None else None,
            is_split=line["is_split"],
            is_transfer=line["is_transfer"],
            transfer_target_name=line["transfer_target"],
            cleared_status=line["cleared_status"],
            import_batch_id=batch.id,
            dedup_hash=line["dedup_hash"],
        )
        session.add(transaction)
        session.flush()

        if line["is_split"]:
            for split in line["splits"]:
                session.add(
                    TransactionSplit(
                        transaction_id=transaction.id,
                        category_id=split["category_id"],
                        amount=split["amount"],
                    )
                )
        elif line["category_id"] is not None:
            # Split transactions have no single representative category, so
            # they never feed payee_memory (see Global Constraints).
            feed_payee_memory(session, transaction.normalized_payee, line["category_id"])

        if line["is_uncategorized"]:
            count_uncategorized += 1
        count_new += 1

    batch.count_new = count_new
    batch.count_duplicates = count_duplicates
    batch.count_uncategorized = count_uncategorized
    session.add(batch)
    session.commit()
    session.refresh(batch)
    link_bracket_transfers(session)

    # Same archiving as a bank file.
    bank_import.archive_import_file(qif_path, imports_dir(), filename)
    meta_path.unlink(missing_ok=True)

    return {
        "import_batch_id": batch.id,
        "summary": {
            "total": len(lines),
            "new": count_new,
            "duplicates": count_duplicates,
            "uncategorized": count_uncategorized,
        },
    }
