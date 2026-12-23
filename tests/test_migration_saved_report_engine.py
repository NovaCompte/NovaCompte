from pathlib import Path

from backend.database import create_db_engine, init_db
from tests.security_helpers import TEST_KEY


def _create_old_saved_reports_table(engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE saved_reports (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL,
                config_json VARCHAR NOT NULL,
                is_favorite BOOLEAN NOT NULL,
                sort_order INTEGER NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO saved_reports (id, name, config_json, is_favorite, sort_order) "
            "VALUES (1, 'Ancien', '{\"period\": \"year\", \"group_by\": \"category\"}', 1, 2)"
        )


def _rows(engine) -> list[tuple]:
    with engine.connect() as conn:
        return [
            tuple(row)
            for row in conn.exec_driver_sql(
                "SELECT id, name, is_favorite, sort_order, engine FROM saved_reports ORDER BY id"
            ).fetchall()
        ]


def test_migration_adds_engine_column_keeps_rows(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_saved_reports_table(engine)

    init_db(engine)

    assert _rows(engine) == [(1, "Ancien", 1, 2, "simple")]


def test_migration_idempotent(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_saved_reports_table(engine)

    init_db(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE saved_reports SET engine = 'pivot'")
    init_db(engine)

    assert _rows(engine) == [(1, "Ancien", 1, 2, "pivot")]


def test_fresh_database_has_engine_column(tmp_path: Path):
    engine = create_db_engine(tmp_path / "fresh.db", TEST_KEY)

    init_db(engine)

    with engine.connect() as conn:
        names = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(saved_reports)")]
    assert "engine" in names
