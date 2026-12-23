"""Tests for the move of the data folder from Options, and the deletion of the old folder afterwards.

The isolated data folder of conftest (tmp_path/isolated, unlocked) is the current folder.
"""

import contextlib
import hashlib
import os
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import backend.database as db_module
from backend import app_settings, runtime
from backend.main import app
from backend.mcp.session import tool_session
from backend.routers import security as security_router
from backend.security.state import security_state
from backend.services import data_folder, mny_rebuild
from backend.services.errors import ConflictError
from tests.security_helpers import TEST_KEY
from tests.test_data_folder import (
    NETWORK_MESSAGE,
    add_plaintext_files,
    digests,
    from_address,
    plaintext_notice_for,
    tree_snapshot,
    use_root,
    write_file,
)


@pytest.fixture(autouse=True)
def fresh_runtime(monkeypatch) -> SimpleNamespace:
    """Start each test with no restart or stop requested, outside launcher mode, and a fake uvicorn server."""
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)
    server = SimpleNamespace(should_exit=False)
    runtime.attach_server(server)
    return server


@pytest.fixture
def current() -> Path:
    """The current data folder (the isolated one), with backups, imports and a logs file next to its database."""
    root = db_module.DATA_ROOT
    write_file(root / "backups" / "newmoney_20260101_120000.db", b"sauvegarde" * 300)
    write_file(root / "imports" / "releve-été.qif", "!Type:Bank\nD01/01/2026\n".encode())
    write_file(root / "imports" / "cache" / "categories.json", b"{}")
    write_file(root / "logs" / "newmoney.log", b"une ligne de journal")
    return root


@pytest.fixture
def database_closed(current) -> None:
    """Lock the application, so that it holds the database of the current folder closed (the route locks before copying).

    move_root refuses a database that a program holds open, this test process included.
    """
    security_state.lock()


@pytest.fixture
def moved(current, tmp_path) -> Path:
    """A second folder that holds a verified copy of the current one (what a move from Options leaves)."""
    target = tmp_path / "Disque D" / "Données d'été"
    data_folder.prepare_folder(target)
    security_state.lock()
    data_folder.move_root(current, target)
    security_state.unlock_with_key(TEST_KEY)
    return target


def post_move(target: Path, **extra):
    """Ask the route to move the data to target."""
    return TestClient(app).post("/security/data-dir/move", json={"path": str(target), **extra})


def moved_files(root: Path) -> dict[str, str]:
    """Digests of the files of root that a move copies (everything but the logs)."""
    return {name: value for name, value in digests(root).items() if not name.startswith("logs/")}


# ---- move_root ----


def test_move_root_copies_every_file_and_keeps_the_originals(current, database_closed, tmp_path):
    expected = moved_files(current)
    before = tree_snapshot(current)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)

    copied = data_folder.move_root(current, target)

    assert sorted(copied) == sorted(expected)
    assert digests(target) == expected
    assert tree_snapshot(current) == before
    assert not (target / data_folder.STAGING_NAME).exists()


def test_move_root_refuses_a_folder_holding_a_database(current, tmp_path):
    before = tree_snapshot(current)
    target = tmp_path / "cible"
    write_file(target / "data" / "newmoney.db", b"autre base")
    with pytest.raises(data_folder.MigrationError, match="contient déjà une base"):
        data_folder.move_root(current, target)
    assert tree_snapshot(current) == before
    assert digests(target) == {"data/newmoney.db": hashlib.sha256(b"autre base").hexdigest()}


def test_move_root_refuses_a_database_another_program_holds_open(current, database_closed, tmp_path):
    before = tree_snapshot(current)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    with open(current / "data" / "newmoney.db", "rb"):
        with pytest.raises(data_folder.MigrationError, match="Fermez l'ancien NovaCompte avant de déplacer vos données."):
            data_folder.move_root(current, target)
    assert tree_snapshot(current) == before
    assert digests(target) == {}


