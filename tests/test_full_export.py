"""Tests for the full export (one zip with everything), its restore, and opening another data folder."""

import io
import json
import os
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import backend.database as db_module
from backend import app_settings, runtime
from backend.main import app
from backend.models import Setting
from backend.security import keys
from backend.security.state import security_state
from backend.services import full_export
from tests.security_helpers import TEST_KEY

PASSWORD = "mot de passe export"
OTHER_PASSWORD = "un autre mot de passe"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}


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


def set_marker(value: str) -> None:
    """Store a "marker" setting in the open base, to tell versions of the data apart."""
    with Session(db_module.engine) as session:
        existing = session.get(Setting, "marker")
        if existing:
            existing.value = value
        else:
            session.add(Setting(key="marker", value=value))
        session.commit()


def read_marker() -> str | None:
    """Return the "marker" setting of the open base, None when absent."""
    with Session(db_module.engine) as session:
        row = session.exec(select(Setting).where(Setting.key == "marker")).first()
        return row.value if row else None


def make_imports(count: int) -> list[str]:
    """Create count import files with increasing modification times; return their names, newest first."""
    db_module.IMPORTS_DIR.mkdir(parents=True, exist_ok=True)
    names = []
    for index in range(count):
        path = db_module.IMPORTS_DIR / f"releve_{index}.ofx"
        path.write_text(f"releve {index}", encoding="utf-8")
        os.utime(path, (1_700_000_000 + index * 100, 1_700_000_000 + index * 100))
        names.append(path.name)
    return list(reversed(names))


def download_export(client: TestClient, imports: int = 0) -> bytes:
    """Download a full export and return its bytes."""
    response = client.get(f"/export/full?imports={imports}")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "NovaCompte-export-" in response.headers["content-disposition"]
    return response.content


def test_export_holds_manifest_database_keyfile_and_the_newest_imports(client):
    newest = make_imports(3)
    assert client.get("/export/imports").json() == {"count": 3}
    content = download_export(client, imports=2)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
    assert names == {"manifest.json", "data/newmoney.db", "data/newmoney.keys.json", *(f"imports/{n}" for n in newest[:2])}
    assert manifest["format"] == "newmoney-export" and manifest["version"] == 1
    assert manifest["imports"] == newest[:2]
    assert not list(db_module.BACKUPS_DIR.glob("_export_tmp_*")), "the temporary zip is removed once sent"
    assert not list(db_module.BACKUPS_DIR.glob("newmoney_*__export complet.db")), "the database copy is removed too"


def test_export_without_imports_keeps_none(client):
    make_imports(2)
    with zipfile.ZipFile(io.BytesIO(download_export(client, imports=0))) as archive:
        assert not [name for name in archive.namelist() if name.startswith("imports/")]


def test_restore_in_options_brings_back_the_exported_data_and_its_password(client):
    set_marker("au moment de l'export")
    content = download_export(client)
    set_marker("apres l'export")
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, OTHER_PASSWORD, kdf_params=FAST_KDF)

    response = client.post(
        "/export/restore", files={"file": ("export.zip", content)}, data={"password": PASSWORD}
    )

    assert response.status_code == 200, response.text
    assert response.json()["restart"] is True
    assert security_state.status() == "locked"
    assert keys.read_db_key(keys.keyfile_path(db_module.DATA_DIR), PASSWORD) == TEST_KEY
    assert list(db_module.BACKUPS_DIR.glob("newmoney_*__avant restauration export.db"))
    assert list(db_module.BACKUPS_DIR.glob("newmoney.keys_*.json")), "the replaced key file is kept"
    security_state.unlock_with_key(TEST_KEY)
    assert read_marker() == "au moment de l'export"


