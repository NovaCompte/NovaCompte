"""Tests for the in-memory security state: status machine, on-demand engine, idle lock, throttle."""

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

import backend.database as db_module
from backend.database import DatabaseLocked
from backend.main import app
from backend.models import Setting
from backend.security.keys import keyfile_path
from backend.security.sqlcipher import WrongKeyError, connect
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY


class FakeClock:
    """Manually advanced clock, injected into the security state in place of time.monotonic."""

    def __init__(self) -> None:
        """Start at an arbitrary non-zero time."""
        self.now = 1000.0

    def __call__(self) -> float:
        """Return the current simulated time in seconds."""
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the simulated time forward."""
        self.now += seconds


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    """Install a fake clock on the security state and re-arm the idle deadline on it."""
    fake = FakeClock()
    monkeypatch.setattr(security_state, "clock", fake)
    security_state.touch()
    return fake


@pytest.fixture
def fresh_paths(tmp_path, monkeypatch) -> Path:
    """Point the database paths at an empty folder and leave the state locked; return the data dir."""
    data_dir = tmp_path / "fresh" / "data"
    monkeypatch.setattr(db_module, "DB_PATH", data_dir / "newmoney.db")
    monkeypatch.setattr(db_module, "DATA_DIR", data_dir)
    monkeypatch.setattr(db_module, "BACKUPS_DIR", tmp_path / "fresh" / "backups")
    security_state.lock()
    return data_dir


def _make_plain_db(path: Path) -> None:
    """Create a plaintext SQLite file at path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.commit()
    conn.close()


def _make_encrypted_db(path: Path) -> None:
    """Create a SQLCipher database encrypted with TEST_KEY at path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path, TEST_KEY)
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.commit()
    conn.close()


def _make_keyfile(data_dir: Path) -> None:
    """Create a placeholder key file (status only looks at its existence)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    keyfile_path(data_dir).write_text("{}", encoding="utf-8")


def test_status_setup_when_no_database_and_no_keyfile(fresh_paths):
    """Neither a database nor a key file means first launch."""
    assert security_state.status() == "setup"


def test_status_convert_when_plaintext_database_without_keyfile(fresh_paths):
    """A plaintext database with no key file must be converted."""
    _make_plain_db(db_module.DB_PATH)
    assert security_state.status() == "convert"


def test_status_keyfile_missing_when_encrypted_database_without_keyfile(fresh_paths):
    """An encrypted database with no key file only opens with the recovery key."""
    _make_encrypted_db(db_module.DB_PATH)
    assert security_state.status() == "keyfile_missing"


def test_status_database_missing_when_keyfile_without_database(fresh_paths):
    """A key file with no database is reported as a missing database."""
    _make_keyfile(fresh_paths)
    assert security_state.status() == "database_missing"


def test_status_locked_when_database_and_keyfile_exist(fresh_paths):
    """Database and key file both present, nothing unlocked yet: locked."""
    _make_encrypted_db(db_module.DB_PATH)
    _make_keyfile(fresh_paths)
    assert security_state.status() == "locked"


def test_status_unlocked_after_unlock(fresh_paths):
    """A successful unlock switches the status to unlocked."""
    _make_encrypted_db(db_module.DB_PATH)
    _make_keyfile(fresh_paths)
    security_state.unlock_with_key(TEST_KEY)
    assert security_state.status() == "unlocked"


def test_empty_database_file_counts_as_absent(fresh_paths):
    """A zero-byte database file (left by an aborted first creation) does not block setup."""
    db_module.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db_module.DB_PATH.write_bytes(b"")
    assert security_state.status() == "setup"


def test_unlock_runs_migrations_and_one_startup_backup(fresh_paths, monkeypatch):
    """Unlocking creates the schema and takes a single startup backup, however often it is repeated."""
    monkeypatch.setattr(security_state, "startup_backup_done", False)
    assert not db_module.DB_PATH.exists()

    security_state.unlock_with_key(TEST_KEY)
    assert db_module.engine is not None
    with Session(db_module.engine) as session:
        assert session.connection().exec_driver_sql("SELECT count(*) FROM persons").scalar() == 0
    assert len(list(db_module.BACKUPS_DIR.glob("newmoney_*.db"))) == 1

    security_state.lock()
    security_state.unlock_with_key(TEST_KEY)
    assert len(list(db_module.BACKUPS_DIR.glob("newmoney_*.db"))) == 1


def test_unlock_with_wrong_key_stays_locked(fresh_paths):
    """A key that does not open the database raises and leaves the application locked."""
    _make_encrypted_db(db_module.DB_PATH)
    _make_keyfile(fresh_paths)

    with pytest.raises(WrongKeyError):
        security_state.unlock_with_key(bytes(32))

    assert db_module.engine is None
    assert security_state.status() == "locked"
    with pytest.raises(DatabaseLocked):
        security_state.current_key()


