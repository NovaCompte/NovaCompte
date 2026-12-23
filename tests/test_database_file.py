"""A database another program holds open is never replaced nor deleted, on a Mac too.

Windows refuses by itself to replace or delete an open file. macOS does it without a word, under a
program that goes on writing: NovaCompte asks first (backend.services.database_file). The tests that
need a real Mac say so; the others pretend, so that they also run on Windows.
"""

import contextlib
import hashlib
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

import backend.database as db_module
from backend import platforms
from backend.routers import security as security_routes
from backend.routers import system as system_routes
from backend.services import backup, data_folder, database_file, full_export, mny_rebuild
from backend.services.errors import ConflictError
from tests.security_helpers import TEST_KEY
from tests.test_security_convert import _make_encrypted_database, _make_plain_database

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="asks a real macOS which programs hold a file")


@contextlib.contextmanager
def idle_connection_elsewhere(path: Path):
    """Another process opens path with sqlite3, reads it once and then does nothing, until the block ends."""
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute('SELECT count(*) FROM sqlite_master').fetchall();"
         " print('open', flush=True); sys.stdin.read()", str(path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "open"
        yield
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)


@pytest.fixture
def pretend_mac(monkeypatch):
    """The code believes it runs on a Mac; held says what the system answers about every file."""
    monkeypatch.setattr(platforms, "is_mac", lambda: True)
    monkeypatch.setattr(database_file, "ATTEMPT_DELAY_SECONDS", 0)
    answer = {"held": True}
    monkeypatch.setattr(database_file, "_held_on_mac", lambda path: answer["held"])
    return answer


def snapshot(root: Path) -> dict[str, str]:
    """Every file under root with its SHA-256."""
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def account_folder(root: Path, plain: bool = False) -> Path:
    """An account folder with a real database, a key file, side files, a backup and an import."""
    for name in data_folder.FOLDER_LAYOUT:
        (root / name).mkdir(parents=True)
    database = root / "data" / "newmoney.db"
    (_make_plain_database if plain else _make_encrypted_database)(database)
    for suffix in ("-wal", "-shm", "-journal"):
        if not plain:
            database.with_name(database.name + suffix).write_bytes(b"side file")
    (root / "data" / "newmoney.keys.json").write_bytes(b"{}")
    (root / "imports" / "releve.qif").write_bytes(b"!Type:Bank\n")
    return root


# --- What the system answers -------------------------------------------------------------------


@mac_only
def test_an_idle_connection_counts_as_open(tmp_path):
    """An idle SQLite connection holds no lock: the file being open is what matters."""
    base = tmp_path / "Mes données" / "newmoney.db"
    base.parent.mkdir()
    sqlite3.connect(base).close()
    with idle_connection_elsewhere(base):
        assert database_file.database_held(base) is True
    assert database_file.database_held(base) is False


@pytest.mark.parametrize("failure", [FileNotFoundError("lsof"), subprocess.TimeoutExpired("lsof", 5)])
def test_a_check_that_cannot_run_means_held(monkeypatch, tmp_path, failure):
    def broken(*args, **kwargs):
        raise failure

    monkeypatch.setattr(database_file.subprocess, "run", broken)
    assert database_file._held_on_mac(tmp_path / "newmoney.db") is True


@pytest.mark.parametrize("code, out, err, held", [
    (0, "412\n", "", True),
    (1, "", "", False),
    (1, "", "lsof: status error on newmoney.db: Permission denied", True),
    (2, "", "", True),
])
def test_the_answers_of_lsof(monkeypatch, tmp_path, code, out, err, held):
    monkeypatch.setattr(database_file.subprocess, "run",
                        lambda *args, **kwargs: subprocess.CompletedProcess(args, code, out, err))
    assert database_file._held_on_mac(tmp_path / "newmoney.db") is held


def test_a_missing_database_is_held_by_nobody(pretend_mac, tmp_path):
    assert database_file.database_held(tmp_path / "newmoney.db") is False


def test_the_check_is_tried_again_before_answering_held(pretend_mac, monkeypatch, tmp_path):
    base = tmp_path / "newmoney.db"
    base.write_bytes(b"base")
    answers = iter([True, True, False])
    monkeypatch.setattr(database_file, "_held_on_mac", lambda path: next(answers))
    assert database_file.database_held(base) is False


# --- Every path that replaces or deletes a database ---------------------------------------------


def _use_folder(monkeypatch, root: Path) -> None:
    """Point the database paths of the process at root."""
    for name, value in {"DATA_ROOT": root, "DATA_DIR": root / "data", "BACKUPS_DIR": root / "backups",
                        "DB_PATH": root / "data" / "newmoney.db"}.items():
        monkeypatch.setattr(db_module, name, value)