@pytest.mark.parametrize("where", ["inside_source", "source_inside"])
def test_move_root_refuses_nested_folders(current, tmp_path, where):
    target = current / "sous-dossier" if where == "inside_source" else tmp_path
    with pytest.raises(data_folder.MigrationError, match="l'un dans l'autre"):
        data_folder.move_root(current, target)
    assert not (current / "sous-dossier").exists()


def test_a_failed_verification_removes_the_copies_and_keeps_the_originals(current, database_closed, tmp_path, monkeypatch):
    before = tree_snapshot(current)
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    monkeypatch.setattr(data_folder, "_file_digest", lambda path: str(path))  # every copy looks different
    with pytest.raises(data_folder.MigrationError, match="rien n'a été supprimé"):
        data_folder.move_root(current, target)
    assert tree_snapshot(current) == before
    assert digests(target) == {}


def test_a_failing_hook_removes_the_copies(current, database_closed, tmp_path):
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)

    def fail():
        """Simulate the settings file that cannot be written."""
        raise OSError("disque plein")

    with pytest.raises(data_folder.MigrationError):
        data_folder.move_root(current, target, after_copy=fail)
    assert digests(target) == {}


def test_the_hook_runs_when_every_copy_is_in_place(current, database_closed, tmp_path):
    target = tmp_path / "cible"
    data_folder.prepare_folder(target)
    seen = []
    data_folder.move_root(current, target, after_copy=lambda: seen.append(data_folder.has_database(target)))
    assert seen == [True]


# ---- the same-file guard of the shared copy ----


def test_a_destination_that_is_its_own_source_is_refused_by_move_root(current, database_closed, tmp_path, monkeypatch):
    """A junction or a link that makes the destination the very file of the source is not 'already identical'."""
    target = tmp_path / "cible"
    write_file(target / "imports" / "cache" / "categories.json", b"{}")  # identical content
    real = os.path.samefile
    monkeypatch.setattr(
        data_folder.os.path, "samefile", lambda a, b: True if Path(b).name == "categories.json" else real(a, b)
    )
    with pytest.raises(data_folder.MigrationError, match="categories.json"):
        data_folder.move_root(current, target)
    assert (current / "imports" / "cache" / "categories.json").read_bytes() == b"{}"
    assert not (target / "data").exists()


@pytest.mark.skipif(os.name != "nt", reason="a directory junction needs Windows")
def test_a_real_junction_to_the_source_is_refused(current, database_closed, tmp_path):
    """A target whose imports folder is a junction to the source's: its files are the originals, not copies."""
    target = tmp_path / "cible"
    target.mkdir()
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(target / "imports"), str(current / "imports")], capture_output=True)
    if made.returncode != 0:
        pytest.skip("cannot create a junction here")
    with pytest.raises(data_folder.MigrationError, match="lien ou jonction"):
        data_folder.move_root(current, target)
    assert (current / "imports" / "releve-été.qif").is_file()
    assert not (target / "data").exists()


def test_a_destination_that_is_its_own_source_is_refused_by_migrate_legacy(tmp_path, monkeypatch):
    legacy = data_folder.legacy_root()
    write_file(legacy / "data" / "newmoney.db", b"SQLite" * 100)
    write_file(legacy / "imports" / "a.qif", b"!Type:Bank")
    target = tmp_path / "cible"
    write_file(target / "imports" / "a.qif", b"!Type:Bank")
    monkeypatch.setattr(data_folder.os.path, "samefile", lambda a, b: True)
    with pytest.raises(data_folder.MigrationError, match="a.qif"):
        data_folder.migrate_legacy(target)
    assert (legacy / "data" / "newmoney.db").is_file() and (legacy / "imports" / "a.qif").is_file()


def test_an_identical_leftover_that_is_not_the_same_file_is_still_kept(current, database_closed, tmp_path):
    """The interrupted-move case keeps working: same content, other file."""
    target = tmp_path / "cible"
    write_file(target / "imports" / "cache" / "categories.json", b"{}")
    data_folder.move_root(current, target)
    assert data_folder.has_database(target)
    assert digests(target) == moved_files(current)


# ---- the move route ----


