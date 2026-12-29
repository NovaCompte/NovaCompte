"""The schema number of the database (PRAGMA user_version) and the refusal of a base written by a newer NovaCompte.

An older program would replay its migrations on a base it does not know. It must refuse the
base before any write, wherever it comes from: unlock, recovery key, backup, uploaded file,
full export, first-run import, plaintext conversion.
"""

import errno
import hashlib
import io
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

import backend.database as db_module
from backend import runtime
from backend.main import app
from backend.security import keys, sqlcipher
from backend.security import state as state_module
from backend.security.state import UPDATE_BACKUP_LABEL, security_state
from backend.services.backup import backup_label, restore_from_file
from backend.services.errors import NewerDatabaseError
from tests.security_helpers import TEST_KEY

PASSWORD = "mot de passe schema"
NEW_PASSWORD = "un autre mot de passe"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
NEWER = db_module.SCHEMA_VERSION + 1

SCHEMA_FINGERPRINTS = {
    1: "8d7b0191d0f5dba8",
    2: "71298433e86b6095",
    3: "61498210c814710a",
}
"""Fingerprint of the tables and migrations for each schema number (see test_a_schema_change_needs_a_new_number)."""


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs: the routes run the real derivation."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def fresh_runtime(monkeypatch):
    """No restart nor stop requested before each test, and outside launcher mode."""
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)


@pytest.fixture
def client() -> TestClient:
    """A client of the app whose isolated base (TEST_KEY) has a key file under PASSWORD."""
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)
    return TestClient(app)


def read_version(path: Path) -> int:
    """Return the schema number of the encrypted database path."""
    connection = sqlcipher.connect(path, TEST_KEY)
    try:
        return connection.execute("PRAGMA user_version").fetchone()[0]
    finally:
        connection.close()


def set_version(path: Path, version: int) -> None:
    """Write a schema number in the encrypted database path."""
    connection = sqlcipher.connect(path, TEST_KEY)
    try:
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
    finally:
        connection.close()


def lock_with_version(version: int) -> bytes:
    """Lock the application, number its base version, and return the bytes of the file."""
    security_state.lock()
    set_version(db_module.DB_PATH, version)
    return db_module.DB_PATH.read_bytes()


def make_newer_plaintext_base(path: Path) -> bytes:
    """Create a plaintext NovaCompte base numbered NEWER; return the bytes of the file."""
    connection = sqlite3.connect(path)
    try:
        for table in ("accounts", "transactions", "categories", "persons"):
            connection.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
        connection.execute(f"PRAGMA user_version = {NEWER}")
        connection.commit()
    finally:
        connection.close()
    return path.read_bytes()


