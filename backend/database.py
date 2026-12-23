"""SQLite engine, sessions and the idempotent startup migrations run by init_db."""

import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

import backend.models  # noqa: F401  (registers table metadata on SQLModel.metadata)
from backend import app_settings, platforms
from backend.security import sqlcipher
from backend.services.errors import NewerDatabaseError

DATA_ROOT: Path | None = app_settings.read_data_dir()
"""The data folder chosen by the user (read from the settings file at load), or None while none is set."""
DATA_DIR: Path | None = DATA_ROOT / "data" if DATA_ROOT else None
BACKUPS_DIR: Path | None = DATA_ROOT / "backups" if DATA_ROOT else None
IMPORTS_DIR: Path | None = DATA_ROOT / "imports" if DATA_ROOT else None
LOGS_DIR: Path | None = DATA_ROOT / "logs" if DATA_ROOT else None
DB_PATH: Path | None = DATA_DIR / "newmoney.db" if DATA_DIR else None


class DatabaseLocked(Exception):
    """Raised when the database is used while the application is locked (no engine, no key)."""


class DataFolderMissing(DatabaseLocked):
    """Raised when the chosen data folder does not exist (external disk unplugged, network share off)."""


FOLDER_CHECK_SECONDS = 2.0
"""How long the lock state and the route guard reuse a check of the data folder (see data_folder_missing)."""
_folder_check_lock = threading.Lock()
_folder_check: tuple[Path, float, bool] | None = None
"""Last check of the data folder: the folder, when (time.monotonic) and whether it was missing."""


def data_folder_missing(max_age: float = 0.0) -> bool:
    """Tell whether a data folder is set but absent. Nothing may then be created in its place.

    With max_age > 0, a check of the same folder made less than max_age seconds ago is reused:
    the lock state is read on every request and an offline network share can take seconds to
    answer. Code that creates files always checks afresh (max_age 0).
    """
    global _folder_check
    root = DATA_ROOT
    if root is None:
        return False
    with _folder_check_lock:
        previous = _folder_check
    if max_age > 0 and previous is not None and previous[0] == root and time.monotonic() - previous[1] < max_age:
        return previous[2]
    missing = not root.is_dir()
    with _folder_check_lock:
        _folder_check = (root, time.monotonic(), missing)
    return missing


def require_data_folder() -> None:
    """Raise DatabaseLocked when no data folder is chosen, DataFolderMissing when it is absent.

    Used as a route dependency, so a route that reads the data paths never meets None or a
    missing folder (the application answers 423, as when it is locked). It reuses a recent
    check like the lock state (FOLDER_CHECK_SECONDS); creating files checks afresh.
    """
    if DATA_ROOT is None:
        raise DatabaseLocked()
    if data_folder_missing(FOLDER_CHECK_SECONDS):
        raise DataFolderMissing()


def create_db_engine(db_path: Path | None, key: bytes, hide_parameters: bool = False) -> Engine:
    """Build an engine whose every connection is opened through SQLCipher with the raw key.

    Raises DatabaseLocked when db_path is None (no data folder chosen yet), and
    DataFolderMissing when db_path lies in the chosen data folder and that folder is absent:
    creating the missing folders would put an empty database in place of the user's one.

    The file URL keeps SQLAlchemy's file-database pool selection; the creator replaces the
    stdlib sqlite3 connect. check_same_thread stays False because FastAPI runs sync routes
    in a thread pool. hide_parameters keeps the bound values out of SQLAlchemy's error texts
    (the Money import's rebuild: its rows are the user's data and its errors are logged).
    """
    if db_path is None:
        raise DatabaseLocked()
    if DATA_ROOT is not None and db_path.is_relative_to(DATA_ROOT) and data_folder_missing():
        raise DataFolderMissing()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(
        f"sqlite:///{db_path}",
        creator=lambda: sqlcipher.connect(db_path, key, check_same_thread=False),
        hide_parameters=hide_parameters,
    )


