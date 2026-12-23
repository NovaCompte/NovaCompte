import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from backend.security.sqlcipher import connect
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY
from backend import runtime


@pytest.fixture(autouse=True)
def fresh_runtime(monkeypatch):
    """Each test starts with no restart nor stop requested, and outside launcher mode."""
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    import backend.database as db_module
    import backend.main as main_module

    test_db_path = tmp_path / "data" / "newmoney.db"
    test_backups_dir = tmp_path / "backups"
    monkeypatch.setattr(db_module, "DB_PATH", test_db_path)
    monkeypatch.setattr(db_module, "DATA_DIR", test_db_path.parent)
    monkeypatch.setattr(db_module, "BACKUPS_DIR", test_backups_dir)
    monkeypatch.setattr(db_module, "IMPORTS_DIR", tmp_path / "imports")
    security_state.lock()
    security_state.unlock_with_key(TEST_KEY)

    with TestClient(main_module.app) as test_client:
        yield test_client


def test_create_backup_endpoint_creates_timestamped_file(client: TestClient):
    response = client.post("/backup")
    assert response.status_code == 200
    body = response.json()
    assert body["filename"].startswith("newmoney_")
    assert body["filename"].endswith(".db")


def test_list_backups_returns_newest_first(client: TestClient):
    first = client.post("/backup").json()
    second = client.post("/backup").json()

    response = client.get("/backups")
    assert response.status_code == 200
    filenames = [b["filename"] for b in response.json()]
    assert filenames[0] == second["filename"]
    assert first["filename"] in filenames
    assert "size_bytes" in response.json()[0]


def test_restore_from_existing_backup_creates_safety_backup_and_overwrites_db(client: TestClient):
    import backend.database as db_module

    backup = client.post("/backup").json()

    conn = connect(db_module.DB_PATH, TEST_KEY)
    conn.execute("INSERT INTO persons (name, sort_order) VALUES ('Marker', 0)")
    conn.commit()
    conn.close()

    response = client.post(f"/backups/{backup['filename']}/restore")
    assert response.status_code == 200
    body = response.json()
    assert body["restored_from"] == backup["filename"]
    assert body["restart_required"] is True
    # Outside the launcher (start.bat) the server stops once the answer is sent and says to relaunch it.
    assert body["restart"] is True
    assert "relancez" in body["message"]
    assert runtime.stop_requested() and not runtime.restart_requested()

    conn = connect(db_module.DB_PATH, TEST_KEY)
    rows = conn.execute("SELECT name FROM persons").fetchall()
    conn.close()
    assert rows == []


def test_restore_backup_with_other_key_is_refused(client: TestClient):
    import backend.database as db_module
    from sqlmodel import SQLModel

    db_module.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    foreign_engine = db_module.create_db_engine(db_module.BACKUPS_DIR / "newmoney_foreign.db", bytes(32))
    SQLModel.metadata.create_all(foreign_engine)
    foreign_engine.dispose()

    response = client.post("/backups/newmoney_foreign.db/restore")
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "sauvegarde chiffrée avec une autre clé : utilisez la clé de secours de cette base"
    )


def test_restore_unknown_backup_returns_404(client: TestClient):
    response = client.post("/backups/does-not-exist.db/restore")
    assert response.status_code == 404


def test_restore_rejects_filename_with_dotdot(client: TestClient):
    response = client.post("/backups/..secret.db/restore")
    assert response.status_code == 400


def test_restore_upload_rejects_invalid_file(client: TestClient):
    response = client.post(
        "/backups/restore-upload", files={"file": ("bad.db", b"not a sqlite file", "application/octet-stream")}
    )
    assert response.status_code == 422


def test_restore_upload_rejects_path_traversal_filename(client: TestClient):
    import backend.database as db_module

    response = client.post(
        "/backups/restore-upload",
        files={"file": ("../../evil.db", b"harmless", "application/octet-stream")},
    )
    assert response.status_code == 400
    assert list(db_module.BACKUPS_DIR.glob("_upload_tmp_*")) == []
    assert list(db_module.BACKUPS_DIR.glob("*evil*")) == []


def test_restore_upload_accepts_valid_backup_file(client: TestClient, tmp_path: Path):
    import backend.database as db_module

    valid_backup = tmp_path / "external.db"
    shutil.copy2(db_module.DB_PATH, valid_backup)

    response = client.post(
        "/backups/restore-upload",
        files={"file": ("external.db", valid_backup.read_bytes(), "application/octet-stream")},
    )
    assert response.status_code == 200
    assert response.json()["restored_from"] == "external.db"


def test_download_backup_returns_the_file(client: TestClient):
    import backend.database as db_module

    created = client.post("/backup").json()
    response = client.get(f"/backups/{created['filename']}/download")
    assert response.status_code == 200
    assert created["filename"] in response.headers["content-disposition"]
    assert "attachment" in response.headers["content-disposition"]
    assert response.content == (db_module.BACKUPS_DIR / created["filename"]).read_bytes()
    assert not response.content.startswith(b"SQLite format 3")


