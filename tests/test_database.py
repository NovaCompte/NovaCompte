import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import inspect

from backend.database import (
    create_db_engine,
    init_db,
    migrate_transaction_splits_category_id_nullable,
)
from tests.security_helpers import TEST_KEY


def test_init_db_creates_all_expected_tables(tmp_path: Path):
    db_path = tmp_path / "test.db"
    engine = create_db_engine(db_path, TEST_KEY)

    init_db(engine)

    assert db_path.exists()
    table_names = set(inspect(engine).get_table_names())
    expected = {
        "persons", "accounts", "categories", "transactions", "transaction_splits",
        "rules", "payee_memory", "import_batches", "saved_reports", "settings",
    }
    assert expected.issubset(table_names)


def _category_id_notnull(engine) -> int:
    with engine.connect() as conn:
        table_info = conn.exec_driver_sql(
            "PRAGMA table_info(transaction_splits)"
        ).fetchall()
    category_id_column = next(row for row in table_info if row[1] == "category_id")
    return category_id_column[3]


def _create_old_schema_with_data(engine) -> None:
    """Create a pre-migration database: transaction_splits.category_id is
    NOT NULL, with one category and one split row for round-trip checks."""
    with engine.connect() as conn:
        trans = conn.begin()
        conn.exec_driver_sql(
            """
            CREATE TABLE categories (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE transaction_splits (
                id INTEGER NOT NULL PRIMARY KEY,
                transaction_id INTEGER NOT NULL,
                category_id INTEGER NOT NULL,
                amount FLOAT NOT NULL,
                memo VARCHAR,
                FOREIGN KEY(transaction_id) REFERENCES transactions (id),
                FOREIGN KEY(category_id) REFERENCES categories (id)
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO categories (id, name) VALUES (1, 'Groceries')"
        )
        conn.exec_driver_sql(
            """
            INSERT INTO transaction_splits (id, transaction_id, category_id, amount, memo)
            VALUES (1, 1, 1, 42.5, 'test split')
            """
        )
        trans.commit()


def test_init_db_migrates_old_not_null_category_id_to_nullable(tmp_path: Path):
    db_path = tmp_path / "old_schema.db"
    engine = create_db_engine(db_path, TEST_KEY)

    _create_old_schema_with_data(engine)

    # Sanity check: old schema really is NOT NULL before migration.
    assert _category_id_notnull(engine) == 1

    init_db(engine)

    assert _category_id_notnull(engine) == 0

    with engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT id, transaction_id, category_id, amount, memo FROM transaction_splits WHERE id = 1"
        ).fetchone()
    assert row is not None
    assert row[0] == 1
    assert row[1] == 1
    assert row[2] == 1
    assert row[3] == 42.5
    assert row[4] == "test split"


def test_init_db_on_fresh_database_creates_nullable_category_id(tmp_path: Path):
    db_path = tmp_path / "fresh.db"
    engine = create_db_engine(db_path, TEST_KEY)

    init_db(engine)

    assert _category_id_notnull(engine) == 0


def test_migration_failure_midway_leaves_original_table_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Simulate the rebuild's INSERT...SELECT step failing partway through
    and confirm the whole rebuild rolled back cleanly: no
    transaction_splits_old table left behind, and the original
    transaction_splits table (still NOT NULL, with its original row)
    remains intact and queryable. Before the fix, a failure here would
    leave BOTH tables present with the new one empty, because the DDL
    statements auto-committed and conn.rollback() could not undo them."""
    db_path = tmp_path / "old_schema_fail.db"
    engine = create_db_engine(db_path, TEST_KEY)
    _create_old_schema_with_data(engine)

    assert _category_id_notnull(engine) == 1

    # sqlite3.Cursor/Connection are immutable C types, so their methods
    # can't be monkeypatched directly. Instead, wrap the raw DBAPI
    # connection the migration opens (via engine.raw_connection()) in a
    # thin proxy whose cursor's execute() raises on the INSERT...SELECT
    # step, simulating a mid-rebuild failure.
    class _FlakyCursor:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def execute(self, sql, *args, **kwargs):
            if isinstance(sql, str) and sql.strip().upper().startswith(
                "INSERT INTO TRANSACTION_SPLITS"
            ):
                raise sqlite3.OperationalError("simulated failure during INSERT step")
            return self._real.execute(sql, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._real, name)

    class _FlakyConnection:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def cursor(self):
            return _FlakyCursor(self._real.cursor())

        def __getattr__(self, name):
            return getattr(self._real, name)

        def __setattr__(self, name, value):
            setattr(self._real, name, value)

    real_raw_connection = engine.raw_connection

    def patched_raw_connection(*args, **kwargs):
        return _FlakyConnection(real_raw_connection(*args, **kwargs))

    monkeypatch.setattr(engine, "raw_connection", patched_raw_connection)

    with pytest.raises(sqlite3.OperationalError):
        migrate_transaction_splits_category_id_nullable(engine)

    monkeypatch.undo()

    table_names = set(inspect(engine).get_table_names())
    assert "transaction_splits" in table_names
    assert "transaction_splits_old" not in table_names

    # The rebuild was fully rolled back: original NOT NULL schema and data
    # are unchanged, not left as an empty nullable table.
    assert _category_id_notnull(engine) == 1

    with engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT id, transaction_id, category_id, amount, memo FROM transaction_splits WHERE id = 1"
        ).fetchone()
    assert row is not None
    assert row[0] == 1
    assert row[1] == 1
    assert row[2] == 1
    assert row[3] == 42.5
    assert row[4] == "test split"


def test_migration_raises_when_stale_backup_table_already_exists(tmp_path: Path):
    """If a previous migration attempt was interrupted before this fix
    existed (or by some other external cause), a transaction_splits_old
    table could already be sitting in the database. The migration must
    refuse to run rather than silently treating the situation as
    'already migrated', which would orphan the data in the old table."""
    db_path = tmp_path / "interrupted.db"
    engine = create_db_engine(db_path, TEST_KEY)
    _create_old_schema_with_data(engine)

    with engine.connect() as conn:
        trans = conn.begin()
        conn.exec_driver_sql(
            "ALTER TABLE transaction_splits RENAME TO transaction_splits_old"
        )
        trans.commit()

    with pytest.raises(RuntimeError, match="transaction_splits_old"):
        migrate_transaction_splits_category_id_nullable(engine)

    # Nothing was touched: the pre-existing backup table is still there
    # untouched, and no new transaction_splits table was created.
    table_names = set(inspect(engine).get_table_names())
    assert "transaction_splits_old" in table_names
    assert "transaction_splits" not in table_names

    with engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT id, transaction_id, category_id, amount, memo FROM transaction_splits_old WHERE id = 1"
        ).fetchone()
    assert row is not None
    assert row[2] == 1


def test_init_db_creates_transaction_indexes_and_is_idempotent(tmp_path: Path):
    """The lookup indexes exist after init_db, and a second run (every startup) changes nothing."""
    from backend.database import TRANSACTION_INDEXES

    engine = create_db_engine(tmp_path / "test.db", TEST_KEY)
    init_db(engine)
    init_db(engine)

    with engine.connect() as conn:
        names = {row[0] for row in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='index'")}
    assert set(TRANSACTION_INDEXES).issubset(names)
