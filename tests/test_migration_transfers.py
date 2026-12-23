"""Startup migrations for the transfer target columns (transactions and rules)."""

from pathlib import Path

from backend.database import create_db_engine, init_db
from tests.security_helpers import TEST_KEY


def _create_old_transactions_table(engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE transactions (
                id INTEGER NOT NULL PRIMARY KEY,
                account_id INTEGER NOT NULL,
                date DATE NOT NULL,
                amount FLOAT NOT NULL,
                raw_payee VARCHAR NOT NULL,
                payee VARCHAR NOT NULL,
                is_split BOOLEAN NOT NULL,
                is_transfer BOOLEAN NOT NULL,
                transfer_target_name VARCHAR
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO transactions (id, account_id, date, amount, raw_payee, payee, "
            "is_split, is_transfer, transfer_target_name) "
            "VALUES (1, 1, '2024-01-05', -50.0, 'VIR', 'VIR', 0, 1, 'Livret')"
        )


def _create_old_rules_table(engine) -> None:
    """A rules table as it was before: category_id NOT NULL, no transfer_account_id."""
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE rules (
                id INTEGER NOT NULL PRIMARY KEY,
                field VARCHAR NOT NULL,
                match_type VARCHAR NOT NULL,
                pattern VARCHAR NOT NULL,
                category_id INTEGER NOT NULL,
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
                created_at DATETIME
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO rules (id, field, match_type, pattern, category_id, priority, enabled, name) "
            "VALUES (1, 'payee', 'contient', 'AXA', 3, 2, 1, 'Assurance')"
        )
        conn.exec_driver_sql(
            "INSERT INTO rules (id, field, match_type, pattern, category_id, priority, enabled, status) "
            "VALUES (2, 'memo', 'exact', 'LOYER', 4, 0, 0, 'disabled')"
        )


def _columns(engine, table: str) -> dict[str, tuple]:
    with engine.connect() as conn:
        return {
            row[1]: tuple(row) for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
        }


def _rules_rows(engine) -> list[tuple]:
    with engine.connect() as conn:
        return [
            tuple(row)
            for row in conn.exec_driver_sql(
                "SELECT id, field, match_type, pattern, category_id, priority, enabled, name, status "
                "FROM rules ORDER BY id"
            ).fetchall()
        ]


def test_transactions_gets_transfer_target_column(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_transactions_table(engine)

    init_db(engine)
    init_db(engine)  # idempotent

    assert "transfer_target_account_id" in _columns(engine, "transactions")
    with engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT id, transfer_target_name, transfer_target_account_id FROM transactions"
        ).fetchone()
    assert tuple(row) == (1, "Livret", None)


def test_rules_category_id_becomes_nullable_and_keeps_rows(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_rules_table(engine)
    before = _rules_rows(engine)

    init_db(engine)

    columns = _columns(engine, "rules")
    assert columns["category_id"][3] == 0  # notnull flag cleared
    assert "transfer_account_id" in columns
    assert _rules_rows(engine) == before
    with engine.begin() as conn:  # a transfer rule has no category
        conn.exec_driver_sql(
            "INSERT INTO rules (field, match_type, pattern, category_id, transfer_account_id, "
            "priority, enabled, extra_conditions, direction, status, source) "
            "VALUES ('payee', 'contient', 'LIVRET', NULL, 2, 0, 1, '[]', 'any', 'active', 'user')"
        )


def test_rules_migration_is_idempotent(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_rules_table(engine)

    init_db(engine)
    after_first = (_columns(engine, "rules"), _rules_rows(engine))
    assert "transfer_account_id" in after_first[0]
    init_db(engine)

    assert (_columns(engine, "rules"), _rules_rows(engine)) == after_first


def test_rebuilt_rules_table_keeps_the_sql_defaults(tmp_path: Path):
    """The frozen table keeps the DEFAULTs of migrate_rules_columns (a row can omit them)."""
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_rules_table(engine)

    init_db(engine)

    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO rules (field, match_type, pattern, category_id, priority, enabled) "
            "VALUES ('payee', 'contient', 'EDF', 3, 0, 1)"
        )
        row = conn.exec_driver_sql(
            "SELECT extra_conditions, direction, status, source FROM rules WHERE pattern = 'EDF'"
        ).fetchone()
    assert tuple(row) == ("[]", "any", "active", "user")


def test_rules_migration_no_longer_reads_the_current_model():
    """A future column of Rule must not change what this old migration builds."""
    import inspect

    from backend import database

    source = inspect.getsource(database.migrate_rules_transfer_target)
    assert "CreateTable" not in source and "Rule.__table__" not in source
    assert "_RULES_TABLE_WITH_TRANSFER_TARGET" in source
