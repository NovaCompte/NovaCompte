"""Tests for the choice of the data folder at first launch and the move of the code folder's data there.

The code folder is never the real one: conftest points data_folder.legacy_root at tmp_path,
and the fixtures below fill that fake code folder.
"""

import contextlib
import os
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

import backend.database as db_module
from backend import app_settings, runtime
from backend.main import app
from backend.models import Setting
from backend.security import keys
from backend.security.sqlcipher import is_plaintext_sqlite
from backend.security.state import security_state
from backend.services import data_folder
from tests.security_helpers import TEST_KEY

pytestmark = pytest.mark.real_security

PASSWORD = "correct horse battery"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
NETWORK_MESSAGE = (
    "Une base sur un partage réseau peut s'abîmer si la connexion coupe pendant une écriture. "
    "Préférez un disque de cet ordinateur et mettez vos sauvegardes sur le réseau."
)
SAVED_MESSAGE = "Dossier enregistré : relancez NovaCompte"
PATH_NAMES = ("DATA_ROOT", "DATA_DIR", "BACKUPS_DIR", "IMPORTS_DIR", "LOGS_DIR", "DB_PATH")


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs so the routes that run the real derivation stay fast."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def fresh_runtime(monkeypatch) -> SimpleNamespace:
    """Start each test with no restart or stop requested, outside launcher mode, and a fake uvicorn server."""
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)
    server = SimpleNamespace(should_exit=False)
    runtime.attach_server(server)
    return server


@pytest.fixture(autouse=True)
def forget_throttle():
    """Clear the retry delay of the test client address after the test."""
    yield
    security_state.record_success("testclient")


def use_root(monkeypatch, root: Path | None) -> None:
    """Set the database paths as backend.database computes them at load for root (None: no folder chosen)."""
    values = dict.fromkeys(PATH_NAMES)
    if root is not None:
        values = {
            "DATA_ROOT": root,
            "DATA_DIR": root / "data",
            "BACKUPS_DIR": root / "backups",
            "IMPORTS_DIR": root / "imports",
            "LOGS_DIR": root / "logs",
            "DB_PATH": root / "data" / "newmoney.db",
        }
    for name, value in values.items():
        monkeypatch.setattr(db_module, name, value)


@pytest.fixture
def no_folder(monkeypatch) -> None:
    """Locked, and no data folder chosen yet: state choose_folder."""
    security_state.lock()
    use_root(monkeypatch, None)


@pytest.fixture
def missing_folder(monkeypatch, tmp_path) -> Path:
    """A data folder is set but absent (external disk unplugged): state data_dir_missing. Returns that folder."""
    security_state.lock()
    root = tmp_path / "Disque externe" / "NovaCompte"
    app_settings.write_data_dir(root)
    use_root(monkeypatch, root)
    return root