def folder_content(folder: Path) -> dict[str, bytes]:
    """Return every file of folder (subfolders included) with its bytes; an absent folder is empty."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def assert_asks_for_an_update(response, status_code: int) -> None:
    """The answer is a refusal whose French message says to update NovaCompte."""
    assert response.status_code == status_code, response.text
    assert "version plus récente" in response.json()["detail"]
    assert "mettez NovaCompte à jour" in response.json()["detail"]


# ---- The number is written ----


def test_a_new_base_carries_the_schema_number(tmp_path):
    path = tmp_path / "new.db"
    engine = db_module.create_db_engine(path, TEST_KEY)
    db_module.init_db(engine)
    engine.dispose()

    assert db_module.SCHEMA_VERSION >= 1
    assert read_version(path) == db_module.SCHEMA_VERSION


def test_a_base_without_number_opens_and_gets_it(client):
    lock_with_version(0)

    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200

    security_state.lock()
    assert read_version(db_module.DB_PATH) == db_module.SCHEMA_VERSION


def test_a_base_with_the_same_number_opens_and_is_not_rewritten(client):
    before = lock_with_version(db_module.SCHEMA_VERSION)

    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200

    security_state.lock()
    assert db_module.DB_PATH.read_bytes() == before


def test_a_failed_migration_leaves_the_base_without_number(tmp_path, monkeypatch):
    path = tmp_path / "old.db"

    def fail(engine):
        raise RuntimeError("stop")

    monkeypatch.setattr(db_module, "seed_dashboard", fail)
    engine = db_module.create_db_engine(path, TEST_KEY)
    with pytest.raises(RuntimeError, match="stop"):
        db_module.init_db(engine)
    engine.dispose()

    assert read_version(path) == 0


# ---- A newer base is not opened ----


def test_unlock_refuses_a_newer_base_and_leaves_the_folder_unchanged(client, monkeypatch):
    monkeypatch.setattr(security_state, "startup_backup_done", False)
    lock_with_version(NEWER)
    before = folder_content(db_module.DATA_ROOT)

    response = client.post("/security/unlock", json={"password": PASSWORD})

    assert_asks_for_an_update(response, 409)
    assert security_state.status() == "locked"
    assert folder_content(db_module.DATA_ROOT) == before


def test_recovery_refuses_a_newer_base_and_keeps_the_password(client):
    lock_with_version(NEWER)
    before = folder_content(db_module.DATA_ROOT)

    response = client.post(
        "/security/recover",
        json={"recovery_key": keys.format_recovery_key(TEST_KEY), "new_password": NEW_PASSWORD},
    )

    assert_asks_for_an_update(response, 409)
    assert folder_content(db_module.DATA_ROOT) == before


def test_conversion_refuses_a_newer_plaintext_base(client):
    security_state.lock()
    db_module.DB_PATH.unlink()
    make_newer_plaintext_base(db_module.DB_PATH)
    before = folder_content(db_module.DATA_ROOT)
    assert security_state.status() == "convert"

    response = client.post("/security/setup", json={"password": NEW_PASSWORD})

    assert_asks_for_an_update(response, 409)
    assert folder_content(db_module.DATA_ROOT) == before


# ---- A newer base is not restored ----


def test_restore_refuses_a_newer_backup_and_takes_no_safety_backup(client):
    filename = client.post("/backup").json()["filename"]
    set_version(db_module.BACKUPS_DIR / filename, NEWER)
    before = folder_content(db_module.DATA_ROOT)

    response = client.post(f"/backups/{filename}/restore")

    assert_asks_for_an_update(response, 409)
    assert folder_content(db_module.DATA_ROOT) == before
    assert client.get("/accounts").status_code == 200, "the base in use stays open"


def test_restore_refuses_a_newer_uploaded_file(client, tmp_path):
    filename = client.post("/backup").json()["filename"]
    uploaded = tmp_path / "uploaded.db"
    (db_module.BACKUPS_DIR / filename).rename(uploaded)
    set_version(uploaded, NEWER)
    before = folder_content(db_module.DATA_ROOT)

    response = client.post("/backups/restore-upload", files={"file": ("newmoney.db", uploaded.read_bytes())})

    assert_asks_for_an_update(response, 409)
    assert folder_content(db_module.DATA_ROOT) == before


def test_restore_refuses_a_newer_plaintext_backup(tmp_path):
    source = tmp_path / "plain.db"
    make_newer_plaintext_base(source)
    before = folder_content(db_module.DATA_ROOT)

    with pytest.raises(NewerDatabaseError):
        restore_from_file(source, db_module.DB_PATH, db_module.BACKUPS_DIR, TEST_KEY)

    assert folder_content(db_module.DATA_ROOT) == before


def test_restore_accepts_a_backup_without_number(client):
    filename = client.post("/backup").json()["filename"]
    set_version(db_module.BACKUPS_DIR / filename, 0)

    assert client.post(f"/backups/{filename}/restore").status_code == 200


def newer_export(client: TestClient) -> bytes:
    """Return a full export whose base is numbered NEWER; the base in use gets its own number back."""
    set_version(db_module.DB_PATH, NEWER)
    content = client.get("/export/full?imports=0").content
    set_version(db_module.DB_PATH, db_module.SCHEMA_VERSION)
    return content


def test_restore_refuses_a_newer_full_export(client):
    content = newer_export(client)
    before = folder_content(db_module.DATA_ROOT)

    response = client.post(
        "/export/restore", files={"file": ("export.zip", io.BytesIO(content))}, data={"password": PASSWORD}
    )

    assert_asks_for_an_update(response, 400)
    assert folder_content(db_module.DATA_ROOT) == before
    assert security_state.status() == "unlocked"


def empty_the_install() -> None:
    """Lock and remove the base and its key file: the state is setup, as at a first run."""
    security_state.lock()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink()
    assert security_state.status() == "setup"


def test_first_run_refuses_a_newer_full_export(client):
    content = newer_export(client)
    empty_the_install()

    response = client.post(
        "/security/restore-export", files={"file": ("export.zip", io.BytesIO(content))}, data={"password": PASSWORD}
    )

    assert_asks_for_an_update(response, 400)
    assert security_state.status() == "setup"


def test_first_run_refuses_a_newer_existing_base(client):
    content = lock_with_version(NEWER)
    empty_the_install()

    response = client.post(
        "/security/import-existing",
        files={"file": ("newmoney.db", content)},
        data={"recovery_key": keys.format_recovery_key(TEST_KEY), "new_password": NEW_PASSWORD},
    )

    assert_asks_for_an_update(response, 400)
    assert security_state.status() == "setup"


# ---- The number follows the schema ----


def schema_fingerprint() -> str:
    """Return a digest of every table (columns, types, nullability) and of the migrations init_db may run."""
    lines = [
        f"{table.name}.{column.name} {column.type!r} {column.nullable}"
        for table in SQLModel.metadata.tables.values()
        for column in table.columns
    ]
    lines += [name for name in vars(db_module) if re.match(r"migrate_\w+$", name)]
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()[:16]


def test_a_schema_change_needs_a_new_number():
    """A changed table or a new migration without a new SCHEMA_VERSION would leave older programs open to the base."""
    assert SCHEMA_FINGERPRINTS.get(db_module.SCHEMA_VERSION) == schema_fingerprint(), (
        "The schema changed: add 1 to SCHEMA_VERSION in backend/database.py, then add the new number and "
        f"{schema_fingerprint()!r} to SCHEMA_FINGERPRINTS (never edit the line of a published number)"
    )


# ---- A backup from before the update (I-283) ----


def backup_versions() -> dict[str | None, int]:
    """Return the schema number of each backup of the folder, by its name (None without a name)."""
    return {backup_label(path.name): read_version(path) for path in db_module.BACKUPS_DIR.glob("newmoney_*.db")}


def test_an_older_base_is_backed_up_before_its_migrations(client, monkeypatch):
    """The named copy still has the old number, so the previous NovaCompte can restore it."""
    monkeypatch.setattr(security_state, "startup_backup_done", False)
    before = lock_with_version(0)

    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200

    assert backup_versions() == {UPDATE_BACKUP_LABEL: 0}
    (copy,) = db_module.BACKUPS_DIR.glob("newmoney_*.db")
    assert copy.read_bytes() == before
    assert security_state.startup_backup_done is True


def test_a_current_base_only_gets_the_ordinary_startup_backup(client, monkeypatch):
    monkeypatch.setattr(security_state, "startup_backup_done", False)
    lock_with_version(db_module.SCHEMA_VERSION)

    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200

    assert backup_versions() == {None: db_module.SCHEMA_VERSION}


def test_a_failed_update_keeps_a_single_copy_of_the_old_base(client, monkeypatch):
    """Trying again after a failed migration does not pile up copies, and the good one stays."""
    monkeypatch.setattr(security_state, "startup_backup_done", False)
    lock_with_version(0)

    def fail(engine):
        raise RuntimeError("stop")

    with monkeypatch.context() as patch:
        patch.setattr(db_module, "seed_dashboard", fail)
        for _ in range(2):
            with pytest.raises(RuntimeError, match="stop"):
                security_state.unlock_with_key(TEST_KEY)

    assert backup_versions() == {UPDATE_BACKUP_LABEL: 0}


def test_a_full_disk_leaves_the_old_base_untouched(client, monkeypatch):
    """Without the copy the update does not start: the answer says why and the old base stays usable."""
    monkeypatch.setattr(security_state, "startup_backup_done", False)
    before = lock_with_version(0)

    def full_disk(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(state_module, "create_backup", full_disk)
    response = client.post("/security/unlock", json={"password": PASSWORD})

    assert response.status_code == 507
    assert "Libérez de la place" in response.json()["detail"]
    assert security_state.status() == "locked"
    assert db_module.DB_PATH.read_bytes() == before