def test_the_move_copies_saves_both_folders_keeps_the_originals_and_restarts(current, tmp_path, monkeypatch):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    before = tree_snapshot(current)
    target = tmp_path / "Disque D" / "Données d'été"

    response = post_move(target)

    assert response.status_code == 200
    assert response.json() == {
        "restart": True,
        "old_root": str(current),
        "notice": plaintext_notice_for(target, "2 relevé(s) bancaire(s) importé(s) (data\\import_cache et imports)"),
    }
    assert app_settings.read_data_dir() == target
    assert app_settings.read_previous_data_dir() == current
    assert tree_snapshot(current) == before
    assert (target / "data" / "newmoney.db").read_bytes() == (current / "data" / "newmoney.db").read_bytes()
    assert sorted(path.name for path in target.iterdir()) == ["backups", "data", "imports", "logs"]
    assert runtime.restart_requested() and not runtime.stop_requested()


def test_the_move_outside_the_launcher_stops_the_server_with_the_relaunch_message(current, tmp_path, fresh_runtime):
    response = post_move(tmp_path / "cible")
    assert response.status_code == 200
    assert response.json() == {
        "restart": True,
        "message": "Dossier enregistré : relancez NovaCompte",
        "notice": plaintext_notice_for(
            tmp_path / "cible", "2 relevé(s) bancaire(s) importé(s) (data\\import_cache et imports)"
        ),
        "old_root": str(current),
    }
    assert fresh_runtime.should_exit is True and runtime.stop_requested()


def test_the_move_lists_the_files_in_clear_of_the_new_folder_and_deletes_none(current, tmp_path):
    add_plaintext_files(current)
    target = tmp_path / "cible"
    response = post_move(target)
    assert response.status_code == 200
    assert response.json()["notice"] == plaintext_notice_for(
        target,
        "3 fichier(s) d'extraction Money (data\\mny_extract et imports\\money-*), "
        "2 relevé(s) bancaire(s) importé(s) (data\\import_cache et imports), "
        "1 sauvegarde(s) en clair (backups)",
    )
    assert moved_files(target) == moved_files(current)
    # The move locks first, which deletes the cached analysis (C-270): it is not carried along.
    assert not [path for path in (target / "data" / "import_cache").glob("*")]


def test_the_base_is_locked_before_anything_is_copied(current, tmp_path, monkeypatch):
    seen = []
    real = data_folder.move_root

    def look(source, target, **kwargs):
        """Record whether the database is still open when the copy starts."""
        seen.append(db_module.engine is None and security_state.status() != "unlocked")
        return real(source, target, **kwargs)

    monkeypatch.setattr(data_folder, "move_root", look)
    assert post_move(tmp_path / "cible").status_code == 200
    assert seen == [True]


def test_the_setting_is_saved_while_the_originals_are_still_there(current, tmp_path, monkeypatch):
    real = app_settings.write_data_dir
    seen = []

    def write_and_look(path, previous=None):
        """Record whether the original database exists and the copy is already complete."""
        seen.append(((current / "data" / "newmoney.db").exists(), data_folder.has_database(path)))
        real(path, previous=previous)

    monkeypatch.setattr(app_settings, "write_data_dir", write_and_look)
    assert post_move(tmp_path / "cible").status_code == 200
    assert seen == [(True, True)]


def test_a_move_is_refused_when_the_folder_already_holds_a_database(current, tmp_path, fresh_runtime):
    target = tmp_path / "cible"
    write_file(target / "data" / "newmoney.db", b"une autre base")
    before = tree_snapshot(current)

    response = post_move(target)

    assert response.status_code == 409
    assert "contient déjà une base" in response.json()["detail"]
    assert digests(target) == {"data/newmoney.db": hashlib.sha256(b"une autre base").hexdigest()}
    assert tree_snapshot(current) == before
    assert app_settings.read_data_dir() is None
    assert security_state.status() == "unlocked"  # refused before locking
    assert not runtime.stop_requested() and fresh_runtime.should_exit is False