@pytest.fixture
def legacy() -> Path:
    """The fake code folder (see conftest), still without data."""
    root = data_folder.legacy_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def write_file(path: Path, content: bytes) -> Path:
    """Create path (and its folders) holding content; return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


@pytest.fixture
def legacy_data(legacy) -> Path:
    """Fill the fake code folder with a database, a key file, backups and imports; return the code folder."""
    write_file(legacy / "data" / "newmoney.db", b"SQLite base de 10 ans" * 500)
    write_file(legacy / "data" / "newmoney.keys.json", b'{"version": 1}')
    write_file(legacy / "backups" / "newmoney_20260101_120000.db", b"sauvegarde" * 300)
    write_file(legacy / "imports" / "releve-été.qif", "!Type:Bank\nD01/01/2026\n".encode())
    write_file(legacy / "imports" / "cache" / "categories.json", b"{}")
    return legacy


def tree_snapshot(root: Path) -> dict[str, tuple[int, int, str]]:
    """Map every file under root (relative POSIX path) to its size, modification time and SHA-256."""
    return {
        path.relative_to(root).as_posix(): (
            path.stat().st_size,
            path.stat().st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def digests(root: Path) -> dict[str, str]:
    """Map every file under root (relative POSIX path) to its SHA-256."""
    return {name: value[2] for name, value in tree_snapshot(root).items()}


def from_address(asgi_app, address: str):
    """Wrap asgi_app so every request seems to come from address (TestClient always says "testclient")."""

    async def wrapped(scope, receive, send):
        """Replace the client address of the scope, then call the wrapped application."""
        if scope["type"] in ("http", "websocket"):
            scope = {**scope, "client": (address, 50000)}
        await asgi_app(scope, receive, send)

    return wrapped


# ---- States ----


def test_status_is_choose_folder_without_a_setting(no_folder, monkeypatch, tmp_path):
    monkeypatch.setattr(app_settings, "default_data_dir", lambda: tmp_path / "Documents" / "NovaCompte")
    assert security_state.status() == "choose_folder"
    body = TestClient(app).get("/security/status").json()
    assert body == {
        "status": "choose_folder",
        "idle_minutes": None,
        "default_data_dir": str(tmp_path / "Documents" / "NovaCompte"),
        "legacy_data": False,
        "folder_count": 0,
    }


def test_status_shows_the_full_path_of_the_code_folder_data(no_folder, legacy_data):
    body = TestClient(app).get("/security/status").json()
    assert body["legacy_data"] is True
    assert body["legacy_path"] == str(legacy_data)
    assert body["default_data_dir"].endswith("NovaCompte")


def test_an_empty_database_file_in_the_code_folder_is_not_offered(no_folder, legacy):
    write_file(legacy / "data" / "newmoney.db", b"")
    assert data_folder.has_legacy_data() is False
    assert TestClient(app).get("/security/status").json()["legacy_data"] is False


def test_status_hides_the_folder_paths_from_another_device(no_folder, legacy_data):
    body = TestClient(from_address(app, "192.168.1.20")).get("/security/status").json()
    assert body == {"status": "choose_folder", "idle_minutes": None}


def test_folder_details_are_only_given_while_choosing_a_folder(legacy_data):
    body = TestClient(app).get("/security/status").json()
    assert body == {"status": "unlocked", "idle_minutes": None, "folder_count": 0}


def test_missing_folder_is_reported_and_nothing_is_created(missing_folder):
    """Review Focus 1: a configured folder that is absent is never recreated with an empty database."""
    with TestClient(app) as client:  # runs the lifespan, which creates the runtime folders
        assert security_state.status() == "data_dir_missing"
        body = client.get("/security/status").json()
        listed = app_settings.folder_for_path(missing_folder)
        assert body == {
            "status": "data_dir_missing",
            "idle_minutes": None,
            "data_dir": str(missing_folder),
            "folder_count": 1,
            "folder_id": listed.id,
            "folder_name": listed.name,
        }
        assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 409
        assert client.post("/security/setup", json={"password": PASSWORD}).status_code == 409
        assert client.post("/backup").status_code == 423
    with pytest.raises(db_module.DatabaseLocked):
        security_state.unlock_with_key(TEST_KEY)
    db_module.ensure_runtime_dirs()
    assert not missing_folder.parent.exists()


def test_missing_folder_is_checked_before_any_other_state(monkeypatch, tmp_path):
    """Even an unlocked application reports the folder that disappeared under it."""
    assert security_state.status() == "unlocked"
    monkeypatch.setattr(db_module, "DATA_ROOT", tmp_path / "gone")
    assert security_state.status() == "data_dir_missing"


def test_system_routes_answer_423_without_a_data_folder(no_folder, monkeypatch):
    """The data routes never dereference a missing path (500): they answer that NovaCompte is locked."""
    monkeypatch.setattr("backend.security.guard.authorize", lambda scope: None)
    client = TestClient(app)
    for method, path in (("get", "/backup/location"), ("get", "/backups"), ("post", "/backup"),
                         ("get", "/security/plaintext-backups"),
                         ("post", "/security/purge-plaintext-backups")):
        response = client.post(path, json={"filenames": []}) if method == "post" else client.get(path)
        assert response.status_code == 423, path
    response = client.post("/security/password", json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert response.status_code == 423


def test_password_routes_refuse_cleanly_without_a_data_folder(no_folder):
    client = TestClient(app)
    assert client.post("/security/setup", json={"password": PASSWORD}).status_code == 409
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 409
    assert client.post("/security/lock").status_code == 204


# ---- Choosing the folder ----


def test_choose_folder_prepares_the_layout_saves_the_setting_and_stops(no_folder, tmp_path, fresh_runtime):
    target = tmp_path / "Mes données"
    response = TestClient(app).post("/security/data-dir", json={"path": str(target)})
    assert response.status_code == 200
    assert response.json() == {"restart": True, "message": SAVED_MESSAGE}
    assert app_settings.read_data_dir() == target
    assert sorted(path.name for path in target.iterdir()) == ["backups", "data", "imports", "logs"]
    assert fresh_runtime.should_exit is True
    assert runtime.stop_requested() and not runtime.restart_requested()


def test_choose_folder_under_the_launcher_asks_for_a_restart(no_folder, tmp_path, monkeypatch, fresh_runtime):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "Données")})
    assert response.status_code == 200
    assert response.json() == {"restart": True}
    assert runtime.restart_requested()
    assert fresh_runtime.should_exit is False


def test_choose_folder_is_refused_once_configured(tmp_path):
    response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "ailleurs")})
    assert response.status_code == 409
    assert app_settings.read_data_dir() is None
    assert not (tmp_path / "ailleurs").exists()


def test_choose_folder_is_refused_once_a_folder_was_saved(no_folder, tmp_path):
    client = TestClient(app)
    assert client.post("/security/data-dir", json={"path": str(tmp_path / "premier")}).status_code == 200
    second = client.post("/security/data-dir", json={"path": str(tmp_path / "second")})
    assert second.status_code == 409
    assert app_settings.read_data_dir() == tmp_path / "premier"
    assert not (tmp_path / "second").exists()


@pytest.mark.parametrize("address", ["192.168.1.20", "fe80::1"])
def test_choose_folder_from_another_device_is_refused(no_folder, tmp_path, address):
    response = TestClient(from_address(app, address)).post("/security/data-dir", json={"path": str(tmp_path / "x")})
    assert response.status_code == 403
    assert app_settings.read_data_dir() is None
    assert not (tmp_path / "x").exists()


def test_network_folder_needs_a_confirmation(no_folder, tmp_path, monkeypatch):
    target = tmp_path / "nas" / "NovaCompte"
    monkeypatch.setattr(app_settings, "is_network_path", lambda path: True)
    client = TestClient(app)
    refused = client.post("/security/data-dir", json={"path": str(target)})
    assert refused.status_code == 409
    assert refused.json() == {"detail": NETWORK_MESSAGE, "network": True}
    assert app_settings.read_data_dir() is None and not target.exists()
    accepted = client.post("/security/data-dir", json={"path": str(target), "confirm_network": True})
    assert accepted.status_code == 200
    assert app_settings.read_data_dir() == target


def test_network_message_is_the_one_fixed_by_the_spec():
    assert data_folder.NETWORK_MESSAGE == NETWORK_MESSAGE


@pytest.mark.parametrize("text", ["", "   ", "Documents\\NovaCompte", "C:dossier"])
def test_a_relative_path_is_refused(no_folder, text):
    response = TestClient(app).post("/security/data-dir", json={"path": text})
    assert response.status_code == 422
    assert "chemin complet" in response.json()["detail"]
    assert app_settings.read_data_dir() is None


def test_a_folder_inside_the_application_folder_is_refused(no_folder, legacy_data):
    before = tree_snapshot(legacy_data)
    response = TestClient(app).post(
        "/security/data-dir", json={"path": str(legacy_data / "data" / "NovaCompte"), "migrate_legacy": True}
    )
    assert response.status_code == 422
    assert "en dehors du dossier de l'application" in response.json()["detail"]
    assert tree_snapshot(legacy_data) == before
    assert app_settings.read_data_dir() is None


def test_an_unusable_folder_is_refused(no_folder, tmp_path):
    blocker = write_file(tmp_path / "un fichier", b"pas un dossier")
    response = TestClient(app).post("/security/data-dir", json={"path": str(blocker)})
    assert response.status_code == 422
    assert "Impossible d'utiliser ce dossier" in response.json()["detail"]
    assert app_settings.read_data_dir() is None


def test_prepare_folder_turns_a_permission_error_into_a_french_message(tmp_path, monkeypatch):
    def refuse(self, *args, **kwargs):
        """Simulate a folder the user may not write into."""
        raise PermissionError("Accès refusé")

    monkeypatch.setattr(Path, "write_bytes", refuse)
    with pytest.raises(ValueError, match="Impossible d'utiliser ce dossier"):
        data_folder.prepare_folder(tmp_path / "protégé")


def test_prepare_folder_leaves_no_witness_file(tmp_path):
    data_folder.prepare_folder(tmp_path / "neuf")
    assert sorted(path.name for path in (tmp_path / "neuf").iterdir()) == ["backups", "data", "imports", "logs"]
    assert not any(path.is_file() for path in (tmp_path / "neuf").rglob("*"))


def test_a_folder_holding_a_database_is_adopted_without_any_write(no_folder, legacy_data, tmp_path):
    """Review Focus 2: a reinstall points at a folder that already holds a base: taken as is, no move."""
    target = tmp_path / "Ancienne installation"
    write_file(target / "data" / "newmoney.db", b"base existante" * 100)
    write_file(target / "data" / "newmoney.keys.json", b'{"version": 1, "existing": true}')
    write_file(target / "backups" / "newmoney_20250101_000000.db", b"vieille sauvegarde")
    target_before = tree_snapshot(target)
    folders_before = sorted(path.relative_to(target).as_posix() for path in target.rglob("*"))
    legacy_before = tree_snapshot(legacy_data)

    response = TestClient(app).post("/security/data-dir", json={"path": str(target), "migrate_legacy": True})

    assert response.status_code == 200
    assert tree_snapshot(target) == target_before
    assert sorted(path.relative_to(target).as_posix() for path in target.rglob("*")) == folders_before
    assert tree_snapshot(legacy_data) == legacy_before
    assert app_settings.read_data_dir() == target
    notice = response.json()["notice"]
    assert "contient déjà une base NovaCompte" in notice and str(legacy_data) in notice


def test_no_notice_when_adopting_a_folder_without_moving(no_folder, tmp_path):
    target = tmp_path / "Ancienne installation"
    write_file(target / "data" / "newmoney.db", b"base existante")
    response = TestClient(app).post("/security/data-dir", json={"path": str(target), "migrate_legacy": True})
    assert response.status_code == 200
    assert "notice" not in response.json()


def test_an_empty_database_file_in_the_way_of_the_move_is_409(no_folder, legacy_data, tmp_path):
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"
    write_file(target / "data" / "newmoney.db", b"")
    response = TestClient(app).post("/security/data-dir", json={"path": str(target), "migrate_legacy": True})
    assert response.status_code == 409
    assert "newmoney.db vide" in response.json()["detail"]
    assert tree_snapshot(legacy_data) == before
    assert app_settings.read_data_dir() is None


def test_surrounding_double_quotes_are_removed_from_a_pasted_path(no_folder, tmp_path):
    target = tmp_path / "Données d'été"
    response = TestClient(app).post("/security/data-dir", json={"path": f'  "{target}"  '})
    assert response.status_code == 200
    assert app_settings.read_data_dir() == target


# ---- Moving the code folder's data ----


def test_migrate_legacy_moves_every_file_with_the_same_digest(legacy_data, tmp_path):
    expected = digests(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)

    moved = data_folder.migrate_legacy(target)

    assert sorted(moved) == sorted(expected)
    assert digests(target) == expected
    assert digests(legacy_data) == {}
    for name in ("data", "backups", "imports"):
        assert not (legacy_data / name).exists()


def test_a_failed_verification_deletes_nothing_and_removes_the_copies(legacy_data, tmp_path, monkeypatch):
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    real_digest = data_folder._file_digest

    def corrupted_copy(path: Path) -> str:
        """Pretend the copy of the database (in the staging folder) differs from its original."""
        if path.name == "newmoney.db" and legacy_data not in path.parents:
            return "0" * 64
        return real_digest(path)

    monkeypatch.setattr(data_folder, "_file_digest", corrupted_copy)
    with pytest.raises(data_folder.MigrationError, match="rien n'a été supprimé"):
        data_folder.migrate_legacy(target)

    assert tree_snapshot(legacy_data) == before
    assert digests(target) == {}
    assert sorted(path.name for path in target.iterdir()) == ["backups", "data", "imports", "logs"]


def test_a_failed_copy_deletes_nothing_and_removes_the_copies(legacy_data, tmp_path, monkeypatch):
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    real_copy = shutil.copy2
    calls = []

    def copy_then_fail(source, destination):
        """Copy the first three files, then fail as a full disk would (the fourth needs a new folder)."""
        calls.append(source)
        if len(calls) == 4:
            raise OSError(28, "No space left on device")
        return real_copy(source, destination)

    monkeypatch.setattr(data_folder.shutil, "copy2", copy_then_fail)
    with pytest.raises(data_folder.MigrationError):
        data_folder.migrate_legacy(target)

    assert tree_snapshot(legacy_data) == before
    assert digests(target) == {}
    assert not (target / "imports" / "cache").exists()
    assert not (target / data_folder.STAGING_NAME).exists()


class SimulatedCrash(BaseException):
    """Stands for the process dying: not an Exception, so no cleanup code of the move runs."""


def test_a_crash_during_the_copy_never_leaves_a_database_that_would_be_adopted(no_folder, legacy_data, tmp_path, monkeypatch):
    """The copies sit in the staging folder until verified: after a crash the folder holds no database."""
    expected = digests(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    real_copy = shutil.copy2
    calls = []

    def crash_on_the_database(source, destination):
        """Copy half of the database, then die."""
        calls.append(source)
        if Path(source).name == "newmoney.db":
            Path(destination).write_bytes(Path(source).read_bytes()[:100])
            raise SimulatedCrash()
        return real_copy(source, destination)

    monkeypatch.setattr(data_folder.shutil, "copy2", crash_on_the_database)
    with pytest.raises(SimulatedCrash):
        data_folder.migrate_legacy(target)
    assert (target / data_folder.STAGING_NAME).exists()  # the leftover of the crash
    assert not data_folder.has_database(target)
    assert digests(legacy_data) == expected

    monkeypatch.setattr(data_folder.shutil, "copy2", real_copy)  # next launch, same folder proposed
    response = TestClient(app).post("/security/data-dir", json={"path": str(target), "migrate_legacy": True})
    assert response.status_code == 200
    assert digests(target) == expected
    assert digests(legacy_data) == {}
    assert not (target / data_folder.STAGING_NAME).exists()


def test_a_crash_while_renaming_into_place_puts_the_database_last(no_folder, legacy_data, tmp_path, monkeypatch):
    expected = digests(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    real_rename = Path.rename
    renamed = []

    def crash_on_the_third(self, destination):
        """Rename two files into place, then die."""
        if len(renamed) == 2:
            raise SimulatedCrash()
        renamed.append(Path(destination).name)
        return real_rename(self, destination)

    monkeypatch.setattr(Path, "rename", crash_on_the_third)
    with pytest.raises(SimulatedCrash):
        data_folder.migrate_legacy(target)
    assert "newmoney.db" not in renamed
    assert not data_folder.has_database(target)
    assert digests(legacy_data) == expected

    monkeypatch.setattr(Path, "rename", real_rename)
    moved = data_folder.migrate_legacy(target)  # the files already in place are identical: kept
    assert sorted(moved) == sorted(expected)
    assert digests(target) == expected
    assert digests(legacy_data) == {}


def test_the_setting_is_saved_before_the_originals_are_deleted(no_folder, legacy_data, tmp_path, monkeypatch):
    real_write = app_settings.write_data_dir
    seen = []

    def write_and_look(path):
        """Record whether the original database still exists when the setting is saved."""
        seen.append((legacy_data / "data" / "newmoney.db").exists())
        real_write(path)

    monkeypatch.setattr(app_settings, "write_data_dir", write_and_look)
    response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "cible"), "migrate_legacy": True})
    assert response.status_code == 200
    assert seen == [True]
    assert not (legacy_data / "data" / "newmoney.db").exists()


def test_a_failed_setting_write_deletes_nothing_and_removes_the_copies(no_folder, legacy_data, tmp_path, monkeypatch, fresh_runtime):
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"

    def refuse(path):
        """Simulate a settings file that cannot be written."""
        raise PermissionError("Accès refusé")

    monkeypatch.setattr(app_settings, "write_data_dir", refuse)
    response = TestClient(app).post("/security/data-dir", json={"path": str(target), "migrate_legacy": True})
    assert response.status_code == 500
    assert "rien n'a été supprimé" in response.json()["detail"]
    assert tree_snapshot(legacy_data) == before
    assert digests(target) == {}
    assert app_settings.read_data_dir() is None
    assert fresh_runtime.should_exit is False


def test_before_delete_failing_keeps_every_original(legacy_data, tmp_path):
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)

    def fail():
        """Simulate a failure right before the originals would be deleted."""
        raise OSError("disque plein")

    with pytest.raises(data_folder.MigrationError):
        data_folder.migrate_legacy(target, before_delete=fail)
    assert tree_snapshot(legacy_data) == before
    assert digests(target) == {}


def test_an_original_that_cannot_be_deleted_is_not_counted_and_is_reported(no_folder, legacy_data, tmp_path, monkeypatch):
    stuck = legacy_data / "backups" / "newmoney_20260101_120000.db"
    real_unlink = Path.unlink

    def refuse_one(self, *args, **kwargs):
        """The backup is held open by another program and cannot be deleted."""
        if self == stuck:
            raise PermissionError("Fichier utilisé")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse_one)
    response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "cible"), "migrate_legacy": True})
    assert response.status_code == 200
    notice = response.json()["notice"]
    assert "backups/newmoney_20260101_120000.db" in notice and str(legacy_data) in notice
    assert stuck.is_file()
    assert (tmp_path / "cible" / "backups" / stuck.name).read_bytes() == stuck.read_bytes()


def test_migrate_legacy_leaves_out_an_original_that_stayed(legacy_data, tmp_path, monkeypatch):
    stuck = legacy_data / "imports" / "cache" / "categories.json"
    real_unlink = Path.unlink

    def refuse_one(self, *args, **kwargs):
        """The cache file is held open by another program and cannot be deleted."""
        if self == stuck:
            raise PermissionError("Fichier utilisé")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse_one)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    moved = data_folder.migrate_legacy(target)
    assert "imports/cache/categories.json" not in moved and "data/newmoney.db" in moved
    assert data_folder.remaining_legacy_files() == ["imports/cache/categories.json"]


def test_the_folder_check_is_reused_for_a_short_time(monkeypatch, tmp_path):
    root = tmp_path / "Disque"
    root.mkdir()
    monkeypatch.setattr(db_module, "DATA_ROOT", root)
    now = [1000.0]
    monkeypatch.setattr(db_module.time, "monotonic", lambda: now[0])
    assert db_module.data_folder_missing(db_module.FOLDER_CHECK_SECONDS) is False
    root.rmdir()
    now[0] += 1.0
    assert db_module.data_folder_missing(db_module.FOLDER_CHECK_SECONDS) is False  # reused
    assert db_module.data_folder_missing() is True  # creation paths always look again
    now[0] += db_module.FOLDER_CHECK_SECONDS
    assert db_module.data_folder_missing(db_module.FOLDER_CHECK_SECONDS) is True


def test_migrate_legacy_refuses_a_folder_holding_a_database(legacy_data, tmp_path):
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"
    write_file(target / "data" / "newmoney.db", b"autre base")
    with pytest.raises(data_folder.MigrationError, match="contient déjà une base"):
        data_folder.migrate_legacy(target)
    assert tree_snapshot(legacy_data) == before
    assert (target / "data" / "newmoney.db").read_bytes() == b"autre base"


def test_migrate_legacy_never_overwrites_a_file(legacy_data, tmp_path):
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    write_file(target / "backups" / "newmoney_20260101_120000.db", b"une autre sauvegarde")
    with pytest.raises(data_folder.MigrationError, match="newmoney_20260101_120000.db"):
        data_folder.migrate_legacy(target)
    assert tree_snapshot(legacy_data) == before
    assert digests(target) == {"backups/newmoney_20260101_120000.db": hashlib.sha256(b"une autre sauvegarde").hexdigest()}


IN_USE_MESSAGE = "Fermez l'ancien NovaCompte avant de déplacer vos données."


@contextlib.contextmanager
def held_open_by_another_process(path: Path):
    """Keep path open in another Python process (an older NovaCompte still running) until the block ends."""
    holder = subprocess.Popen(
        [sys.executable, "-c", "import sys; handle = open(sys.argv[1], 'rb'); print('open', flush=True); sys.stdin.read()",
         str(path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "open"
        yield
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)


def test_migrate_legacy_refuses_a_database_another_program_holds_open(legacy_data, tmp_path):
    """An older NovaCompte (no mutex, its own port) may still run on the code folder's base: nothing is copied."""
    before = tree_snapshot(legacy_data)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    with held_open_by_another_process(legacy_data / "data" / "newmoney.db"):
        with pytest.raises(data_folder.MigrationError) as refused:
            data_folder.migrate_legacy(target)
    assert IN_USE_MESSAGE in str(refused.value)
    assert tree_snapshot(legacy_data) == before
    assert digests(target) == {}
    assert sorted(path.name for path in (legacy_data / "data").iterdir()) == ["newmoney.db", "newmoney.keys.json"]