def test_restore_with_a_wrong_password_changes_nothing(client):
    set_marker("avant")
    content = download_export(client)
    set_marker("actuel")
    response = client.post(
        "/export/restore", files={"file": ("export.zip", content)}, data={"password": "pas le bon mot de passe"}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == full_export.WRONG_PASSWORD_MESSAGE
    assert security_state.status() == "unlocked"
    assert read_marker() == "actuel"


def test_restore_refuses_a_file_that_is_not_an_export(client):
    response = client.post(
        "/export/restore", files={"file": ("photo.zip", b"pas un zip")}, data={"password": PASSWORD}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == full_export.INVALID_ARCHIVE_MESSAGE
    assert not [p for p in db_module.BACKUPS_DIR.glob("_restore_*")], "the work folder is removed"


def test_restore_keeps_import_files_already_present_and_adds_the_others(client):
    make_imports(2)
    content = download_export(client, imports=2)
    (db_module.IMPORTS_DIR / "releve_0.ofx").write_text("version locale", encoding="utf-8")
    (db_module.IMPORTS_DIR / "releve_1.ofx").unlink()
    assert client.post("/export/restore", files={"file": ("e.zip", content)}, data={"password": PASSWORD}).status_code == 200
    assert (db_module.IMPORTS_DIR / "releve_0.ofx").read_text(encoding="utf-8") == "version locale"
    assert (db_module.IMPORTS_DIR / "releve_1.ofx").read_text(encoding="utf-8") == "releve 1"


def test_first_launch_restore_installs_the_export_and_unlocks(client):
    make_imports(1)
    set_marker("exporte")
    content = download_export(client, imports=1)
    security_state.lock()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink()
    for path in db_module.IMPORTS_DIR.iterdir():
        path.unlink()
    assert security_state.status() == "setup"

    response = client.post(
        "/security/restore-export", files={"file": ("e.zip", content)}, data={"password": PASSWORD}
    )

    assert response.status_code == 200, response.text
    assert security_state.status() == "unlocked"
    assert read_marker() == "exporte"
    assert (db_module.IMPORTS_DIR / "releve_0.ofx").is_file()


def test_first_launch_restore_with_a_wrong_password_leaves_the_folder_empty(client):
    content = download_export(client)
    security_state.lock()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink()
    response = client.post("/security/restore-export", files={"file": ("e.zip", content)}, data={"password": "faux mot de passe"})
    assert response.status_code == 400
    assert security_state.status() == "setup"
    assert not [p for p in db_module.DATA_ROOT.glob("_restore_*")]


def test_first_launch_restore_is_refused_once_a_base_exists(client):
    content = download_export(client)
    response = client.post("/security/restore-export", files={"file": ("e.zip", content)}, data={"password": PASSWORD})
    assert response.status_code == 409


def write_zip(path: Path, members: dict[str, bytes]) -> Path:
    """Write a zip holding members (name -> content) and return its path."""
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def valid_manifest(version: int = 1) -> bytes:
    """Return a minimal manifest of the given format version."""
    return json.dumps({"format": "newmoney-export", "version": version, "imports": []}).encode()


@pytest.mark.parametrize("bad_name", ["../evil.txt", "/abs.txt", "imports/../../evil.txt", "C:/evil.txt"])
def test_read_manifest_refuses_member_names_that_leave_the_folder(tmp_path, bad_name):
    archive = write_zip(
        tmp_path / "e.zip",
        {"manifest.json": valid_manifest(), "data/newmoney.db": b"x", "data/newmoney.keys.json": b"{}", bad_name: b"x"},
    )
    with pytest.raises(full_export.ArchiveError):
        full_export.read_manifest(archive)


def test_read_manifest_asks_for_an_update_for_a_newer_format(tmp_path):
    archive = write_zip(
        tmp_path / "e.zip",
        {"manifest.json": valid_manifest(99), "data/newmoney.db": b"x", "data/newmoney.keys.json": b"{}"},
    )
    with pytest.raises(full_export.ArchiveError, match="plus récente"):
        full_export.read_manifest(archive)


def test_read_manifest_needs_the_database_and_the_key_file(tmp_path):
    archive = write_zip(tmp_path / "e.zip", {"manifest.json": valid_manifest(), "data/newmoney.db": b"x"})
    with pytest.raises(full_export.ArchiveError):
        full_export.read_manifest(archive)


def test_options_page_offers_the_full_export_and_its_restore():
    body = TestClient(app).get("/").text
    for element_id in ("full-export-card", "full-export-imports", "full-export-button",
                       "full-export-restore-file", "full-export-restore-password", "full-export-restore-button"):
        assert f'id="{element_id}"' in body, element_id


def test_first_launch_screen_offers_to_restore_a_full_export():
    lock_js = (Path(__file__).resolve().parent.parent / "frontend" / "js" / "lock.js").read_text(encoding="utf-8")
    assert "Restaurer un export complet" in lock_js and "/security/restore-export" in lock_js