def test_a_move_is_refused_when_the_folders_are_nested(current, tmp_path):
    for target in (current / "sous-dossier", tmp_path):
        response = post_move(target)
        assert response.status_code == 409
        assert "l'un dans l'autre" in response.json()["detail"]
    assert not (current / "sous-dossier").exists()
    assert app_settings.read_data_dir() is None
    assert security_state.status() == "unlocked"


def test_a_move_to_the_current_folder_is_refused(current):
    assert post_move(current).status_code == 409


def test_a_move_to_a_network_folder_needs_a_confirmation(current, tmp_path, monkeypatch):
    target = tmp_path / "nas" / "NovaCompte"
    monkeypatch.setattr(app_settings, "is_network_path", lambda path: True)
    refused = post_move(target)
    assert refused.status_code == 409
    assert refused.json() == {"detail": NETWORK_MESSAGE, "network": True}
    assert not target.exists() and app_settings.read_data_dir() is None
    assert security_state.status() == "unlocked"
    accepted = post_move(target, confirm_network=True)
    assert accepted.status_code == 200
    assert app_settings.read_data_dir() == target


def test_a_failed_move_saves_nothing_removes_the_copies_and_says_how_to_go_on(current, tmp_path, monkeypatch, fresh_runtime):
    before = tree_snapshot(current)
    monkeypatch.setattr(data_folder, "_file_digest", lambda path: str(path))
    target = tmp_path / "cible"

    response = post_move(target)

    assert response.status_code == 500
    assert "rien n'a été supprimé" in response.json()["detail"]
    assert "déverrouillez" in response.json()["detail"]
    assert tree_snapshot(current) == before
    assert digests(target) == {}
    assert app_settings.read_data_dir() is None and app_settings.read_previous_data_dir() is None
    assert not runtime.stop_requested() and fresh_runtime.should_exit is False


def test_a_failed_setting_write_removes_the_copies(current, tmp_path, monkeypatch):
    def refuse(path, previous=None):
        """Simulate a settings file that cannot be written."""
        raise PermissionError("Accès refusé")

    monkeypatch.setattr(app_settings, "write_data_dir", refuse)
    target = tmp_path / "cible"
    assert post_move(target).status_code == 500
    assert digests(target) == {}


def test_a_relative_path_and_the_code_folder_are_refused(current):
    assert post_move(Path("relatif")).status_code == 422
    assert post_move(data_folder.legacy_root() / "ailleurs").status_code == 422


def test_the_move_is_refused_from_another_device(current, tmp_path):
    response = TestClient(from_address(app, "192.168.1.20")).post(
        "/security/data-dir/move", json={"path": str(tmp_path / "cible")}
    )
    assert response.status_code == 403
    assert app_settings.read_data_dir() is None
    assert not (tmp_path / "cible").exists()


@pytest.mark.real_security
@pytest.mark.parametrize("route", ["/security/data-dir/move", "/security/data-dir/delete-old"])
def test_the_routes_need_a_session(current, tmp_path, route):
    response = TestClient(app).post(route, json={"path": str(tmp_path / "cible")})
    assert response.status_code == 401
    assert app_settings.read_data_dir() is None
    assert not (tmp_path / "cible").exists()


@pytest.mark.real_security
def test_the_info_route_needs_a_session(current):
    assert TestClient(app).get("/security/data-dir/info").status_code == 401


# ---- the info route ----


def test_info_gives_the_current_folder_and_no_previous_one_by_default(current):
    assert TestClient(app).get("/security/data-dir/info").json() == {"data_dir": str(current), "previous_data_dir": None}


def test_info_gives_the_previous_folder_while_it_exists(current, moved, monkeypatch):
    use_root(monkeypatch, moved)
    app_settings.write_data_dir(moved, previous=current)
    info = TestClient(app).get("/security/data-dir/info").json()
    assert info == {"data_dir": str(moved), "previous_data_dir": str(current)}


def test_info_hides_a_previous_folder_that_is_gone(current, moved, monkeypatch, tmp_path):
    use_root(monkeypatch, moved)
    app_settings.write_data_dir(moved, previous=tmp_path / "disparu")
    assert TestClient(app).get("/security/data-dir/info").json()["previous_data_dir"] is None


# ---- deleting the old folder ----