def test_the_in_use_check_never_renames_the_database(legacy_data, monkeypatch):
    """The check only tries an exclusive open: a crash during it can never leave the base under another name."""
    renamed: list[tuple[str, str]] = []
    real_rename = os.rename
    monkeypatch.setattr(data_folder.os, "rename", lambda a, b: (renamed.append((str(a), str(b))), real_rename(a, b)))
    database = legacy_data / "data" / "newmoney.db"
    data_folder._check_not_in_use(database)
    with held_open_by_another_process(database):
        with pytest.raises(data_folder.MigrationError):
            data_folder._check_not_in_use(database)
    assert renamed == []
    assert sorted(path.name for path in database.parent.iterdir()) == ["newmoney.db", "newmoney.keys.json"]


def test_the_first_launch_move_is_refused_while_an_older_new_money_holds_the_base(no_folder, legacy_data, tmp_path, fresh_runtime):
    before = tree_snapshot(legacy_data)
    with held_open_by_another_process(legacy_data / "data" / "newmoney.db"):
        response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "cible"), "migrate_legacy": True})
    assert response.status_code == 500
    assert IN_USE_MESSAGE in response.json()["detail"]
    assert tree_snapshot(legacy_data) == before
    assert app_settings.read_data_dir() is None
    assert not runtime.stop_requested()