def migrate_transaction_splits_category_id_nullable(engine: Engine) -> None:
    """One-time startup migration: pre-existing databases created before
    TransactionSplit.category_id became nullable still have a NOT NULL
    column, since SQLModel.metadata.create_all() never alters existing
    tables. Detect that case and rebuild the table with the correct
    nullable schema, preserving all existing data.
    """
    with engine.connect() as conn:
        # Check for evidence of a previously interrupted migration FIRST,
        # unconditionally -- before even looking at whether
        # transaction_splits itself exists or is already nullable. This
        # matters because the most dangerous failure mode is one where the
        # RENAME step committed but the rebuild never got as far as
        # recreating transaction_splits: in that state transaction_splits
        # doesn't exist at all, and if the "table doesn't exist" branch
        # below ran first, it would return early believing
        # create_all() will just create a fresh table -- silently
        # orphaning the real data sitting in transaction_splits_old.
        old_table_info = conn.exec_driver_sql(
            "PRAGMA table_info(transaction_splits_old)"
        ).fetchall()
        if old_table_info:
            raise RuntimeError(
                "A 'transaction_splits_old' table already exists. This "
                "indicates a previous run of the transaction_splits "
                "nullable-category_id migration was interrupted partway "
                "through and did not complete. Refusing to proceed "
                "automatically to avoid data loss. Please inspect the "
                "'transaction_splits_old' and 'transaction_splits' tables "
                "in the database manually, recover any data from "
                "'transaction_splits_old' as needed, then drop it before "
                "restarting the application."
            )

        table_info = conn.exec_driver_sql(
            "PRAGMA table_info(transaction_splits)"
        ).fetchall()

        if not table_info:
            # Table doesn't exist yet; create_all() will create it correctly.
            return

        category_id_column = next(
            (row for row in table_info if row[1] == "category_id"), None
        )
        if category_id_column is None or category_id_column[3] == 0:
            # Column missing (unexpected) or already nullable; nothing to do.
            return

    # Perform the rebuild as a single manually-controlled SQLite
    # transaction. SQLAlchemy's pysqlite driver (in its default "legacy"
    # transactional mode) issues an implicit COMMIT around DDL statements
    # such as CREATE TABLE / DROP TABLE / ALTER TABLE ... RENAME, so
    # conn.rollback() cannot undo them once executed. To get real
    # atomicity we bypass that behavior entirely: open a raw DBAPI
    # (sqlite3) connection, explicitly issue "BEGIN IMMEDIATE", run every
    # statement of the rebuild inside that one SQLite transaction, and
    # COMMIT/ROLLBACK it ourselves.
    raw_conn = engine.raw_connection()
    try:
        # Put the underlying sqlite3 DBAPI connection into autocommit mode
        # (isolation_level=None) so it never issues its own implicit BEGIN
        # around DML statements; we drive the transaction entirely by hand
        # below with explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK.
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "ALTER TABLE transaction_splits RENAME TO transaction_splits_old"
            )
            cursor.execute(
                """
                CREATE TABLE transaction_splits (
                    id INTEGER NOT NULL PRIMARY KEY,
                    transaction_id INTEGER NOT NULL,
                    category_id INTEGER,
                    amount FLOAT NOT NULL,
                    memo VARCHAR,
                    FOREIGN KEY(transaction_id) REFERENCES transactions (id),
                    FOREIGN KEY(category_id) REFERENCES categories (id)
                )
                """
            )
            cursor.execute(
                """
                INSERT INTO transaction_splits (id, transaction_id, category_id, amount, memo)
                SELECT id, transaction_id, category_id, amount, memo
                FROM transaction_splits_old
                """
            )
            cursor.execute("DROP TABLE transaction_splits_old")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_accounts_availability(engine: Engine) -> None:
    """One-time startup migration: add the nullable accounts.availability
    column to pre-existing databases (create_all() never alters existing
    tables) and prefill it for obvious account types. The prefill runs in
    the same transaction as the ALTER, so it can only ever happen when the
    column is actually created and never overwrites later user choices.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(accounts)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "availability" for row in table_info):
        return

    # Same raw, manually-controlled transaction approach as above, since the
    # pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("ALTER TABLE accounts ADD COLUMN availability VARCHAR")
            cursor.execute(
                """
                UPDATE accounts SET availability = CASE
                    WHEN lower(type) IN ('courant', 'carte', 'especes') THEN 'daily'
                    WHEN lower(type) = 'epargne' OR lower(type) LIKE '%livret%'
                        THEN 'immediate'
                    WHEN lower(type) = 'pea' THEN 'invested'
                    ELSE NULL
                END
                """
            )
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_accounts_favorite(engine: Engine) -> None:
    """One-time startup migration: add accounts.is_favorite (NOT NULL, 0) to pre-existing
    databases (create_all() never alters existing tables). Every account starts unstarred.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(accounts)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "is_favorite" for row in table_info):
        return

    # Same raw, manually-controlled transaction approach as above, since the
    # pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("ALTER TABLE accounts ADD COLUMN is_favorite BOOLEAN NOT NULL DEFAULT 0")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_saved_reports_engine(engine: Engine) -> None:
    """One-time startup migration: add the saved_reports.engine column
    ('simple' for reports saved before pivot reports existed, 'pivot' for
    the new ones) to pre-existing databases, since create_all() never alters
    existing tables.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(saved_reports)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "engine" for row in table_info):
        return

    # Same raw, manually-controlled transaction approach as above, since the
    # pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "ALTER TABLE saved_reports ADD COLUMN engine VARCHAR NOT NULL DEFAULT 'simple'"
            )
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


_RULES_NEW_COLUMNS = (
    ("name", "VARCHAR"),
    ("note", "VARCHAR"),
    ("extra_conditions", "VARCHAR NOT NULL DEFAULT '[]'"),
    ("direction", "VARCHAR NOT NULL DEFAULT 'any'"),
    ("amount_min", "FLOAT"),
    ("amount_max", "FLOAT"),
    ("status", "VARCHAR NOT NULL DEFAULT 'active'"),
    ("source", "VARCHAR NOT NULL DEFAULT 'user'"),
    ("created_at", "DATETIME"),
)


def migrate_rules_columns(engine: Engine) -> None:
    """One-time startup migration: add the enriched rule columns (name, note,
    extra_conditions, direction, amounts, status, source, created_at) to
    pre-existing databases, since create_all() never alters existing tables.
    Rules that were disabled get status 'disabled' (only when the status
    column is added by this run).
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(rules)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the columns.
        return
    existing = {row[1] for row in table_info}
    missing = [(name, ddl) for name, ddl in _RULES_NEW_COLUMNS if name not in existing]
    if not missing:
        return

    # Same raw, manually-controlled transaction approach as above, since the
    # pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            for name, ddl in missing:
                cursor.execute(f"ALTER TABLE rules ADD COLUMN {name} {ddl}")
            if any(name == "status" for name, _ in missing):
                cursor.execute("UPDATE rules SET status = 'disabled' WHERE enabled = 0")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_accounts_exclude_from_uncategorized(engine: Engine) -> None:
    """One-time startup migration: add accounts.exclude_from_uncategorized to
    pre-existing databases (create_all() never alters existing tables). Existing
    accounts get 0, so every account keeps counting until the user opts out.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(accounts)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "exclude_from_uncategorized" for row in table_info):
        return

    # Same raw, manually-controlled transaction approach as above, since the
    # pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "ALTER TABLE accounts ADD COLUMN exclude_from_uncategorized BOOLEAN NOT NULL DEFAULT 0"
            )
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_accounts_tracked_separately(engine: Engine) -> None:
    """One-time startup migration: add accounts.tracked_separately to pre-existing
    databases (create_all() never alters existing tables). Existing accounts get 0, so
    every account stays part of the user's money until the user ticks the option.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(accounts)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "tracked_separately" for row in table_info):
        return

    # Same raw, manually-controlled transaction as migrate_accounts_exclude_from_uncategorized,
    # since the pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "ALTER TABLE accounts ADD COLUMN tracked_separately BOOLEAN NOT NULL DEFAULT 0"
            )
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_accounts_has_portfolio(engine: Engine) -> None:
    """One-time startup migration: add accounts.has_portfolio to pre-existing databases
    (create_all() never alters existing tables). Existing accounts get 0: their balance does not change.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(accounts)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "has_portfolio" for row in table_info):
        return

    # Same raw, manually-controlled transaction as migrate_accounts_tracked_separately.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("ALTER TABLE accounts ADD COLUMN has_portfolio BOOLEAN NOT NULL DEFAULT 0")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_instruments_quoted_in_percent(engine: Engine) -> None:
    """One-time startup migration: add instruments.quoted_in_percent to a data folder made by an
    early build of the portfolio (create_all() never alters existing tables). Existing rows get 0.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(instruments)").fetchall()
    if not table_info or any(row[1] == "quoted_in_percent" for row in table_info):
        return
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("ALTER TABLE instruments ADD COLUMN quoted_in_percent BOOLEAN NOT NULL DEFAULT 0")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_transactions_instrument(engine: Engine) -> None:
    """One-time startup migration: add transactions.instrument_id to pre-existing databases
    (create_all() never alters existing tables). Existing rows keep NULL.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(transactions)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "instrument_id" for row in table_info):
        return

    # Same raw, manually-controlled transaction as migrate_accounts_tracked_separately.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("ALTER TABLE transactions ADD COLUMN instrument_id INTEGER NULL REFERENCES instruments (id)")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_transactions_loan_columns(engine: Engine) -> None:
    """One-time startup migration: add transactions.loan_part,
    transactions.loan_installment_id and transactions.category_before_link to pre-existing
    databases (create_all() never alters existing tables). Existing rows keep NULL.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(transactions)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the columns.
        return
    existing = {row[1] for row in table_info}
    statements = []
    if "loan_part" not in existing:
        statements.append("ALTER TABLE transactions ADD COLUMN loan_part TEXT NULL")
    if "loan_installment_id" not in existing:
        # The referenced table may not exist yet: SQLite does not check it when adding the column.
        statements.append(
            "ALTER TABLE transactions ADD COLUMN loan_installment_id INTEGER NULL "
            "REFERENCES loan_installments (id)"
        )
    if "category_before_link" not in existing:
        statements.append(
            "ALTER TABLE transactions ADD COLUMN category_before_link INTEGER NULL REFERENCES categories (id)"
        )
    if not statements:
        return

    # Same raw, manually-controlled transaction as migrate_transactions_instrument.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            for statement in statements:
                cursor.execute(statement)
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_loans_recalibration_columns(engine: Engine) -> None:
    """One-time startup migration: add loans.recalibrated_on and loans.recalibrated_capital
    to a loans table created before them (create_all() never alters existing tables).
    Existing loans keep NULL: no recalibration is known for them.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(loans)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the columns.
        return
    existing = {row[1] for row in table_info}
    statements = []
    if "recalibrated_on" not in existing:
        statements.append("ALTER TABLE loans ADD COLUMN recalibrated_on DATE NULL")
    if "recalibrated_capital" not in existing:
        # A Decimal stored as text, like every amount of the loans table (DecimalText).
        statements.append("ALTER TABLE loans ADD COLUMN recalibrated_capital VARCHAR NULL")
    if not statements:
        return

    # Same raw, manually-controlled transaction as migrate_transactions_instrument.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            for statement in statements:
                cursor.execute(statement)
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_transactions_category_source(engine: Engine) -> None:
    """One-time startup migration: add the nullable transactions.category_source
    column to pre-existing databases (create_all() never alters existing
    tables). Existing rows keep NULL, meaning "unknown".
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(transactions)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "category_source" for row in table_info):
        return

    # Same raw, manually-controlled transaction approach as above, since the
    # pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("ALTER TABLE transactions ADD COLUMN category_source VARCHAR NULL")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_transactions_flag(engine: Engine) -> None:
    """One-time startup migration: add transactions.flagged (NOT NULL, 0) and the nullable
    transactions.flag_note to pre-existing databases (create_all() never alters existing
    tables). Existing operations start unflagged. Each column is added only when missing,
    so the migration can run on every start.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(transactions)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the columns.
        return
    existing = {row[1] for row in table_info}
    missing = [
        (name, ddl)
        for name, ddl in (("flagged", "BOOLEAN NOT NULL DEFAULT 0"), ("flag_note", "VARCHAR NULL"))
        if name not in existing
    ]
    if not missing:
        return

    # Same raw, manually-controlled transaction approach as above, since the
    # pysqlite driver would otherwise commit implicitly around DDL.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            for name, ddl in missing:
                cursor.execute(f"ALTER TABLE transactions ADD COLUMN {name} {ddl}")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_transactions_transfer_target(engine: Engine) -> None:
    """One-time startup migration: add the nullable transactions.transfer_target_account_id
    column (the account a pending transfer is meant for) to pre-existing databases.
    Existing rows keep NULL.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(transactions)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it with the column.
        return
    if any(row[1] == "transfer_target_account_id" for row in table_info):
        return

    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "ALTER TABLE transactions ADD COLUMN transfer_target_account_id "
                "INTEGER REFERENCES accounts (id)"
            )
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