@pytest.fixture
def after_restart(current, moved, monkeypatch) -> Path:
    """The state once NovaCompte runs on the new folder: the setting holds both, the old one is intact."""
    security_state.lock()  # a fresh process holds no connection on the old folder
    app_settings.write_data_dir(moved, previous=current)
    use_root(monkeypatch, moved)
    return moved


def post_delete(path: Path):
    """Ask the route to delete the old folder path."""
    return TestClient(app).post("/security/data-dir/delete-old", json={"path": str(path)})


def test_the_old_folder_is_deleted_when_it_holds_only_what_was_copied(current, after_restart):
    expected = moved_files(current)

    response = post_delete(current)

    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert not current.exists()
    assert moved_files(after_restart) == expected
    assert app_settings.read_previous_data_dir() is None
    assert app_settings.read_data_dir() == after_restart


def test_only_the_remembered_previous_folder_can_be_deleted(current, after_restart, tmp_path):
    other = tmp_path / "Autre"
    write_file(other / "data" / "newmoney.db", b"base de quelqu'un d'autre")
    before_current, before_other = tree_snapshot(current), tree_snapshot(other)
    for path in (other, after_restart, tmp_path, current / "data", data_folder.legacy_root()):
        response = post_delete(path)
        assert response.status_code == 403, path
        assert "ancien dossier" in response.json()["detail"]
    assert tree_snapshot(current) == before_current
    assert tree_snapshot(other) == before_other
    assert (after_restart / "data" / "newmoney.db").is_file()
    assert app_settings.read_previous_data_dir() == current


def test_nothing_can_be_deleted_without_a_remembered_previous_folder(current, moved, monkeypatch):
    use_root(monkeypatch, moved)
    app_settings.write_data_dir(moved)
    assert post_delete(current).status_code == 403
    assert (current / "data" / "newmoney.db").is_file()


def test_an_extra_file_in_the_old_folder_stops_the_deletion_and_is_listed(current, after_restart):
    write_file(current / "imports" / "nouveau-releve.qif", b"ajoute apres le deplacement")
    write_file(current / "notes personnelles.txt", b"a moi")
    before = tree_snapshot(current)

    response = post_delete(current)

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "imports/nouveau-releve.qif" in detail and "notes personnelles.txt" in detail
    assert tree_snapshot(current) == before
    assert app_settings.read_previous_data_dir() == current


def test_a_file_that_differs_from_its_copy_stops_the_deletion(current, after_restart):
    (after_restart / "imports" / "releve-été.qif").write_bytes(b"modifie dans le nouveau dossier")
    before = tree_snapshot(current)
    response = post_delete(current)
    assert response.status_code == 409
    assert "imports/releve-été.qif" in response.json()["detail"]
    assert tree_snapshot(current) == before


def test_a_file_missing_from_the_new_folder_stops_the_deletion(current, after_restart):
    (after_restart / "backups" / "newmoney_20260101_120000.db").unlink()
    before = tree_snapshot(current)
    response = post_delete(current)
    assert response.status_code == 409
    assert "backups/newmoney_20260101_120000.db" in response.json()["detail"]
    assert tree_snapshot(current) == before


def test_the_database_and_its_key_file_may_have_changed_since_the_move(current, after_restart):
    """The new database is in use: it is expected to differ from the stale copy left in the old folder."""
    write_file(current / "data" / "newmoney.keys.json", b'{"version": 1}')
    write_file(after_restart / "data" / "newmoney.keys.json", b'{"version": 2}')
    with open(after_restart / "data" / "newmoney.db", "ab") as handle:
        handle.write(b"ecritures faites depuis le deplacement")
    response = post_delete(current)
    assert response.status_code == 200
    assert not current.exists()


def test_the_new_database_must_exist_for_the_old_one_to_be_deleted(current, after_restart):
    (after_restart / "data" / "newmoney.db").unlink()
    response = post_delete(current)
    assert response.status_code == 409
    assert (current / "data" / "newmoney.db").is_file()


