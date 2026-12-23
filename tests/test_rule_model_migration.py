from pathlib import Path

from backend.database import create_db_engine, init_db
from tests.security_helpers import TEST_KEY


def _create_old_rules_table(engine) -> None:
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
                enabled BOOLEAN NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO rules (id, field, match_type, pattern, category_id, priority, "
            "scope_account_id, enabled) VALUES (1, 'payee', 'contient', 'AXA', 3, 2, NULL, 1)"
        )
        conn.exec_driver_sql(
            "INSERT INTO rules (id, field, match_type, pattern, category_id, priority, "
            "scope_account_id, enabled) VALUES (2, 'memo', 'exact', 'LOYER', 4, 0, NULL, 0)"
        )


def _rows(engine) -> list[tuple]:
    with engine.connect() as conn:
        return [
            tuple(row)
            for row in conn.exec_driver_sql(
                "SELECT id, pattern, enabled, name, note, extra_conditions, direction, "
                "amount_min, amount_max, status, source, created_at FROM rules ORDER BY id"
            ).fetchall()
        ]


def test_migration_adds_rule_columns_keeps_rows(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_rules_table(engine)

    init_db(engine)

    rows = _rows(engine)
    assert rows[0] == (1, "AXA", 1, None, None, "[]", "any", None, None, "active", "user", None)
    assert [row[0] for row in rows] == [1, 2]


def test_migration_disabled_rule_gets_disabled_status(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_rules_table(engine)

    init_db(engine)

    rows = {row[0]: row for row in _rows(engine)}
    assert rows[1][9] == "active"
    assert rows[2][9] == "disabled"
    assert rows[2][2] == 0


def test_migration_idempotent(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_rules_table(engine)

    init_db(engine)
    with engine.begin() as conn:
        # Simulate a rule changed through the new status column only.
        conn.exec_driver_sql("UPDATE rules SET status = 'active', enabled = 1 WHERE id = 2")
        conn.exec_driver_sql("UPDATE rules SET enabled = 0 WHERE id = 1")
    init_db(engine)

    rows = {row[0]: row for row in _rows(engine)}
    # The second run must not re-derive status from enabled.
    assert rows[1][9] == "active"
    assert rows[2][9] == "active"


def test_fresh_database_has_rule_columns(tmp_path: Path):
    engine = create_db_engine(tmp_path / "fresh.db", TEST_KEY)

    init_db(engine)

    with engine.connect() as conn:
        names = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(rules)")}
    assert {
        "name",
        "note",
        "extra_conditions",
        "direction",
        "amount_min",
        "amount_max",
        "status",
        "source",
        "created_at",
    } <= names