_RULES_TABLE_WITH_TRANSFER_TARGET = """
CREATE TABLE rules (
    id INTEGER NOT NULL,
    field VARCHAR NOT NULL,
    match_type VARCHAR NOT NULL,
    pattern VARCHAR NOT NULL,
    category_id INTEGER,
    transfer_account_id INTEGER,
    priority INTEGER NOT NULL,
    scope_account_id INTEGER,
    enabled BOOLEAN NOT NULL,
    name VARCHAR,
    note VARCHAR,
    extra_conditions VARCHAR NOT NULL DEFAULT '[]',
    direction VARCHAR NOT NULL DEFAULT 'any',
    amount_min FLOAT,
    amount_max FLOAT,
    status VARCHAR NOT NULL DEFAULT 'active',
    source VARCHAR NOT NULL DEFAULT 'user',
    created_at DATETIME,
    PRIMARY KEY (id),
    FOREIGN KEY(category_id) REFERENCES categories (id),
    FOREIGN KEY(transfer_account_id) REFERENCES accounts (id),
    FOREIGN KEY(scope_account_id) REFERENCES accounts (id)
)
"""
"""The rules table as migrate_rules_transfer_target leaves it, written out once and for all.

Frozen on purpose (2026-11-19): the migration used to build the table from the current
SQLModel definition of Rule, so a later NOT NULL column without default would have made the
copy of an old base fail, and the SQL DEFAULTs set by migrate_rules_columns were lost. Later
columns are added by their own migrations (ALTER TABLE), never by editing this text.
"""