def test_the_logs_of_the_old_folder_go_with_it(current, after_restart):
    assert (current / "logs" / "newmoney.log").is_file()
    assert post_delete(current).status_code == 200
    assert not current.exists()


def test_a_delete_when_the_old_folder_is_already_gone_clears_the_memory(current, after_restart):
    assert post_delete(current).status_code == 200
    app_settings.write_data_dir(after_restart, previous=current)  # stale memory
    response = post_delete(current)
    assert response.status_code == 200
    assert app_settings.read_previous_data_dir() is None


def test_a_file_that_cannot_be_deleted_is_reported_and_the_memory_is_kept(current, after_restart, monkeypatch):
    stuck = current / "backups" / "newmoney_20260101_120000.db"
    real_unlink = Path.unlink

    def refuse_one(self, *args, **kwargs):
        """The backup is held open by another program."""
        if self == stuck:
            raise PermissionError("Fichier utilisé")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse_one)
    response = post_delete(current)
    assert response.status_code == 500
    assert "newmoney_20260101_120000.db" in response.json()["detail"]
    assert stuck.is_file()
    assert app_settings.read_previous_data_dir() == current


def test_an_old_folder_that_holds_the_new_one_is_never_deleted(tmp_path, monkeypatch):
    """A remembered folder that contains the current one (hand-edited settings) is refused."""
    inner = tmp_path / "inner"
    data_folder.prepare_folder(inner)
    write_file(inner / "data" / "newmoney.db", b"la base")
    use_root(monkeypatch, inner)
    app_settings.write_data_dir(inner, previous=tmp_path)
    response = post_delete(tmp_path)
    assert response.status_code == 409
    assert (inner / "data" / "newmoney.db").is_file()


def test_the_delete_is_refused_from_another_device(current, after_restart):
    response = TestClient(from_address(app, "192.168.1.20")).post("/security/data-dir/delete-old", json={"path": str(current)})
    assert response.status_code == 403
    assert (current / "data" / "newmoney.db").is_file()


# ---- the old folder reached again through the new one ----


def make_junction(link: Path, target: Path) -> None:
    """Make link a directory junction to target (Windows only; the test is skipped when it cannot be made)."""
    if os.name != "nt":
        pytest.skip("a directory junction needs Windows")
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    if made.returncode != 0:
        pytest.skip("cannot create a junction here")


def test_the_previous_folder_equal_to_the_current_one_is_never_deleted(current, tmp_path, monkeypatch):
    """Hand-edited settings: previous_data_dir is the folder in use itself."""
    security_state.lock()
    app_settings.write_data_dir(current, previous=current)
    before = tree_snapshot(current)
    response = post_delete(current)
    assert response.status_code == 409
    assert tree_snapshot(current) == before


def test_the_previous_folder_that_is_the_current_one_through_a_junction_is_never_deleted(current, tmp_path):
    """Same files on disk under another name: comparing each old file with its 'copy' would always match."""
    security_state.lock()
    link = tmp_path / "autre nom"
    make_junction(link, current)
    app_settings.write_data_dir(current, previous=link)
    before = tree_snapshot(current)
    response = post_delete(link)
    assert response.status_code == 409
    assert "même dossier" in response.json()["detail"]
    assert tree_snapshot(current) == before


def test_folders_that_are_the_same_on_disk_overlap_whatever_their_names(current, tmp_path, monkeypatch):
    """A subst drive, a mapped drive or a short name: simulated by samefile."""
    other = tmp_path / "autre"
    other.mkdir()
    assert data_folder.folders_overlap(current, current)
    assert not data_folder.folders_overlap(current, other)
    monkeypatch.setattr(data_folder.os.path, "samefile", lambda a, b: True)
    assert data_folder.folders_overlap(current, other)
    with pytest.raises(data_folder.OldFolderNotDeletable, match="même dossier"):
        data_folder.delete_old_folder(current, other)
    assert (current / "data" / "newmoney.db").is_file()


