"""Open SQLCipher databases with a raw 32-byte key and detect plaintext SQLite files."""

from pathlib import Path

import sqlcipher3.dbapi2 as sqlcipher_dbapi

PLAINTEXT_HEADER = b"SQLite format 3\x00"
KEY_LENGTH = 32
SQLITE_NOTADB = 26  # result code SQLCipher reports when the key does not decrypt the file


class WrongKeyError(Exception):
    """Raised when a database cannot be read with the given key."""


def _is_wrong_key_error(exc: sqlcipher_dbapi.DatabaseError) -> bool:
    """Tell whether exc is the "file is not a database" error a wrong key produces."""
    return getattr(exc, "sqlite_errorcode", None) == SQLITE_NOTADB or "file is not a database" in str(exc)


def connect(path: Path, key: bytes, check_same_thread: bool = True) -> sqlcipher_dbapi.Connection:
    """Open path with the raw key and validate it by reading sqlite_master.

    PRAGMA key is the first statement run on the connection. The key is passed as raw
    hex ("x'<hex>'") so SQLCipher skips its own passphrase derivation. A missing file is
    created encrypted with this key. Raises WrongKeyError (and closes the connection)
    when the key does not match the file; any other database error (locked file, I/O error)
    propagates unchanged.
    """
    if len(key) != KEY_LENGTH:
        raise ValueError(f"The database key must be {KEY_LENGTH} bytes long")
    conn = sqlcipher_dbapi.connect(str(path), check_same_thread=check_same_thread)
    try:
        conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlcipher_dbapi.DatabaseError as exc:
        conn.close()
        if not _is_wrong_key_error(exc):
            raise
        raise WrongKeyError("The database cannot be opened with this key") from exc
    return conn


def is_plaintext_sqlite(path: Path) -> bool:
    """Return True when path starts with the standard (unencrypted) SQLite header."""
    with open(path, "rb") as handle:
        return handle.read(len(PLAINTEXT_HEADER)) == PLAINTEXT_HEADER