def test_migrate_legacy_moves_a_database_nothing_holds_open_and_leaves_no_probe_name(legacy_data, tmp_path):
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    data_folder.migrate_legacy(target)
    assert sorted(path.name for path in (target / "data").iterdir()) == ["newmoney.db", "newmoney.keys.json"]


def plaintext_notice_for(root: Path, details: str) -> str:
    """The notice of a move that carried files in clear into root; details lists them by kind."""
    return (
        f"Ces fichiers de {root} ne sont pas chiffrés : {details}. "
        "Ils contiennent vos données en clair : vous pouvez les supprimer une fois votre base vérifiée."
    )


def add_plaintext_files(root: Path) -> None:
    """Add what a data folder may hold in clear: a Money extraction, bank statements, Money import leftovers, a plain backup."""
    import sqlite3

    write_file(root / "data" / "mny_extract" / "ACCT.jsonl", b'{"hacct": 1}')
    write_file(root / "data" / "mny_extract" / "TRN.jsonl", b'{"htrn": 1}')
    write_file(root / "data" / "import_cache" / "0123456789abcdef0123456789abcdef.ofx", b"OFXHEADER:100")
    write_file(root / "data" / "import_cache" / "0123456789abcdef0123456789abcdef.json", b'{"kind": "bank"}')
    write_file(root / "imports" / "money-20260101-120000-000000" / "extract" / "TRN.jsonl", b'{"htrn": 2}')
    plain = root / "backups" / "newmoney_20250101_000000.db"
    plain.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(plain)) as connection:
        connection.execute("CREATE TABLE t (x)")
        connection.commit()