def migrate_rules_transfer_target(engine: Engine) -> None:
    """One-time startup migration: a rule may target a transfer account instead of a category.

    Adds rules.transfer_account_id and makes rules.category_id nullable. SQLite cannot drop a
    NOT NULL constraint in place, so the table is rebuilt in one transaction (same technique as
    the transaction_splits migration), from the frozen _RULES_TABLE_WITH_TRANSFER_TARGET; the
    columns present in the old table are copied as they are. Runs after migrate_rules_columns,
    so the old table already has every column the frozen one declares NOT NULL.
    """
    with engine.connect() as conn:
        if conn.exec_driver_sql("PRAGMA table_info(rules_old)").fetchall():
            raise RuntimeError(
                "A 'rules_old' table already exists. A previous run of the rules "
                "transfer-target migration was interrupted partway. Inspect 'rules_old' and "
                "'rules' manually, recover the data from 'rules_old', then drop it before "
                "restarting the application."
            )
        table_info = conn.exec_driver_sql("PRAGMA table_info(rules)").fetchall()

    if not table_info:
        # Table doesn't exist yet; create_all() will create it correctly.
        return
    old_columns = [row[1] for row in table_info]
    category_column = next((row for row in table_info if row[1] == "category_id"), None)
    category_nullable = category_column is None or category_column[3] == 0
    if category_nullable and "transfer_account_id" in old_columns:
        return

    create_statement = _RULES_TABLE_WITH_TRANSFER_TARGET
    new_columns = {
        "id", "field", "match_type", "pattern", "category_id", "transfer_account_id", "priority",
        "scope_account_id", "enabled", *(name for name, _ in _RULES_NEW_COLUMNS),
    }
    shared = ", ".join(name for name in old_columns if name in new_columns)

    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("ALTER TABLE rules RENAME TO rules_old")
            cursor.execute(create_statement)
            cursor.execute(f"INSERT INTO rules ({shared}) SELECT {shared} FROM rules_old")
            copied = cursor.execute("SELECT COUNT(*) FROM rules").fetchone()[0]
            expected = cursor.execute("SELECT COUNT(*) FROM rules_old").fetchone()[0]
            if copied != expected:
                raise RuntimeError("rules migration copied a wrong number of rows")
            cursor.execute("DROP TABLE rules_old")
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


