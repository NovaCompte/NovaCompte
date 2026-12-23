"""Tests for the SQLCipher open helper and the encrypted SQLAlchemy engine."""

import sqlite3

import pytest
from sqlmodel import Session, SQLModel, select

from backend.database import create_db_engine
from backend.models import Person
from backend.security.sqlcipher import WrongKeyError, connect, is_plaintext_sqlite
from tests.security_helpers import TEST_KEY


def _write_person(path) -> None:
    """Create an encrypted database at path holding one person."""
    engine = create_db_engine(path, TEST_KEY)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Person(name="Alice"))
        session.commit()
    engine.dispose()


def test_engine_roundtrip_with_key(tmp_path):
    """Data written through one engine is readable through a new engine with the same key."""
    path = tmp_path / "enc.db"
    _write_person(path)
    engine = create_db_engine(path, TEST_KEY)
    with Session(engine) as session:
        assert [p.name for p in session.exec(select(Person)).all()] == ["Alice"]
    engine.dispose()


def test_file_unreadable_by_plain_sqlite(tmp_path):
    """A plain sqlite3 reader cannot open the encrypted file and no plaintext header is present."""
    path = tmp_path / "enc.db"
    _write_person(path)
    plain_connection = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            plain_connection.execute("select * from sqlite_master").fetchall()
    finally:
        plain_connection.close()
    assert is_plaintext_sqlite(path) is False


def test_wrong_key_raises(tmp_path):
    """Opening with another key raises WrongKeyError."""
    path = tmp_path / "enc.db"
    _write_person(path)
    with pytest.raises(WrongKeyError):
        connect(path, bytes(32))


def test_is_plaintext_sqlite_true_for_plain_file(tmp_path):
    """A regular SQLite file is detected as plaintext."""
    path = tmp_path / "plain.db"
    conn = sqlite3.connect(path)
    conn.execute("create table t (id integer)")
    conn.commit()
    conn.close()
    assert is_plaintext_sqlite(path) is True


def test_connect_lets_other_database_errors_propagate(monkeypatch):
    """A locked database is not a wrong key: the error propagates and the connection is closed."""
    import sqlcipher3.dbapi2 as sqlcipher_dbapi

    class LockedConnection:
        """Stand-in connection whose first read fails as a busy database does."""

        closed = False

        def execute(self, statement):
            """Fail the key check read with a locked error."""
            if statement.startswith("SELECT"):
                raise sqlcipher_dbapi.OperationalError("database is locked")

        def close(self):
            """Record that the connection was closed."""
            self.closed = True

    locked = LockedConnection()
    monkeypatch.setattr(sqlcipher_dbapi, "connect", lambda *args, **kwargs: locked)
    with pytest.raises(sqlcipher_dbapi.OperationalError, match="database is locked"):
        connect("ignored.db", TEST_KEY)
    assert locked.closed is True