def test_the_first_launch_move_lists_the_files_in_clear_it_carried_and_deletes_none(no_folder, legacy_data, tmp_path):
    add_plaintext_files(legacy_data)
    target = tmp_path / "cible"

    response = TestClient(app).post("/security/data-dir", json={"path": str(target), "migrate_legacy": True})

    assert response.status_code == 200
    assert response.json()["notice"] == plaintext_notice_for(
        target,
        "3 fichier(s) d'extraction Money (data\\mny_extract et imports\\money-*), "
        "3 relevé(s) bancaire(s) importé(s) (data\\import_cache et imports), "
        "1 sauvegarde(s) en clair (backups)",
    )
    assert (target / "data" / "mny_extract" / "ACCT.jsonl").is_file()
    assert (target / "backups" / "newmoney_20250101_000000.db").is_file()


def test_the_first_launch_move_carrying_nothing_in_clear_has_no_notice(no_folder, legacy, tmp_path):
    write_file(legacy / "data" / "newmoney.db", b"SQLite base de 10 ans" * 500)
    write_file(legacy / "data" / "newmoney.keys.json", b'{"version": 1}')
    write_file(legacy / "backups" / "newmoney_20260101_120000.db", b"sauvegarde chiffree" * 300)
    response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "cible"), "migrate_legacy": True})
    assert response.status_code == 200
    assert "notice" not in response.json()


def test_plaintext_notice_counts_only_what_is_in_clear(tmp_path):
    root = tmp_path / "dossier"
    data_folder.prepare_folder(root)
    write_file(root / "data" / "newmoney.db", b"chiffree")
    write_file(root / "data" / "import_cache" / "0123456789abcdef0123456789abcdef.json", b"{}")
    write_file(root / "backups" / "newmoney_20260101_120000.db", b"chiffree")
    write_file(root / "logs" / "newmoney.log", b"journal")
    assert data_folder.plaintext_notice(root) is None
    write_file(root / "imports" / "20260101_120000_releve.qif", b"!Type:Bank")
    assert data_folder.plaintext_notice(root) == plaintext_notice_for(
        root, "1 relevé(s) bancaire(s) importé(s) (data\\import_cache et imports)"
    )


