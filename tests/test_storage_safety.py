"""Ways the stored data could be lost or damaged: backups, restores, and the deletion of an old folder."""

import os
import shutil
import threading
import time
import zipfile
from pathlib import Path

import pytest

import backend.database as db_module
from backend.security.sqlcipher import connect
from backend.services import data_folder, full_export
from backend.services.backup import create_backup, prune_automatic_backups
from tests.security_helpers import TEST_KEY
from tests.test_backup import _make_encrypted_db
from tests.test_full_export import (  # noqa: F401  (fixtures)
    PASSWORD,
    client,
    download_export,
    fast_kdf,
    fresh_runtime,
    read_marker,
    set_marker,
)


def _integrity_and_count(path: Path) -> tuple[str, int]:
    """Integrity check result and number of accounts of an encrypted database file."""
    connection = connect(path, TEST_KEY)
    try:
        status = connection.execute("PRAGMA integrity_check").fetchone()[0]
        return status, connection.execute("SELECT count(*) FROM accounts").fetchone()[0]
    finally:
        connection.close()


def test_backup_taken_during_a_large_write_holds_only_committed_data():
    """A writer whose changed pages already reached the file (not committed yet) must not end up in the backup."""
    db_path = db_module.DB_PATH
    with db_module.engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE filler (body TEXT)")
        for _ in range(300):
            conn.exec_driver_sql("INSERT INTO filler (body) VALUES (?)", ("a" * 2000,))
    writer = connect(db_path, TEST_KEY, check_same_thread=False)
    writer.isolation_level = None
    writer.execute("PRAGMA cache_size = 1")  # spills changed pages to the database file before the commit
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("UPDATE filler SET body = ?", ("b" * 2000,))

    release = threading.Timer(0.5, writer.commit)
    release.start()
    try:
        backup = create_backup(db_path, db_module.BACKUPS_DIR)
    finally:
        release.join()
        writer.close()

    connection = connect(backup, TEST_KEY)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        versions = connection.execute("SELECT DISTINCT substr(body, 1, 1) FROM filler").fetchall()
        assert versions in ([("a",)], [("b",)]), "the backup mixes committed and uncommitted rows"
    finally:
        connection.close()


def test_backup_taken_inside_a_pending_write_does_not_wait_on_itself():
    """Some callers back up while their own session already wrote: the backup must not deadlock on it."""
    conn = db_module.engine.connect()
    try:
        conn.exec_driver_sql("INSERT INTO settings (key, value) VALUES ('pending', '1')")
        started = time.monotonic()
        create_backup(db_module.DB_PATH, db_module.BACKUPS_DIR)
        assert time.monotonic() - started < 2
    finally:
        conn.rollback()
        conn.close()


def test_a_backup_is_dated_when_it_was_taken(tmp_path):
    """A database last written long ago gives a backup dated now, or "Nettoyer" would delete it first."""
    database_file = tmp_path / "newmoney.db"
    _make_encrypted_db(database_file)
    os.utime(database_file, (1_500_000_000, 1_500_000_000))

    backup = create_backup(database_file, tmp_path / "backups")

    assert abs(backup.stat().st_mtime - time.time()) < 60


def test_a_backup_cut_short_by_a_full_disk_leaves_no_file(tmp_path, monkeypatch):
    """A half written copy would be listed, restored in vain, and counted among the newest by the cleanup."""
    database_file = tmp_path / "newmoney.db"
    _make_encrypted_db(database_file)
    backups = tmp_path / "backups"
    good = create_backup(database_file, backups)

    def full_disk(source, target, **kwargs):
        Path(target).write_bytes(b"debut")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(shutil, "copyfile", full_disk)
    monkeypatch.setattr(shutil, "copy2", full_disk)
    with pytest.raises(OSError):
        create_backup(database_file, backups)

    assert list(backups.iterdir()) == [good]
    assert prune_automatic_backups(backups, keep=1)["deleted"] == []


def test_restore_waits_for_a_request_still_reading_the_base(client):  # noqa: F811
    """Without the wait, Windows refuses to replace the open file (500); Linux would replace it under a writer."""
    set_marker("sauvegarde")
    name = client.post("/backup").json()["filename"]
    set_marker("apres")

    started = threading.Event()

    def slow_request():
        with db_module.track_session(), db_module.engine.connect() as conn:
            conn.exec_driver_sql("SELECT count(*) FROM settings").fetchone()
            started.set()
            time.sleep(0.7)

    worker = threading.Thread(target=slow_request)
    worker.start()
    started.wait(5)
    response = client.post(f"/backups/{name}/restore")
    worker.join()

    assert response.status_code == 200, response.text