def test_a_backups_folder_that_is_a_junction_to_the_old_one_is_not_a_copy(current, moved, tmp_path, after_restart):
    """The new backups folder was a junction to the old one at move time: its files are the originals."""
    import shutil

    shutil.rmtree(moved / "backups")
    make_junction(moved / "backups", current / "backups")
    before = tree_snapshot(current)
    response = post_delete(current)
    assert response.status_code == 409
    assert "backups/newmoney_20260101_120000.db" in response.json()["detail"]
    assert tree_snapshot(current) == before


def test_a_junction_inside_the_old_folder_is_never_followed(current, after_restart, tmp_path):
    outside = tmp_path / "ailleurs"
    write_file(outside / "important.txt", b"a ne pas supprimer")
    make_junction(current / "imports" / "lien", outside)
    response = post_delete(current)
    assert response.status_code == 409
    assert (outside / "important.txt").read_bytes() == b"a ne pas supprimer"
    assert (current / "data" / "newmoney.db").is_file()


def test_a_folder_that_cannot_be_removed_is_reported_in_french(current, after_restart, monkeypatch):
    real_rmdir = Path.rmdir

    def refuse(self, *args, **kwargs):
        """The folder is the current folder of an open Explorer window."""
        if self == current / "imports":
            raise PermissionError("Accès refusé")
        return real_rmdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "rmdir", refuse)
    response = post_delete(current)
    assert response.status_code == 500
    assert "imports/" in response.json()["detail"] and "n'ont pas pu être supprimés" in response.json()["detail"]
    assert app_settings.read_previous_data_dir() == current


def test_the_refusal_explains_the_rotation_of_backups(current, after_restart):
    (after_restart / "backups" / "newmoney_20260101_120000.db").unlink()
    detail = post_delete(current).json()["detail"]
    assert "rotation" in detail and "vous-même" in detail


# ---- the settings file is never erased by the cleaning of the previous folder ----


def test_clearing_the_previous_folder_leaves_an_unreadable_file_alone(tmp_path):
    path = app_settings.settings_path()
    path.parent.mkdir(parents=True)
    path.write_text("{ not json", encoding="utf-8")
    app_settings.clear_previous_data_dir()
    assert path.read_text(encoding="utf-8") == "{ not json"


def test_clearing_the_previous_folder_raises_on_a_read_error_and_keeps_the_file(tmp_path, monkeypatch):
    app_settings.write_data_dir(tmp_path / "a", previous=tmp_path / "old")
    before = app_settings.settings_path().read_bytes()

    def refuse(self, *args, **kwargs):
        """Simulate a settings file that is locked by another program."""
        raise PermissionError("Accès refusé")

    with monkeypatch.context() as patched:
        patched.setattr(Path, "read_text", refuse)
        with pytest.raises(PermissionError):
            app_settings.clear_previous_data_dir()
    assert app_settings.settings_path().read_bytes() == before


def test_a_failing_memory_cleanup_does_not_turn_a_successful_delete_into_an_error(current, after_restart, monkeypatch):
    def refuse():
        """Simulate a settings file that cannot be rewritten."""
        raise PermissionError("Accès refusé")

    monkeypatch.setattr(app_settings, "clear_previous_data_dir", refuse)
    response = post_delete(current)
    assert response.status_code == 200
    assert not current.exists()


# ---- requests already using the database when the move starts ----


def hold_session(opener, release: threading.Event) -> threading.Thread:
    """Keep a database session open in another thread until release is set; return once it is open."""
    opened = threading.Event()

    def run():
        """Open the session, say so, wait for the release, close it."""
        with opener() as _:
            opened.set()
            release.wait(10)

    thread = threading.Thread(target=run)
    thread.start()
    assert opened.wait(5)
    return thread


@contextlib.contextmanager
def request_session():
    """The session of a route, as FastAPI opens it (get_db_session is a generator dependency)."""
    generator = db_module.get_db_session()
    session = next(generator)
    try:
        yield session
    finally:
        generator.close()