def test_the_route_reports_a_failed_move_and_saves_nothing(no_folder, legacy_data, tmp_path, monkeypatch, fresh_runtime):
    before = tree_snapshot(legacy_data)
    monkeypatch.setattr(data_folder, "_file_digest", lambda path: str(path))  # every copy looks different
    response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "cible"), "migrate_legacy": True})
    assert response.status_code == 500
    assert "rien n'a été supprimé" in response.json()["detail"]
    assert str(legacy_data) in response.json()["detail"]
    assert tree_snapshot(legacy_data) == before
    assert app_settings.read_data_dir() is None
    assert fresh_runtime.should_exit is False and not runtime.stop_requested()


def test_the_code_folder_data_stays_when_not_asked_to_move(no_folder, legacy_data, tmp_path):
    before = tree_snapshot(legacy_data)
    response = TestClient(app).post("/security/data-dir", json={"path": str(tmp_path / "cible"), "migrate_legacy": False})
    assert response.status_code == 200
    assert tree_snapshot(legacy_data) == before
    assert digests(tmp_path / "cible") == {}


# ---- Forgetting a missing folder ----


def test_reset_forgets_the_missing_folder_and_stops(missing_folder, fresh_runtime):
    response = TestClient(app).post("/security/data-dir/reset")
    assert response.status_code == 200
    assert response.json()["restart"] is True
    assert app_settings.read_data_dir() is None
    assert fresh_runtime.should_exit is True
    assert not missing_folder.parent.exists()


def test_reset_is_refused_outside_data_dir_missing(tmp_path):
    app_settings.write_data_dir(tmp_path / "isolated")
    response = TestClient(app).post("/security/data-dir/reset")
    assert response.status_code == 409
    assert app_settings.read_data_dir() == tmp_path / "isolated"


def test_reset_from_another_device_is_refused(missing_folder):
    response = TestClient(from_address(app, "192.168.1.20")).post("/security/data-dir/reset")
    assert response.status_code == 403
    assert app_settings.read_data_dir() == missing_folder


# ---- End to end ----


def _plain_legacy_database(legacy: Path) -> None:
    """Put a plaintext database holding a setting row in the fake code folder, with a backup and an import."""
    db_path = legacy / "data" / "newmoney.db"
    db_path.parent.mkdir(parents=True)
    plain_engine = create_engine(f"sqlite:///{db_path}")
    SQLModel.metadata.create_all(plain_engine)
    with Session(plain_engine) as session:
        session.add(Setting(key="demo", value="dix ans de données"))
        session.commit()
    plain_engine.dispose()
    write_file(legacy / "backups" / "newmoney_20260101_120000.db", db_path.read_bytes())
    write_file(legacy / "imports" / "relevé d'août.qif", b"!Type:Bank\n")


def test_a_folder_with_spaces_accents_and_apostrophe_works_end_to_end(no_folder, legacy, tmp_path, monkeypatch):
    """Review Focus 5: choose "Données d'été", move the data, encrypt it, lock, unlock and back up."""
    _plain_legacy_database(legacy)
    expected = digests(legacy)
    target = tmp_path / "Données d'été"
    client = TestClient(app)

    status = client.get("/security/status").json()
    assert status["legacy_data"] is True and status["legacy_path"] == str(legacy)
    chosen = client.post("/security/data-dir", json={"path": str(target), "migrate_legacy": True})
    assert chosen.status_code == 200
    assert app_settings.read_data_dir() == target
    assert digests(target) == expected
    assert digests(legacy) == {}

    use_root(monkeypatch, app_settings.read_data_dir())  # what the restarted process computes at load
    assert client.get("/security/status").json()["status"] == "convert"
    setup = client.post("/security/setup", json={"password": PASSWORD})
    assert setup.status_code == 200
    with Session(db_module.engine) as session:
        assert session.get(Setting, "demo").value == "dix ans de données"
    assert client.post("/security/lock").status_code == 204
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    backup = client.post("/backup")
    assert backup.status_code == 200
    assert (target / "backups" / backup.json()["filename"]).is_file()
    assert keys.keyfile_path(target / "data").is_file()
    assert not is_plaintext_sqlite(target / "data" / "newmoney.db")


# ---- Restart ----


def test_request_stop_without_a_server_only_logs(monkeypatch, caplog):
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    runtime.request_stop()
    assert runtime.stop_requested()
    assert "stopped by hand" in caplog.text


def test_request_stop_under_the_launcher_leaves_the_server_to_it(monkeypatch, fresh_runtime):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    runtime.request_stop()
    assert runtime.stop_requested() and fresh_runtime.should_exit is False


def _unique_mutex_name() -> str:
    """A single-instance mutex name no real NovaCompte (nor another test) uses."""
    import uuid

    return "Local\\NewMoneyTest" + uuid.uuid4().hex


def test_serve_registers_its_uvicorn_server(monkeypatch):
    import uvicorn

    from backend import serve
    from launcher import instance

    monkeypatch.setattr(instance, "MUTEX_NAME", _unique_mutex_name())
    started = []

    def fake_run(self, sockets=None):
        """Record the server instead of listening."""
        started.append(self)
        self.started = True

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    assert serve.main(["--host", "127.0.0.1", "--port", "8123"]) == 0
    server = started[0]
    assert (server.config.host, server.config.port) == ("127.0.0.1", 8123)
    runtime.request_stop()
    assert server.should_exit is True


def test_serve_refuses_to_start_while_another_new_money_holds_the_mutex(monkeypatch, capsys):
    """start.bat never runs a second server on the same database (the launcher holds the mutex)."""
    import subprocess
    import sys

    import uvicorn

    from backend import serve
    from launcher import instance

    name = _unique_mutex_name()
    monkeypatch.setattr(instance, "MUTEX_NAME", name)
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: pytest.fail("no server may start"))
    root = Path(__file__).resolve().parent.parent
    holder = subprocess.Popen(
        [sys.executable, "-c", "import sys; from launcher import instance; "
         "print(instance.acquire(sys.argv[1]), flush=True); sys.stdin.read()", name],
        cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "True"
        assert serve.main(["--port", "8123"]) == serve.ALREADY_RUNNING
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)
    assert "NovaCompte tourne déjà" in capsys.readouterr().err


