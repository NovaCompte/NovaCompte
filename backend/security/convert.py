"""Turn plaintext SQLite databases into SQLCipher ones, and find plaintext backups."""

from pathlib import Path

import sqlcipher3.dbapi2 as sqlcipher_dbapi

from backend.security import sqlcipher
from backend.security.sqlcipher import is_plaintext_sqlite


class ConversionError(RuntimeError):
    """Raised when an encrypted copy cannot be produced or does not match its source."""


def _quote_identifier(name: str) -> str:
    """Quote a table name for use in a SQL statement."""
    return '"' + name.replace('"', '""') + '"'


def _row_counts(connection) -> dict[str, int]:
    """Return the number of rows of every user table of an open connection."""
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    return {
        name: connection.execute(f"SELECT count(*) FROM {_quote_identifier(name)}").fetchone()[0]
        for name in tables
    }


def _verify_export(source: Path, target: Path, key: bytes) -> None:
    """Check that target is a sound encrypted copy of source, or raise ConversionError.

    The target must pass PRAGMA integrity_check and hold the same number of rows as the
    source in every table.
    """
    source_connection = sqlcipher_dbapi.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
    try:
        expected = _row_counts(source_connection)
    finally:
        source_connection.close()
    target_connection = sqlcipher.connect(target, key)
    try:
        integrity = target_connection.execute("PRAGMA integrity_check").fetchall()
        actual = _row_counts(target_connection)
    finally:
        target_connection.close()
    if integrity != [("ok",)]:
        raise ConversionError("The encrypted copy failed the integrity check")
    if actual != expected:
        raise ConversionError("The encrypted copy does not hold the same rows as the source")


def encrypt_plain_database(source: Path, target: Path, key: bytes) -> None:
    """Write an encrypted copy of the plaintext database source to target.

    A leftover target is removed first. The source is opened read-only and never modified.
    The copy is checked (integrity and row counts); on any failure the target is deleted
    and ConversionError is raised.
    """
    if len(key) != sqlcipher.KEY_LENGTH:
        raise ValueError(f"The database key must be {sqlcipher.KEY_LENGTH} bytes long")
    target.unlink(missing_ok=True)
    try:
        escaped_target = str(target).replace("'", "''")
        connection = sqlcipher_dbapi.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        try:
            connection.execute(f"ATTACH DATABASE '{escaped_target}' AS enc KEY \"x'{key.hex()}'\"")
            connection.execute("SELECT sqlcipher_export('enc')").fetchall()
            connection.execute("DETACH DATABASE enc")
        finally:
            connection.close()
        _verify_export(source, target, key)
    except Exception as exc:
        target.unlink(missing_ok=True)
        if isinstance(exc, ConversionError):
            raise
        raise ConversionError(f"Encryption of the database failed: {exc}") from exc


def list_plaintext_backups(backups_dir: Path) -> list[Path]:
    """Return the newmoney_*.db files of backups_dir that are plaintext SQLite, sorted by name."""
    if not backups_dir.is_dir():
        return []
    return sorted(
        path
        for path in backups_dir.glob("newmoney_*.db")
        if path.is_file() and is_plaintext_sqlite(path)
    )