def test_lock_disposes_engine_and_clears_sessions(monkeypatch):
    """Locking disposes the pool, forgets the engine and the key, and invalidates every session."""
    engine = db_module.engine
    disposed = []
    monkeypatch.setattr(engine, "dispose", lambda *args, **kwargs: disposed.append(True))
    token = security_state.create_session()
    assert security_state.is_session_valid(token) is True
    assert security_state.current_key() == TEST_KEY

    security_state.lock()

    assert disposed == [True]
    assert db_module.engine is None
    assert security_state.is_session_valid(token) is False
    with pytest.raises(DatabaseLocked):
        security_state.current_key()


def test_sessions_are_stored_hashed():
    """The session token itself is never kept, only its SHA-256."""
    token = security_state.create_session()
    digest = hashlib.sha256(token.encode()).hexdigest()
    assert digest in security_state._sessions
    assert token not in security_state._sessions
    assert len(token) >= 43


def test_invalid_session_tokens_are_rejected():
    """None, empty and unknown tokens are not valid sessions."""
    assert security_state.is_session_valid(None) is False
    assert security_state.is_session_valid("") is False
    assert security_state.is_session_valid("not-a-token") is False


def test_idle_lock_after_default_15_minutes(clock):
    """Without activity the application locks after the default 15 minutes, not before."""
    security_state.unlock_with_key(TEST_KEY)
    clock.advance(15 * 60 - 1)
    assert security_state.lock_if_idle() is False
    assert security_state.status() == "unlocked"

    clock.advance(1)
    assert security_state.lock_if_idle() is True
    assert db_module.engine is None
    assert security_state.lock_if_idle() is False


def test_touch_postpones_lock(clock):
    """Activity pushes the idle deadline back by the full delay."""
    security_state.unlock_with_key(TEST_KEY)
    clock.advance(14 * 60)
    security_state.touch()
    clock.advance(14 * 60)
    assert security_state.lock_if_idle() is False

    clock.advance(60)
    assert security_state.lock_if_idle() is True


def test_idle_minutes_read_from_settings(clock):
    """The delay stored in settings (security.idle_minutes) is read at unlock."""
    with Session(db_module.engine) as session:
        session.add(Setting(key="security.idle_minutes", value="5"))
        session.commit()
    security_state.lock()
    security_state.unlock_with_key(TEST_KEY)

    clock.advance(5 * 60 - 1)
    assert security_state.lock_if_idle() is False
    clock.advance(1)
    assert security_state.lock_if_idle() is True


def test_invalid_stored_idle_minutes_fall_back_to_default(clock):
    """A stored delay that is not a number in 5..120 is ignored in favour of 15 minutes."""
    with Session(db_module.engine) as session:
        session.add(Setting(key="security.idle_minutes", value="abc"))
        session.commit()
    security_state.lock()
    security_state.unlock_with_key(TEST_KEY)

    clock.advance(14 * 60)
    assert security_state.lock_if_idle() is False
    clock.advance(60)
    assert security_state.lock_if_idle() is True


def test_set_idle_minutes_applies_immediately_and_validates(clock):
    """set_idle_minutes re-arms the deadline with the new delay and refuses values outside 5..120."""
    security_state.set_idle_minutes(30)
    clock.advance(29 * 60)
    assert security_state.lock_if_idle() is False
    clock.advance(60)
    assert security_state.lock_if_idle() is True

    with pytest.raises(ValueError):
        security_state.set_idle_minutes(4)
    with pytest.raises(ValueError):
        security_state.set_idle_minutes(121)


def test_throttle_sequence_per_client(clock):
    """Delays after consecutive failures are 1, 2, 4, 8, 16, then 30 s; clients are independent."""
    assert security_state.check_throttle("a") == 0
    observed = []
    for _ in range(7):
        security_state.record_failure("a")
        observed.append(security_state.check_throttle("a"))
    assert observed == [1, 2, 4, 8, 16, 30, 30]
    assert security_state.check_throttle("b") == 0

    clock.advance(10)
    assert security_state.check_throttle("a") == 20
    clock.advance(20)
    assert security_state.check_throttle("a") == 0

    security_state.record_success("a")
    security_state.record_failure("a")
    assert security_state.check_throttle("a") == 1


def test_request_after_idle_lock_gets_423(clock):
    """A request after the automatic lock gets 423 (never 500), and so do the ones after it."""
    with TestClient(app) as client:
        assert client.get("/persons").status_code == 200

        clock.advance(15 * 60)
        assert security_state.lock_if_idle() is True

        response = client.get("/persons")
        assert response.status_code == 423
        assert response.json() == {"detail": "NovaCompte est verrouillé"}
        assert client.get("/persons").status_code == 423
        assert client.get("/health").status_code == 200


def test_current_key_raises_database_locked_over_http():
    """A route that needs the key answers 423 when locked (DatabaseLocked mapped by the app)."""
    db_module.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    (db_module.BACKUPS_DIR / "newmoney_x.db").write_bytes(b"x")
    security_state.lock()
    with TestClient(app) as client:
        assert client.post("/backups/newmoney_x.db/restore").status_code == 423


def test_session_helpers_raise_database_locked_when_locked():
    """Both the route session dependency and the MCP tool session refuse to open without an engine."""
    from backend.mcp.session import tool_session

    security_state.lock()
    with pytest.raises(DatabaseLocked):
        next(db_module.get_db_session())
    with pytest.raises(DatabaseLocked):
        with tool_session():
            pass
