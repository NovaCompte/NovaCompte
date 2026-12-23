"""Tests for the conversion of plaintext databases and plaintext backups to SQLCipher."""

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, create_engine

import backend.security.convert as convert_module
from backend.security.convert import ConversionError, encrypt_plain_database, list_plaintext_backups
from backend.security.sqlcipher import connect, is_plaintext_sqlite
from backend.services.backup import restore_from_file
from tests.security_helpers import TEST_KEY


def _make_plain_database(path: Path) -> None:
    """Create a plaintext database with the real schema and a few rows in several tables."""
    engine = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(engine)
    engine.dispose()
    connection = sqlite3.connect(path)
    connection.executemany("INSERT INTO persons (name, sort_order) VALUES (?, ?)", [("Alice", 0), ("Bob", 1)])
    connection.execute("INSERT INTO categories (name, kind, is_archived) VALUES ('Courses', 'depense', 0)")
    connection.commit()
    connection.close()


def _make_encrypted_database(path: Path) -> None:
    """Create an encrypted database with the real schema at path."""
    plain = path.with_name("seed_plain.db")
    _make_plain_database(plain)
    encrypt_plain_database(plain, path, TEST_KEY)
    plain.unlink()


def _count(path: Path, table: str, key: bytes = TEST_KEY) -> int:
    """Count the rows of a table of an encrypted database."""
    connection = connect(path, key)
    try:
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        connection.close()


def test_encrypt_plain_database_keeps_every_row(tmp_path):
    """The encrypted copy holds the same rows, is not plaintext and the source is unchanged."""
    source, target = tmp_path / "plain.db", tmp_path / "enc.db"
    _make_plain_database(source)
    before = source.read_bytes()

    encrypt_plain_database(source, target, TEST_KEY)

    assert is_plaintext_sqlite(target) is False
    assert _count(target, "persons") == 2
    assert _count(target, "categories") == 1
    assert source.read_bytes() == before


def test_encrypt_replaces_a_leftover_target(tmp_path):
    """A residual target file from an interrupted run is removed before the export."""
    source, target = tmp_path / "plain.db", tmp_path / "enc.db"
    _make_plain_database(source)
    target.write_bytes(b"leftover from an interrupted run")

    encrypt_plain_database(source, target, TEST_KEY)

    assert _count(target, "persons") == 2


def test_encrypt_failure_leaves_source_intact(tmp_path, monkeypatch):
    """A failing verification raises ConversionError, removes the target and keeps the source byte for byte."""
    source, target = tmp_path / "plain.db", tmp_path / "enc.db"
    _make_plain_database(source)
    before = source.read_bytes()

    def failing_verification(*args):
        """Stand-in for the verification, failing after the export wrote the target."""
        raise RuntimeError("export interrupted")

    monkeypatch.setattr(convert_module, "_verify_export", failing_verification)
    with pytest.raises(ConversionError):
        encrypt_plain_database(source, target, TEST_KEY)

    assert not target.exists()
    assert source.read_bytes() == before
    monkeypatch.undo()
    encrypt_plain_database(source, target, TEST_KEY)
    assert _count(target, "persons") == 2


def test_encrypt_detects_a_row_count_mismatch(tmp_path, monkeypatch):
    """When the copy does not hold the source rows the conversion fails and the target is removed."""
    source, target = tmp_path / "plain.db", tmp_path / "enc.db"
    _make_plain_database(source)
    real_counts = convert_module._row_counts
    calls = []

    def wrong_counts(connection):
        """Report one row too many on the second call, which counts the encrypted copy."""
        calls.append(connection)
        counts = real_counts(connection)
        if len(calls) == 2:
            counts["persons"] += 1
        return counts

    monkeypatch.setattr(convert_module, "_row_counts", wrong_counts)
    with pytest.raises(ConversionError):
        encrypt_plain_database(source, target, TEST_KEY)
    assert not target.exists()


def test_list_plaintext_backups_ignores_encrypted_ones(tmp_path):
    """Only newmoney_*.db files with a plaintext header are listed."""
    backups = tmp_path / "backups"
    backups.mkdir()
    _make_plain_database(backups / "newmoney_plain.db")
    _make_plain_database(backups / "other_plain.db")
    encrypt_plain_database(backups / "newmoney_plain.db", backups / "newmoney_enc.db", TEST_KEY)

    assert list_plaintext_backups(backups) == [backups / "newmoney_plain.db"]
    assert list_plaintext_backups(tmp_path / "missing") == []


def test_restore_plain_backup_is_encrypted(tmp_path):
    """Restoring a plaintext backup leaves an encrypted database holding its data."""
    db_path = tmp_path / "data" / "newmoney.db"
    db_path.parent.mkdir()
    _make_encrypted_database(db_path)
    source = tmp_path / "plain_backup.db"
    _make_plain_database(source)

    restore_from_file(source, db_path, tmp_path / "backups", TEST_KEY)

    assert is_plaintext_sqlite(db_path) is False
    assert _count(db_path, "persons") == 2
    assert is_plaintext_sqlite(source) is True


def test_restore_plain_backup_through_the_route():
    """The restore route accepts a plaintext backup, encrypts it and reports success."""
    import backend.database as db_module
    import backend.main as main_module

    with TestClient(main_module.app) as client:
        db_module.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        _make_plain_database(db_module.BACKUPS_DIR / "newmoney_old.db")

        response = client.post("/backups/newmoney_old.db/restore")

        assert response.status_code == 200
        assert is_plaintext_sqlite(db_module.DB_PATH) is False
        assert _count(db_module.DB_PATH, "persons") == 2