def test_serve_refuses_a_port_an_older_new_money_listens_on_for_every_address(monkeypatch, capsys):
    """A 1.x/2.0 server takes no mutex and listens on 0.0.0.0: Windows would still let 127.0.0.1 be bound."""
    import socket
    from contextlib import closing

    import uvicorn

    from backend import serve
    from launcher import instance

    name = _unique_mutex_name()
    monkeypatch.setattr(instance, "MUTEX_NAME", name)
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: pytest.fail("no server may start"))
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as old_server:
        old_server.bind(("0.0.0.0", 0))
        old_server.listen()
        port = old_server.getsockname()[1]
        assert serve.main(["--port", str(port)]) == serve.PORT_IN_USE
    assert capsys.readouterr().err.strip() == (
        f"Le port {port} est déjà utilisé, probablement par un ancien NovaCompte : "
        "arrêtez-le (stop.bat) puis relancez."
    )
    assert name not in instance._held_handles  # the mutex is freed with the refusal


def test_start_scripts_run_the_server_through_backend_serve():
    root = Path(__file__).resolve().parent.parent
    for name in ("start.bat", "start.ps1"):
        text = (root / name).read_text(encoding="utf-8")
        assert "-m backend.serve" in text, name
        assert "uvicorn backend.main:app" not in text, name


def test_start_bat_pauses_when_the_server_refuses_to_start():
    """Double-clicked, start.bat closes its window at the end: a refusal of backend.serve must stay readable."""
    text = (Path(__file__).resolve().parent.parent / "start.bat").read_text(encoding="utf-8")
    serve_line = text.index("-m backend.serve")
    assert "if errorlevel 3 pause" in text[serve_line:]


# --- permanent deletion of a listed account folder (I-243) ---


def make_folder(tmp_path: Path, name: str) -> Path:
    """Create a trial account folder: database, key file, two backups, one import in a sub-folder, one log."""
    folder = tmp_path / name
    data_folder.prepare_folder(folder)
    (folder / "data" / "newmoney.db").write_bytes(b"database " + name.encode())
    (folder / data_folder.KEYFILE_RELATIVE).write_text("{}")
    (folder / "backups" / "one.db").write_bytes(b"1")
    (folder / "backups" / "two.db").write_bytes(b"2")
    (folder / "imports" / "bank").mkdir()
    (folder / "imports" / "bank" / "statement.csv").write_text("a;b")
    (folder / "logs" / "app.log").write_text("log")
    return folder


def snapshot(folder: Path) -> list[str]:
    """Return every path under folder, relative and POSIX, sorted."""
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def test_folder_contents_counts_what_will_be_deleted(tmp_path):
    assert data_folder.folder_contents(make_folder(tmp_path, "A")) == {
        "database": True, "keyfile": True, "backups": 2, "imports": 1, "logs": 1}


def test_folder_contents_of_an_empty_folder(tmp_path):
    folder = tmp_path / "Vide"
    data_folder.prepare_folder(folder)
    assert data_folder.folder_contents(folder) == {
        "database": False, "keyfile": False, "backups": 0, "imports": 0, "logs": 0}


def test_delete_folder_forever_removes_the_whole_folder_and_nothing_else(tmp_path):
    target, other = make_folder(tmp_path, "A"), make_folder(tmp_path, "B")
    before = snapshot(other)
    data_folder.delete_folder_forever(target, [other])
    assert not target.exists()
    assert snapshot(other) == before
    assert (tmp_path / "B" / "data" / "newmoney.db").read_bytes() == b"database B"


def test_the_staging_folder_of_a_move_goes_too(tmp_path):
    target = make_folder(tmp_path, "A")
    (target / data_folder.STAGING_NAME / "data").mkdir(parents=True)
    (target / data_folder.STAGING_NAME / "data" / "newmoney.db").write_bytes(b"half copied")
    assert data_folder.foreign_entries(target) == []
    data_folder.delete_folder_forever(target, [])
    assert not target.exists()


def test_a_foreign_file_at_the_root_refuses_everything(tmp_path):
    target = make_folder(tmp_path, "A")
    (target / "notes.txt").write_text("à moi")
    (target / "Photos").mkdir()
    before = snapshot(target)
    assert data_folder.foreign_entries(target) == ["Photos", "notes.txt"]
    with pytest.raises(data_folder.FolderNotDeletable, match="notes.txt"):
        data_folder.delete_folder_forever(target, [])
    assert data_folder.has_database(target)
    assert snapshot(target) == before


def test_a_file_named_like_a_layout_folder_is_foreign(tmp_path):
    target = tmp_path / "A"
    target.mkdir()
    (target / "data").write_text("not a folder")
    assert data_folder.foreign_entries(target) == ["data"]
    with pytest.raises(data_folder.FolderNotDeletable):
        data_folder.delete_folder_forever(target, [])
    assert (target / "data").is_file()


def test_more_than_ten_foreign_entries_are_summed_up(tmp_path):
    target = make_folder(tmp_path, "A")
    for number in range(12):
        (target / f"autre-{number:02d}.txt").write_text("x")
    with pytest.raises(data_folder.FolderNotDeletable, match=r"et 2 autre\(s\)"):
        data_folder.delete_folder_forever(target, [])
    assert data_folder.has_database(target)


def test_a_link_anywhere_refuses_everything(tmp_path, monkeypatch):
    target = make_folder(tmp_path, "A")
    (target / "backups" / "vers-ailleurs").mkdir()
    link = (target / "backups" / "vers-ailleurs")
    real = data_folder._is_link
    monkeypatch.setattr(data_folder, "_is_link", lambda path: Path(path) == link or real(path))
    before = snapshot(target)
    assert data_folder.foreign_entries(target) == ["backups/vers-ailleurs (lien ou jonction)"]
    with pytest.raises(data_folder.FolderNotDeletable, match="vers-ailleurs"):
        data_folder.delete_folder_forever(target, [])
    assert snapshot(target) == before