def _delete_forever(root, work, monkeypatch):
    data_folder.delete_folder_forever(root, [])


def _delete_old(root, work, monkeypatch):
    for name in ("data/newmoney.db", "data/newmoney.keys.json", "imports/releve.qif"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_bytes((root / name).read_bytes())
    for suffix in ("-wal", "-shm", "-journal"):
        (root / "data" / f"newmoney.db{suffix}").unlink()
    data_folder.delete_old_folder(root, work)


def _restore_backup(root, work, monkeypatch):
    source = work / "source.db"
    _make_encrypted_database(source)
    backup.restore_from_file(source, root / "data" / "newmoney.db", root / "backups", TEST_KEY)


def _install_export(root, work, monkeypatch):
    (work / "data").mkdir()
    (work / "data" / "newmoney.db").write_bytes(b"new base")
    (work / "data" / "newmoney.keys.json").write_bytes(b"new keys")
    full_export.install_unpacked(work, root)


def _rebuild_from_money(root, work, monkeypatch):
    mny_rebuild.rebuild({}, root / "data" / "newmoney.db", root / "backups", TEST_KEY)


REPLACING = [
    pytest.param(_delete_forever, data_folder.FolderNotDeletable, id="delete a folder for good"),
    pytest.param(_delete_old, data_folder.OldFolderNotDeletable, id="delete the old folder after a move"),
    pytest.param(_restore_backup, ConflictError, id="restore a backup"),
    pytest.param(_install_export, ConflictError, id="restore a full export"),
    pytest.param(_rebuild_from_money, ConflictError, id="Money import"),
]


@pytest.mark.parametrize("operation, error", REPLACING)
def test_nothing_is_touched_when_the_base_is_held(pretend_mac, tmp_path, monkeypatch, operation, error):
    root, work = account_folder(tmp_path / "comptes"), tmp_path / "travail"
    work.mkdir()
    seen = {}
    real = database_file.database_held

    def held(path):
        seen.setdefault("before", snapshot(root))  # what the folder holds when the question is asked
        return real(path)

    monkeypatch.setattr(database_file, "database_held", held)
    with pytest.raises(error) as refused:
        operation(root, work, monkeypatch)
    assert "ouverte par un autre programme" in str(refused.value)
    assert snapshot(root) == seen["before"]
    assert (root / "data" / "newmoney.db").is_file()


def test_a_plain_database_held_open_is_not_converted(pretend_mac, tmp_path, monkeypatch):
    root = account_folder(tmp_path / "comptes", plain=True)
    _use_folder(monkeypatch, root)
    before = snapshot(root)
    with pytest.raises(ConflictError):
        security_routes._convert_plain_database("un mot de passe de test")
    assert snapshot(root) == before


def test_a_full_restore_refused_writes_nothing_at_all(pretend_mac, tmp_path, monkeypatch):
    """The question comes before the safety copies too: a refusal leaves no trace in the backups folder."""
    root = account_folder(tmp_path / "comptes")
    _use_folder(monkeypatch, root)
    monkeypatch.setattr(full_export, "unpack_and_check", lambda *args: b"")
    upload = type("Upload", (), {"file": open(root / "imports" / "releve.qif", "rb"), "filename": "export.zip"})()
    before = snapshot(root)
    with upload.file, pytest.raises((ConflictError, HTTPException)) as refused:
        system_routes.restore_full_export_endpoint(None, upload, "mot de passe")
    assert "ouverte par un autre programme" in str(getattr(refused.value, "detail", refused.value))
    assert snapshot(root) == before


# --- Windows and the Docker server do as before --------------------------------------------------


@pytest.mark.parametrize("operation", [_delete_forever, _delete_old, _restore_backup, _install_export])
def test_outside_a_mac_the_question_is_never_asked(tmp_path, monkeypatch, operation):
    """The Docker image has no lsof: asking there would refuse every restore."""
    monkeypatch.setattr(platforms, "is_mac", lambda: False)
    monkeypatch.setattr(database_file.subprocess, "run", lambda *a, **k: pytest.fail("lsof called"))
    root, work = account_folder(tmp_path / "comptes"), tmp_path / "travail"
    work.mkdir()
    operation(root, work, monkeypatch)


def test_a_free_base_is_replaced_on_a_mac(pretend_mac, tmp_path, monkeypatch):
    pretend_mac["held"] = False
    root, work = account_folder(tmp_path / "comptes"), tmp_path / "travail"
    work.mkdir()
    _install_export(root, work, monkeypatch)
    assert (root / "data" / "newmoney.db").read_bytes() == b"new base"
