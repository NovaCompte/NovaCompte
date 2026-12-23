from pathlib import Path

from sqlalchemy import inspect

from backend.database import create_db_engine, init_db, migrate_accounts_availability
from tests.security_helpers import TEST_KEY

OLD_TYPES = ["courant", "carte", "especes", "epargne", "Livret A", "PEA", "titres", "PEE"]


def _create_old_accounts_table(engine, types: list[str]) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE accounts (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL,
                person_id INTEGER,
                type VARCHAR NOT NULL,
                institution VARCHAR,
                currency VARCHAR NOT NULL,
                opening_balance FLOAT NOT NULL,
                opening_date DATE NOT NULL,
                is_closed BOOLEAN NOT NULL,
                notes VARCHAR,
                sort_order INTEGER NOT NULL
            )
            """
        )
        for index, account_type in enumerate(types, start=1):
            conn.exec_driver_sql(
                "INSERT INTO accounts (id, name, type, currency, opening_balance, "
                "opening_date, is_closed, sort_order) "
                "VALUES (?, ?, ?, 'EUR', 0.0, '2024-01-01', 0, 0)",
                (index, f"Compte {index}", account_type),
            )


def _availabilities(engine) -> list:
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT availability FROM accounts ORDER BY id").fetchall()
    return [row[0] for row in rows]


def test_migration_adds_column_and_prefills_obvious_types(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_accounts_table(engine, OLD_TYPES)

    init_db(engine)

    # The last two come from the precise types migration (I-097), which init_db runs after this
    # one: "titres" implies invested and "PEE" is now the known type pee, locked.
    assert _availabilities(engine) == [
        "daily", "daily", "daily", "immediate", "immediate", "invested", "invested", "locked",
    ]


def test_migration_prefill_is_case_insensitive(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_accounts_table(engine, ["Courant", "CARTE", "Epargne", "livret jeune", "pea"])

    init_db(engine)

    assert _availabilities(engine) == ["daily", "daily", "immediate", "immediate", "invested"]


def test_migration_is_idempotent_and_does_not_reprefill(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _create_old_accounts_table(engine, OLD_TYPES)

    init_db(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE accounts SET availability = NULL WHERE id = 1")

    init_db(engine)

    assert _availabilities(engine)[0] is None


def test_migration_on_fresh_db_is_noop(tmp_path: Path):
    engine = create_db_engine(tmp_path / "fresh.db", TEST_KEY)

    migrate_accounts_availability(engine)
    assert not inspect(engine).has_table("accounts")

    init_db(engine)
    columns = [column["name"] for column in inspect(engine).get_columns("accounts")]
    assert "availability" in columns