def test_full_restore_does_not_block_the_request_it_waits_for(client, monkeypatch):  # noqa: F811
    """A running request ends through the event loop: waiting on the loop itself would always time out."""
    from backend.routers import accounts, system

    content = download_export(client)
    monkeypatch.setattr(system, "RESTORE_WAIT_SECONDS", 3.0)
    entered = threading.Event()
    listing = accounts.accounts_service.list_accounts

    def slow_listing(*args, **kwargs):
        entered.set()
        time.sleep(1.0)
        return listing(*args, **kwargs)

    monkeypatch.setattr(accounts.accounts_service, "list_accounts", slow_listing)
    with client:  # one event loop shared by both requests
        running = threading.Thread(target=lambda: client.get("/accounts"))
        running.start()
        assert entered.wait(5)
        response = client.post(
            "/export/restore", files={"file": ("export.zip", content)}, data={"password": PASSWORD}
        )
        running.join()

    assert response.status_code == 200, response.text


def test_full_restore_keeps_the_old_base_when_the_key_file_cannot_be_replaced(tmp_path, monkeypatch):
    """A new base next to the old key file opens with no password at all: both change, or neither."""
    workdir, root = tmp_path / "work", tmp_path / "root"
    for base, label in ((workdir, b"new"), (root, b"old")):
        (base / "data").mkdir(parents=True)
        (base / "data" / "newmoney.db").write_bytes(label + b" database")
        (base / "data" / "newmoney.keys.json").write_bytes(label + b" keys")
    real_replace = os.replace

    def locked_keyfile(source, target):
        if Path(target).name == "newmoney.keys.json":
            raise PermissionError("in use")
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", locked_keyfile)
    with pytest.raises(PermissionError):
        full_export.install_unpacked(workdir, root)

    assert (root / "data" / "newmoney.db").read_bytes() == b"old database"
    assert (root / "data" / "newmoney.keys.json").read_bytes() == b"old keys"
    assert sorted(path.name for path in (root / "data").iterdir()) == ["newmoney.db", "newmoney.keys.json"]


def test_a_damaged_export_is_refused_with_a_message(client, tmp_path):  # noqa: F811
    """A flipped byte in the compressed database is an ArchiveError, not an unhandled zlib error."""
    content = bytearray(download_export(client))
    archive_path = tmp_path / "export.zip"
    archive_path.write_bytes(content)
    with zipfile.ZipFile(archive_path) as archive:
        info = archive.getinfo("data/newmoney.db")
    start = info.header_offset + 30 + len(info.filename)
    content[start : start + 8] = b"\xff" * 8
    archive_path.write_bytes(content)

    with pytest.raises(full_export.ArchiveError):
        full_export.unpack_and_check(archive_path, PASSWORD, tmp_path / "work")


def test_a_full_disk_while_unpacking_is_said_as_such(client, tmp_path, monkeypatch):  # noqa: F811
    """The user must not be told their export is not an export when the disk is full."""
    archive_path = tmp_path / "export.zip"
    archive_path.write_bytes(download_export(client))

    def full_disk(source, target, *args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(shutil, "copyfileobj", full_disk)
    with pytest.raises(full_export.ArchiveError, match="Espace disque"):
        full_export.unpack_and_check(archive_path, PASSWORD, tmp_path / "work")


def test_old_folder_that_cannot_be_listed_is_not_reported_deleted(tmp_path, monkeypatch):
    """C-245: an access refused on the listing deleted nothing and answered "deleted"."""
    old, new = tmp_path / "old", tmp_path / "new"
    for folder in (old, new):
        (folder / "data").mkdir(parents=True)
        (folder / "data" / "newmoney.db").write_bytes(b"base")
    real_scandir = os.scandir

    def refused(path="."):
        if Path(path) == old:
            raise PermissionError(13, "Access is denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", refused)
    with pytest.raises(data_folder.OldFolderError):
        data_folder.delete_old_folder(old, new)
    monkeypatch.undo()

    assert (old / "data" / "newmoney.db").is_file()