def test_a_link_as_the_root_refuses_everything(tmp_path, monkeypatch):
    target = make_folder(tmp_path, "A")
    real = data_folder._is_link
    monkeypatch.setattr(data_folder, "_is_link", lambda path: Path(path) == target or real(path))
    assert data_folder.foreign_entries(target) == [f"{target} (lien ou jonction)"]
    with pytest.raises(data_folder.FolderNotDeletable):
        data_folder.delete_folder_forever(target, [])
    assert data_folder.has_database(target)


def test_a_folder_nested_with_another_listed_folder_is_refused(tmp_path):
    target = make_folder(tmp_path, "A")
    for other in (target / "imports", tmp_path):
        with pytest.raises(data_folder.FolderNotDeletable):
            data_folder.delete_folder_forever(target, [other])
        assert data_folder.has_database(target)


def test_the_same_folder_under_another_spelling_is_refused(tmp_path):
    target = make_folder(tmp_path, "A")
    with pytest.raises(data_folder.FolderNotDeletable):
        data_folder.delete_folder_forever(target, [Path(str(target).upper())])
    assert data_folder.has_database(target)


def hold_open(monkeypatch, held: Path) -> None:
    """Make Path.unlink fail on held only, as Windows does for a file another program keeps open."""
    real_unlink = Path.unlink

    def unlink(self, *args, **kwargs):
        if self == held:
            raise PermissionError("held open")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)


def test_a_file_held_open_is_named_and_the_rest_is_deleted(tmp_path, monkeypatch):
    target = make_folder(tmp_path, "A")
    held = target / "logs" / "app.log"
    hold_open(monkeypatch, held)
    with pytest.raises(data_folder.FolderDeleteError, match="logs/app.log") as raised:
        data_folder.delete_folder_forever(target, [])
    assert "reste dans la liste" in str(raised.value) and "réessayez" not in str(raised.value)
    assert target.exists() and held.exists()
    assert not (target / "data" / "newmoney.db").exists()
    assert not (target / "backups" / "one.db").exists()
    assert not (target / "imports" / "bank").exists()


def test_a_database_held_open_stops_the_deletion_before_anything_is_removed(tmp_path, monkeypatch):
    """The base goes first: held by a request, it refuses everything, so the key file and the backups remain."""
    target = make_folder(tmp_path, "A")
    before = snapshot(target)
    hold_open(monkeypatch, target / "data" / "newmoney.db")
    with pytest.raises(data_folder.FolderNotDeletable, match="rien n'a été supprimé"):
        data_folder.delete_folder_forever(target, [])
    assert snapshot(target) == before
    assert (target / data_folder.KEYFILE_RELATIVE).is_file() and (target / "backups" / "one.db").is_file()


def test_a_missing_folder_is_a_no_op(tmp_path):
    before = snapshot(tmp_path)
    data_folder.delete_folder_forever(tmp_path / "Absent", [tmp_path])
    assert snapshot(tmp_path) == before


def test_release_log_files_closes_only_the_handlers_of_that_folder(tmp_path):
    import logging
    from logging.handlers import RotatingFileHandler

    target = make_folder(tmp_path, "A")
    elsewhere = tmp_path / "elsewhere.log"
    inside = RotatingFileHandler(target / "logs" / "held.log")
    outside = RotatingFileHandler(elsewhere)
    root = logging.getLogger()
    root.addHandler(inside)
    root.addHandler(outside)
    try:
        data_folder.release_log_files(target)
        assert inside not in root.handlers
        assert outside in root.handlers
        (target / "logs" / "held.log").unlink()
    finally:
        root.removeHandler(inside)
        root.removeHandler(outside)
        inside.close()
        outside.close()


def test_a_regular_file_as_the_target_is_refused(tmp_path):
    target = tmp_path / "fichier"
    target.write_text("pas un dossier")
    with pytest.raises(data_folder.FolderNotDeletable, match="pas un dossier"):
        data_folder.delete_folder_forever(target, [])
    assert target.read_text() == "pas un dossier"


def test_a_root_that_cannot_be_listed_is_refused_and_nothing_is_deleted(tmp_path, monkeypatch):
    target = make_folder(tmp_path, "A")
    before = snapshot(target)
    real_scandir = os.scandir

    def scandir(path="."):
        if Path(path) == target:
            raise PermissionError(13, "Accès refusé", str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(data_folder.FolderNotDeletable, match="rien n'a été supprimé"):
        data_folder.delete_folder_forever(target, [])
    monkeypatch.undo()
    assert snapshot(target) == before


def test_success_is_never_claimed_while_the_folder_remains(tmp_path, monkeypatch):
    target = make_folder(tmp_path, "A")
    real_rmdir = Path.rmdir
    monkeypatch.setattr(Path, "rmdir", lambda self: None if self == target else real_rmdir(self))
    with pytest.raises(data_folder.FolderDeleteError):
        data_folder.delete_folder_forever(target, [])
    assert target.exists()


def test_the_deletion_walk_refuses_a_link_on_its_own(tmp_path, monkeypatch):
    target = make_folder(tmp_path, "A")
    link = target / "backups" / "vers-ailleurs"
    link.mkdir()
    real = data_folder._is_link
    monkeypatch.setattr(data_folder, "foreign_entries", lambda folder: [])
    monkeypatch.setattr(data_folder, "_is_link", lambda path: Path(path) == link or real(path))
    before = snapshot(target)
    with pytest.raises(data_folder.FolderNotDeletable, match="lien ou une jonction"):
        data_folder.delete_folder_forever(target, [])
    assert snapshot(target) == before


def test_an_entry_that_appears_at_the_root_after_the_check_is_not_deleted(tmp_path, monkeypatch):
    target = make_folder(tmp_path, "A")

    def late_listing(folder):
        (folder / "arrive-tard.txt").write_text("à moi")
        return []

    monkeypatch.setattr(data_folder, "foreign_entries", late_listing)
    with pytest.raises(data_folder.FolderNotDeletable, match="changé"):
        data_folder.delete_folder_forever(target, [])
    assert (target / "arrive-tard.txt").exists() and data_folder.has_database(target)
