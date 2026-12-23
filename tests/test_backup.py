import sqlite3
from pathlib import Path

import pytest

from backend.security.sqlcipher import connect, is_plaintext_sqlite
from backend.services.backup import create_backup, restore_from_file, validate_backup_schema
from tests.security_helpers import TEST_KEY


def _make_valid_db(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE accounts (id INTEGER PRIMARY KEY)")
    connection.execute("CREATE TABLE transactions (id INTEGER PRIMARY KEY)")
    connection.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY)")
    connection.execute("CREATE TABLE persons (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()


def _make_encrypted_db(path: Path, key: bytes = TEST_KEY, marker: int | None = None) -> None:
    """Create an encrypted database with the required tables, holding one account when marker is set."""
    connection = connect(path, key)
    for table in ("accounts", "transactions", "categories", "persons"):
        connection.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
    if marker is not None:
        connection.execute("INSERT INTO accounts (id) VALUES (?)", (marker,))
    connection.commit()
    connection.close()


def _account_ids(path: Path, key: bytes = TEST_KEY) -> list[int]:
    """Read the account ids of an encrypted database."""
    connection = connect(path, key)
    try:
        return [row[0] for row in connection.execute("SELECT id FROM accounts")]
    finally:
        connection.close()


def test_create_backup_copies_db_with_timestamped_filename(tmp_path: Path):
    db_path = tmp_path / "newmoney.db"
    _make_valid_db(db_path)
    backups_dir = tmp_path / "backups"

    backup_path = create_backup(db_path, backups_dir)

    assert backup_path.exists()
    assert backup_path.name.startswith("newmoney_")
    assert backup_path.parent == backups_dir


def test_validate_backup_schema_accepts_plaintext_file_with_required_tables(tmp_path: Path):
    db_path = tmp_path / "valid.db"
    _make_valid_db(db_path)

    assert validate_backup_schema(db_path, TEST_KEY) is True


def test_validate_backup_schema_accepts_encrypted_file_with_the_key(tmp_path: Path):
    db_path = tmp_path / "valid.db"
    _make_encrypted_db(db_path)

    assert validate_backup_schema(db_path, TEST_KEY) is True


def test_validate_backup_schema_raises_for_encrypted_file_with_other_key(tmp_path: Path):
    from backend.security.sqlcipher import WrongKeyError

    db_path = tmp_path / "valid.db"
    _make_encrypted_db(db_path, key=bytes(32))

    with pytest.raises(WrongKeyError):
        validate_backup_schema(db_path, TEST_KEY)


def test_validate_backup_schema_rejects_non_sqlite_file(tmp_path: Path):
    bad_path = tmp_path / "bad.db"
    bad_path.write_bytes(b"not a sqlite file at all")

    assert validate_backup_schema(bad_path, TEST_KEY) is False


def test_validate_backup_schema_rejects_sqlite_file_missing_tables(tmp_path: Path):
    empty_db_path = tmp_path / "empty.db"
    connection = sqlite3.connect(empty_db_path)
    connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()

    assert validate_backup_schema(empty_db_path, TEST_KEY) is False


def test_restore_from_encrypted_file_creates_safety_backup_and_overwrites_db(tmp_path: Path):
    db_path = tmp_path / "newmoney.db"
    _make_encrypted_db(db_path, marker=1)
    source_path = tmp_path / "restore_source.db"
    _make_encrypted_db(source_path)
    backups_dir = tmp_path / "backups"

    safety_backup_path = restore_from_file(source_path, db_path, backups_dir, TEST_KEY)

    assert _account_ids(safety_backup_path) == [1]
    assert _account_ids(db_path) == []
    assert not is_plaintext_sqlite(db_path)
    assert not db_path.with_name("newmoney.db.restore").exists()


def test_restore_from_file_raises_value_error_for_invalid_source(tmp_path: Path):
    db_path = tmp_path / "newmoney.db"
    _make_encrypted_db(db_path)
    bad_source = tmp_path / "bad.db"
    bad_source.write_bytes(b"not sqlite")
    backups_dir = tmp_path / "backups"

    with pytest.raises(ValueError):
        restore_from_file(bad_source, db_path, backups_dir, TEST_KEY)


def test_restore_from_file_refuses_other_key_and_leaves_database_untouched(tmp_path: Path):
    db_path = tmp_path / "newmoney.db"
    _make_encrypted_db(db_path, marker=1)
    source_path = tmp_path / "other.db"
    _make_encrypted_db(source_path, key=bytes(32), marker=2)
    backups_dir = tmp_path / "backups"

    with pytest.raises(ValueError, match="autre clé"):
        restore_from_file(source_path, db_path, backups_dir, TEST_KEY)

    assert _account_ids(db_path) == [1]
    assert not backups_dir.exists() or list(backups_dir.iterdir()) == []