@pytest.mark.parametrize("opener", [request_session, tool_session], ids=["route", "mcp-tool"])
def test_a_move_waits_for_a_request_that_is_still_using_the_database(current, tmp_path, monkeypatch, opener):
    monkeypatch.setattr(security_router, "SESSION_WAIT_SECONDS", 10.0)
    release = threading.Event()
    thread = hold_session(opener, release)
    threading.Timer(0.5, release.set).start()
    try:
        response = post_move(tmp_path / "cible")
    finally:
        release.set()
        thread.join(5)
    assert response.status_code == 200
    assert data_folder.has_database(tmp_path / "cible")


@pytest.mark.parametrize("opener", [request_session, tool_session], ids=["route", "mcp-tool"])
def test_a_move_gives_up_when_a_request_keeps_the_database(current, tmp_path, monkeypatch, fresh_runtime, opener):
    monkeypatch.setattr(security_router, "SESSION_WAIT_SECONDS", 0.3)
    release = threading.Event()
    thread = hold_session(opener, release)
    try:
        response = post_move(tmp_path / "cible")
    finally:
        release.set()
        thread.join(5)
    assert response.status_code == 409
    assert response.json()["detail"] == "Une opération est en cours : réessayez dans un instant"
    assert not data_folder.has_database(tmp_path / "cible")
    assert digests(tmp_path / "cible") == {}
    assert app_settings.read_data_dir() is None and app_settings.read_previous_data_dir() is None
    assert db_module.engine is None  # the base stays locked
    assert not runtime.stop_requested() and fresh_runtime.should_exit is False


def test_a_move_is_refused_while_a_money_import_or_a_restore_runs(current, tmp_path, fresh_runtime):
    """An import or a restore replaces the database file: copying it meanwhile could take half of each."""
    before = tree_snapshot(current)
    with mny_rebuild.exclusive_database_operation():  # what an import or a restore holds while it runs
        response = post_move(tmp_path / "cible")
    assert response.status_code == 409
    assert response.json()["detail"] == "Une opération est en cours : réessayez dans un instant"
    assert security_state.status() == "unlocked"  # refused before locking
    assert tree_snapshot(current) == before
    assert digests(tmp_path / "cible") == {}
    assert app_settings.read_data_dir() is None and app_settings.read_previous_data_dir() is None
    assert not runtime.stop_requested() and fresh_runtime.should_exit is False


def test_an_import_or_a_restore_is_refused_while_a_move_copies(current, tmp_path, monkeypatch):
    real = data_folder.move_root
    seen = []

    def look(source, target, **kwargs):
        """Try to start an import while the copy runs."""
        try:
            with mny_rebuild.exclusive_database_operation():
                seen.append("started")
        except ConflictError:
            seen.append("refused")
        return real(source, target, **kwargs)

    monkeypatch.setattr(data_folder, "move_root", look)
    assert post_move(tmp_path / "cible").status_code == 200
    assert seen == ["refused"]


def test_sessions_are_counted_until_they_are_closed_and_never_leak(current):
    assert db_module.wait_for_idle_sessions(0) is True
    generator = db_module.get_db_session()
    next(generator)
    assert db_module.wait_for_idle_sessions(0.05) is False
    generator.close()
    assert db_module.wait_for_idle_sessions(0) is True
    security_state.lock()
    with pytest.raises(db_module.DatabaseLocked):
        next(db_module.get_db_session())
    with pytest.raises(db_module.DatabaseLocked):
        with tool_session():
            pass
    assert db_module.wait_for_idle_sessions(0) is True


@pytest.mark.parametrize("failing", ["_legacy_files", "_files_to_copy", "_check_not_in_use"])
def test_a_read_error_before_the_copy_says_so_in_french(current, tmp_path, monkeypatch, fresh_runtime, failing):
    """An unreadable disk during the preparation of a move is a message, not a bare 500."""

    def unreadable(*args, **kwargs):
        raise PermissionError(13, "access denied")

    monkeypatch.setattr(data_folder, failing, unreadable)
    before = tree_snapshot(current)

    response = post_move(tmp_path / "cible")

    assert response.status_code == 500
    assert "Lecture impossible" in response.json()["detail"]
    assert "déverrouillez" in response.json()["detail"]
    assert tree_snapshot(current) == before
    assert app_settings.read_data_dir() is None and not runtime.stop_requested()