def migrate_cleared_status_values(engine: Engine) -> None:
    """Startup migration: normalize raw QIF cleared markers stored in
    transactions.cleared_status to NULL | 'cleared' | 'reconciled'. Idempotent:
    already-normalized values map to themselves.
    """
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql("PRAGMA table_info(transactions)").fetchall()

    if not any(row[1] == "cleared_status" for row in table_info):
        # Table doesn't exist yet; create_all() will create it with the column.
        return

    # Same raw, manually-controlled transaction approach as above.
    raw_conn = engine.raw_connection()
    try:
        raw_conn.isolation_level = None
        cursor = raw_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                """
                UPDATE transactions SET cleared_status = CASE lower(trim(cleared_status))
                    WHEN '*' THEN 'cleared'
                    WHEN 'c' THEN 'cleared'
                    WHEN 'x' THEN 'reconciled'
                    WHEN 'r' THEN 'reconciled'
                    WHEN 'cleared' THEN 'cleared'
                    WHEN 'reconciled' THEN 'reconciled'
                    ELSE NULL
                END
                WHERE cleared_status IS NOT NULL
                """
            )
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            cursor.close()
    finally:
        raw_conn.close()


# Index name -> (table, columns).
TRANSACTION_INDEXES = {
    "ix_transactions_account_date": ("transactions", ("account_id", "date", "id")),
    "ix_transactions_date": ("transactions", ("date",)),
    "ix_transactions_category_id": ("transactions", ("category_id",)),
    "ix_transactions_linked_transaction_id": ("transactions", ("linked_transaction_id",)),
    "ix_transactions_import_batch_id": ("transactions", ("import_batch_id",)),
    "ix_transaction_splits_transaction_id": ("transaction_splits", ("transaction_id",)),
}