def test_download_backup_refuses_anything_but_a_listed_backup(client: TestClient):
    import backend.database as db_module

    assert client.get("/backups/newmoney_missing.db/download").status_code == 404
    assert client.get("/backups/..%5Cdata%5Cnewmoney.db/download").status_code == 400
    assert client.get("/backups/notes.txt/download").status_code == 400
    # A file that sits in the folder but is not a backup stays out of reach.
    db_module.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    (db_module.BACKUPS_DIR / "secret.db").write_bytes(b"x")
    assert client.get("/backups/secret.db/download").status_code == 400


def test_backup_location_gives_absolute_paths(client: TestClient):
    import backend.database as db_module

    body = client.get("/backup/location").json()
    assert Path(body["database_path"]) == db_module.DB_PATH.resolve()
    assert Path(body["backups_dir"]) == db_module.BACKUPS_DIR.resolve()
    assert Path(body["database_path"]).is_absolute()


def test_backup_location_gives_the_data_folder_and_the_key_file(client: TestClient):
    """The data folder and the key file come from the server's configuration, never from a fixed name."""
    import backend.database as db_module
    from backend.security import keys

    body = client.get("/backup/location").json()
    assert Path(body["data_dir"]) == db_module.DATA_DIR.resolve()
    assert Path(body["keyfile_path"]) == keys.keyfile_path(db_module.DATA_DIR).resolve()
    assert Path(body["keyfile_path"]).parent == Path(body["data_dir"])
    assert Path(body["keyfile_path"]).is_absolute()


def test_restore_under_the_launcher_restarts_new_money_by_itself(client: TestClient, monkeypatch):
    backup = client.post("/backup").json()
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")

    response = client.post(f"/backups/{backup['filename']}/restore")

    assert response.status_code == 200
    body = response.json()
    assert body["restart"] is True and body["message"] is None
    assert runtime.restart_requested() and not runtime.stop_requested()


def test_restore_upload_under_the_launcher_restarts_too(client: TestClient, tmp_path: Path, monkeypatch):
    import backend.database as db_module

    valid_backup = tmp_path / "external.db"
    shutil.copy2(db_module.DB_PATH, valid_backup)
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")

    response = client.post(
        "/backups/restore-upload",
        files={"file": ("external.db", valid_backup.read_bytes(), "application/octet-stream")},
    )

    assert response.status_code == 200
    assert runtime.restart_requested()


def test_a_refused_restore_neither_restarts_nor_stops(client: TestClient):
    response = client.post("/backups/newmoney_missing.db/restore")

    assert response.status_code == 404
    assert not runtime.restart_requested() and not runtime.stop_requested()


def test_create_backup_with_a_name_keeps_it_in_the_file_name(client: TestClient):
    body = client.post("/backup", json={"label": "avant import"}).json()
    assert body["label"] == "avant import"
    assert body["filename"].startswith("newmoney_") and body["filename"].endswith("__avant import.db")
    listed = {item["filename"]: item for item in client.get("/backups").json()}
    assert listed[body["filename"]]["label"] == "avant import"


def test_backup_without_a_name_has_no_label(client: TestClient):
    body = client.post("/backup").json()
    assert body["label"] is None
    assert "__" not in body["filename"]


def test_rename_backup_sets_changes_and_removes_the_name(client: TestClient):
    import backend.database as db_module

    original = client.post("/backup").json()["filename"]
    stamp = original[len("newmoney_"):-len(".db")]

    named = client.put(f"/backups/{original}/label", json={"label": "v1"}).json()
    assert named["filename"] == f"newmoney_{stamp}__v1.db" and named["label"] == "v1"
    assert (db_module.BACKUPS_DIR / named["filename"]).is_file()
    assert not (db_module.BACKUPS_DIR / original).exists()

    renamed = client.put(f"/backups/{named['filename']}/label", json={"label": "v2"}).json()
    assert renamed["filename"] == f"newmoney_{stamp}__v2.db"

    cleared = client.put(f"/backups/{renamed['filename']}/label", json={"label": ""}).json()
    assert cleared["filename"] == original and cleared["label"] is None


def test_rename_backup_cleans_forbidden_characters(client: TestClient):
    original = client.post("/backup").json()["filename"]
    body = client.put(f"/backups/{original}/label", json={"label": 'a/b:c..d?  '}).json()
    assert body["label"] == "a-b-c.d-"
    assert "/" not in body["filename"] and ".." not in body["filename"]


def test_rename_backup_errors(client: TestClient):
    assert client.put("/backups/newmoney_nope.db/label", json={"label": "x"}).status_code == 404
    assert client.put("/backups/..secret.db/label", json={"label": "x"}).status_code == 400
    assert client.put("/backups/other.db/label", json={"label": "x"}).status_code == 400
    first = client.post("/backup", json={"label": "pris"}).json()["filename"]
    stamp = first[len("newmoney_"):first.index("__")]
    clash = client.post("/backup").json()["filename"]
    # Only the timestamp is unique to a backup: two backups never clash, so force a clash by hand.
    import backend.database as db_module

    (db_module.BACKUPS_DIR / f"newmoney_{stamp}__pris2.db").write_bytes(b"x")
    assert client.put(f"/backups/{first}/label", json={"label": "pris2"}).status_code == 409
    assert clash


def test_a_named_backup_can_be_downloaded_and_restored(client: TestClient):
    named = client.post("/backup", json={"label": "garde"}).json()["filename"]
    assert client.get(f"/backups/{named}/download").status_code == 200
    assert client.post(f"/backups/{named}/restore").status_code == 200