def ensure_transaction_indexes(engine: Engine) -> None:
    """Create the lookup indexes of the transactions and splits tables when missing.

    Every list, balance and report filters transactions by account, date or category, and
    the tables had no index at all (full scans). Declared here rather than in models.py
    because create_all() never adds an index to an existing table. Idempotent. An index whose
    table or columns are missing (a very old schema not migrated yet) is skipped.
    """
    with engine.begin() as conn:
        for name, (table, columns) in TRANSACTION_INDEXES.items():
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            if set(columns) <= existing:
                conn.exec_driver_sql(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({', '.join(columns)})")


def seed_dashboard(engine: Engine) -> None:
    """Put the built-in blocks on the Summary dashboard the first time it exists.

    Imported here rather than at module level: the dashboard service imports models and
    schemas, and nothing else in this module needs the services layer.
    """
    from backend.services.dashboard import seed_default_blocks

    with Session(engine) as session:
        seed_default_blocks(session)


def migrate_split_category_zero(engine: Engine) -> None:
    """Startup fix: a split part with category_id 0 becomes a part without category (NULL).

    0 is never a category id (SQLite ids start at 1), so such a part pointed at nothing and
    broke PRAGMA foreign_key_check; it was found on the rebuilt base (two parts). The REST
    route used to accept any id there (set_splits now refuses an unknown category). NULL is
    the existing "no category" value of a part, reported by check_data. Idempotent.
    """
    with engine.connect() as conn:
        if not conn.exec_driver_sql("PRAGMA table_info(transaction_splits)").fetchall():
            return
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE transaction_splits SET category_id = NULL WHERE category_id = 0")


ACCOUNT_TYPES_MIGRATION_KEY = "migration_account_types_precise"
"""Settings key written once the precise account types migration has run."""


def _precise_type(name: str, current: str, availability: str | None) -> str:
    """Precise type of an existing account, from its current type and its name.

    Only the old broad types are refined: "titres" becomes Assurance vie, PEA, PER or PEE when
    the name says so, "epargne" becomes Epargne bloquee when the name or a "locked"
    availability says so. A known type written in another case ("PEA") is normalized; any
    other free text is kept as typed.
    """
    from backend.services.account_types import ACCOUNT_TYPES, guess_type_from_name, normalize_type

    key = normalize_type(current)
    guess = guess_type_from_name(name)
    if key == "titres" and guess in ("assurance_vie", "pea", "per", "pee"):
        return guess
    if key == "epargne" and (guess == "epargne_bloquee" or availability == "locked"):
        return "epargne_bloquee"
    if key in ACCOUNT_TYPES:
        return key
    return current


def migrate_accounts_precise_types(engine: Engine) -> None:
    """One-time startup migration to the precise account types (I-097).

    Each account gets its precise type (see _precise_type); an account without availability
    gets the one of its type, a filled-in availability is never overwritten. A saved report
    filtered on an old type ("titres") also gets the new types its accounts moved to, so it
    keeps showing the same accounts. Runs once, then writes ACCOUNT_TYPES_MIGRATION_KEY in
    settings: a type the user picks afterwards is never rewritten at the next start. Runs after
    create_all, so the settings table exists on a new base too.
    """
    from backend.services.account_types import default_availability, normalize_type

    with engine.begin() as conn:
        done = conn.exec_driver_sql(
            "SELECT 1 FROM settings WHERE key = ?", (ACCOUNT_TYPES_MIGRATION_KEY,)).fetchone()
        if done:
            return
        moved: dict[str, set[str]] = {}
        accounts = conn.exec_driver_sql("SELECT id, name, type, availability FROM accounts").fetchall()
        for account_id, name, current, availability in accounts:
            new_type = _precise_type(name or "", current or "", availability)
            new_availability = availability or default_availability(new_type)
            if new_type != current or new_availability != availability:
                conn.exec_driver_sql("UPDATE accounts SET type = ?, availability = ? WHERE id = ?",
                                     (new_type, new_availability, account_id))
            old_key, new_key = normalize_type(current), normalize_type(new_type)
            if old_key != new_key:
                moved.setdefault(old_key, set()).add(new_key)
        if moved:
            reports = conn.exec_driver_sql("SELECT id, config_json FROM saved_reports").fetchall()
            for report_id, config_json in reports:
                try:
                    config = json.loads(config_json)
                except ValueError:
                    continue
                types = config.get("account_types") if isinstance(config, dict) else None
                if not isinstance(types, list):
                    continue
                wanted = {normalize_type(value) for value in types if isinstance(value, str)}
                added = sorted(set().union(*(moved.get(key, set()) for key in wanted)) - wanted)
                if added:
                    config["account_types"] = [*types, *added]
                    conn.exec_driver_sql("UPDATE saved_reports SET config_json = ? WHERE id = ?",
                                         (json.dumps(config), report_id))
        conn.exec_driver_sql("INSERT INTO settings (key, value) VALUES (?, ?)",
                             (ACCOUNT_TYPES_MIGRATION_KEY, "done"))


SCHEMA_VERSION = 1
"""Number of the schema this program writes, kept in the database (PRAGMA user_version).

Add 1 with every changed table, new migration, or change in the meaning of stored data: it is
what makes an older NovaCompte refuse the database instead of replaying its migrations on it.
0 is a database from before the number existed (3.1.0 and earlier).
"""


def check_schema_version(connection) -> int:
    """Return the schema number of an open database; raise NewerDatabaseError when it is above SCHEMA_VERSION.

    connection is a DB-API connection (SQLCipher, or sqlite3 for a plaintext file). Only reads.
    """
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise NewerDatabaseError()
    return version


def init_db(engine: Engine) -> None:
    """Refuse a database of a newer program, run every startup migration, then create the missing tables.

    Migrations run first because they patch existing tables in place (added columns,
    normalized cleared_status values) before create_all() adds the new tables. The schema
    number is written last, so a failed migration never leaves a database numbered as
    current, and only when it changes, so an ordinary unlock writes nothing. Every migration
    runs whatever the number: NovaCompte 3.1.0 and earlier ignore it and may have written since.
    """
    connection = engine.raw_connection()
    try:
        version = check_schema_version(connection)
    finally:
        connection.close()
    migrate_transaction_splits_category_id_nullable(engine)
    migrate_accounts_availability(engine)
    migrate_accounts_exclude_from_uncategorized(engine)
    migrate_accounts_tracked_separately(engine)
    migrate_accounts_favorite(engine)
    migrate_accounts_has_portfolio(engine)
    migrate_saved_reports_engine(engine)
    migrate_rules_columns(engine)
    migrate_transactions_category_source(engine)
    migrate_transactions_transfer_target(engine)
    migrate_transactions_flag(engine)
    migrate_transactions_instrument(engine)
    migrate_transactions_loan_columns(engine)
    migrate_loans_recalibration_columns(engine)
    migrate_instruments_quoted_in_percent(engine)
    migrate_rules_transfer_target(engine)
    migrate_cleared_status_values(engine)
    migrate_split_category_zero(engine)
    SQLModel.metadata.create_all(engine)
    migrate_accounts_precise_types(engine)
    ensure_transaction_indexes(engine)
    seed_dashboard(engine)
    if version != SCHEMA_VERSION:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")


def get_session(engine: Engine) -> Iterator[Session]:
    """Yield one session on the given engine, closed after use (tests and scripts)."""
    with Session(engine) as session:
        yield session


_active_sessions = 0
_sessions_changed = threading.Condition()
"""Guards _active_sessions and wakes wait_for_idle_sessions when it changes."""


@contextmanager
def track_session() -> Iterator[None]:
    """Count a request session as active for the duration of the block (see wait_for_idle_sessions).

    Open it before reading the engine: a request that read the engine before a lock is then
    always counted, and one that comes after the lock finds no engine.
    """
    global _active_sessions
    with _sessions_changed:
        _active_sessions += 1
    try:
        yield
    finally:
        with _sessions_changed:
            _active_sessions -= 1
            _sessions_changed.notify_all()


def wait_for_idle_sessions(timeout: float) -> bool:
    """Wait until no request session is active; return False when timeout seconds went by first.

    Locking the application stops new sessions, but a request already running keeps its engine
    and may still write: a copy of the database folder must wait for them.
    """
    with _sessions_changed:
        return _sessions_changed.wait_for(lambda: _active_sessions == 0, timeout)


def get_db_session() -> Iterator[Session]:
    """Yield a Session on the active engine; raise DatabaseLocked when the application is locked.

    The engine is read once so a lock happening mid-request cannot swap it under the session.
    The session counts as active (track_session) until the request is done with it.
    """
    with track_session():
        active_engine = engine
        if active_engine is None:
            raise DatabaseLocked()
        with Session(active_engine) as session:
            yield session


def ensure_runtime_dirs() -> None:
    """Create the data, backups, imports and logs folders inside the chosen data folder.

    Nothing is created when no folder is chosen, nor when the chosen folder is absent: it is
    never recreated empty (the lock screen then reports it missing). On a Mac the four are for
    their owner only, even in a folder copied from elsewhere.
    """
    if DATA_ROOT is None or data_folder_missing():
        return
    for directory in (DATA_DIR, BACKUPS_DIR, IMPORTS_DIR, LOGS_DIR):
        platforms.create_folder(directory)
        platforms.make_private(directory)


engine: Engine | None = None
"""Active encrypted engine; None until the database is unlocked (no key is known at import)."""
