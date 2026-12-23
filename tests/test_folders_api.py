"""Tests for the routes that list, create and open account folders, and for the folder name in /security/status."""

import logging
import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import backend.database as db_module
from backend import app_settings, runtime
from backend.main import app
from backend.routers import folders as folders_router
from backend.routers.security import LOCAL_FOLDER_ONLY_MESSAGE
from backend.security import guard, keys
from backend.security.state import security_state
from backend.services import data_folder
from tests.security_helpers import TEST_KEY
from tests.test_data_folder import from_address, use_root
from tests.test_security_api import FakeClock

PASSWORD = "mot de passe dossiers"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs: the unlock route runs the real derivation."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def fresh_runtime(monkeypatch):
    """No restart nor stop requested before each test, and outside launcher mode."""
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)


@pytest.fixture(autouse=True)
def forget_throttle():
    """Clear the retry delay of the test client address, which the process-wide state would carry to the next test."""
    yield
    security_state.record_success("testclient")


@pytest.fixture(autouse=True)
def drop_test_log_handlers(tmp_path):
    """Detach and close the root log handlers a deletion attached under tmp_path (the log beside the settings)."""
    yield
    root = logging.getLogger()
    for handler in list(root.handlers):
        filename = getattr(handler, "baseFilename", None)
        if filename and Path(filename).is_relative_to(tmp_path):
            root.removeHandler(handler)
            handler.close()


@pytest.fixture
def no_restart(monkeypatch) -> SimpleNamespace:
    """Replace the restart and the stop by functions that count their calls: no test ends a real process."""
    calls = SimpleNamespace(calls=0)

    def note() -> None:
        calls.calls += 1

    monkeypatch.setattr(runtime, "request_restart", note)
    monkeypatch.setattr(runtime, "request_stop", note)
    return calls


@pytest.fixture
def client() -> TestClient:
    """A client of the app whose isolated base (TEST_KEY) has a key file under PASSWORD."""
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)
    return TestClient(app)


@pytest.fixture
def listed() -> app_settings.Folder:
    """List the isolated data folder as "Comptes perso" and make it the data folder of the settings file."""
    app_settings.write_data_dir(db_module.DATA_ROOT)
    folder = app_settings.current_folder()
    return app_settings.rename_folder(folder.id, "Comptes perso")


def make_base(path) -> None:
    """Put a non-empty database file in path, so that it counts as a folder holding a NovaCompte base."""
    (path / "data").mkdir(parents=True)
    (path / "data" / "newmoney.db").write_bytes(b"une base")


def post_folder(client: TestClient, **payload):
    """POST /security/folders with payload."""
    return client.post("/security/folders", json=payload)


# ---- List ----


def test_list_gives_every_folder_most_recent_first_with_its_state(client, listed, tmp_path):
    base_folder = tmp_path / "Avec base"
    make_base(base_folder)
    old = app_settings.add_folder(base_folder, "Ancien")
    missing = app_settings.add_folder(tmp_path / "Disparu", "Disparu")
    app_settings.touch_folder_opened(listed.path, now=datetime(2026, 12, 2, 9, 0, 0))
    app_settings.touch_folder_opened(base_folder, now=datetime(2026, 12, 1, 9, 0, 0))

    body = client.get("/security/folders").json()

    assert body["new_folder_base"].endswith("NovaCompte")
    assert [(f["name"], f["current"], f["exists"], f["has_database"]) for f in body["folders"]] == [
        ("Comptes perso", True, True, True),
        ("Ancien", False, True, True),
        ("Disparu", False, False, False),
    ]
    first = body["folders"][0]
    assert first["id"] == listed.id and first["path"] == str(listed.path)
    assert first["last_opened"] == "2026-12-02T09:00:00"
    assert body["folders"][2]["id"] == missing.id and body["folders"][2]["last_opened"] is None
    assert body["folders"][1]["id"] == old.id


def test_list_is_empty_for_another_device(listed):
    response = TestClient(from_address(app, "192.168.1.20")).get("/security/folders")
    assert response.status_code == 200
    assert response.json() == {"folders": []}


# ---- New folder ----


def test_new_folder_is_prepared_listed_and_becomes_the_data_folder(client, listed, no_restart, tmp_path):
    target = tmp_path / "NovaCompte - Association"
    response = client.post("/security/folders", json={"mode": "new", "path": str(target), "name": "Association"})
    assert response.status_code == 200
    body = response.json()
    assert body["restart"] is True and body["folder_name"] == "Association"
    assert (target / "data").is_dir() and app_settings.read_data_dir() == target
    assert app_settings.find_folder(body["folder_id"]).path == target
    assert security_state.status() != "unlocked"  # the session in progress is closed
    assert no_restart.calls == 1


@pytest.mark.parametrize("name", [None, "", "  ", "x" * 61, "comptes PERSO"])
def test_new_folder_needs_a_valid_free_name(client, listed, no_restart, tmp_path, name):
    target = tmp_path / "Nouveau"
    payload = {"mode": "new", "path": str(target)}
    if name is not None:
        payload["name"] = name
    response = client.post("/security/folders", json=payload)
    assert response.status_code == 422, response.text
    assert not target.exists()
    assert app_settings.read_data_dir() == listed.path
    assert len(app_settings.read_folders()) == 1
    assert no_restart.calls == 0


@pytest.mark.parametrize("text", ["", "Documents\\NovaCompte", "C:dossier"])
def test_new_folder_refuses_a_relative_or_empty_path(client, listed, no_restart, text):
    assert post_folder(client, mode="new", path=text, name="Association").status_code == 422
    assert app_settings.read_data_dir() == listed.path


def test_new_folder_refuses_a_folder_holding_a_base(client, listed, no_restart, tmp_path):
    target = tmp_path / "Deja une base"
    make_base(target)
    response = post_folder(client, mode="new", path=str(target), name="Association")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Ce dossier contient déjà une base NovaCompte : utilisez Ouvrir un dossier existant."
    )
    assert len(app_settings.read_folders()) == 1 and no_restart.calls == 0


def test_new_folder_refuses_a_non_empty_folder(client, listed, no_restart, tmp_path):
    target = tmp_path / "Plein"
    target.mkdir()
    (target / "notes.txt").write_text("a", encoding="utf-8")
    response = post_folder(client, mode="new", path=str(target), name="Association")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Ce dossier n'est pas vide : choisissez un dossier vide ou un nouveau nom."
    )
    assert not (target / "data").exists() and len(app_settings.read_folders()) == 1


def test_new_folder_accepts_an_existing_empty_folder(client, listed, no_restart, tmp_path):
    target = tmp_path / "Vide"
    target.mkdir()
    assert post_folder(client, mode="new", path=str(target), name="Association").status_code == 200
    assert (target / "data").is_dir()


def test_new_folder_refuses_a_path_nested_with_a_listed_folder(client, listed, no_restart, tmp_path):
    inside = listed.path / "sous-dossier"
    containing = tmp_path
    for path in (inside, containing):
        response = post_folder(client, mode="new", path=str(path), name="Association")
        assert response.status_code == 409, path
        assert '"Comptes perso"' in response.json()["detail"], path
    # The open folder itself holds a base: that reason comes first.
    assert post_folder(client, mode="new", path=str(listed.path), name="Association").status_code == 409
    assert not inside.exists() and len(app_settings.read_folders()) == 1 and no_restart.calls == 0


def test_new_folder_on_a_network_path_asks_for_confirmation(client, listed, no_restart, tmp_path, monkeypatch):
    target = tmp_path / "nas" / "NovaCompte"
    monkeypatch.setattr(app_settings, "is_network_path", lambda path: True)
    refused = post_folder(client, mode="new", path=str(target), name="Association")
    assert refused.status_code == 409
    assert refused.json() == {"detail": folders_router.data_folder.NETWORK_MESSAGE, "network": True}
    assert not target.exists() and len(app_settings.read_folders()) == 1
    accepted = post_folder(client, mode="new", path=str(target), name="Association", confirm_network=True)
    assert accepted.status_code == 200
    assert app_settings.read_data_dir() == target


def test_a_name_with_characters_forbidden_in_paths_is_accepted(client, listed, no_restart, tmp_path):
    response = post_folder(client, mode="new", path=str(tmp_path / "Compta 2027"), name="Comptes: 2027?")
    assert response.status_code == 200, response.text
    assert response.json()["folder_name"] == "Comptes: 2027?"


def test_an_invalid_path_is_a_422_not_a_500(client, listed, no_restart):
    response = post_folder(client, mode="new", path="C:\\essai\\a<b>|c", name="Association")
    assert response.status_code == 422, response.text
    assert app_settings.read_data_dir() == listed.path and no_restart.calls == 0


# ---- Existing folder ----


def test_existing_folder_is_listed_under_the_suggested_name(client, listed, no_restart, tmp_path):
    target = tmp_path / "Mon Association"
    make_base(target)
    response = post_folder(client, mode="existing", path=str(target))
    assert response.status_code == 200, response.text
    assert response.json()["folder_name"] == "Mon Association"
    assert app_settings.read_data_dir() == target and no_restart.calls == 1


def test_existing_folder_keeps_the_name_it_is_given(client, listed, no_restart, tmp_path):
    target = tmp_path / "dossier-x"
    make_base(target)
    response = post_folder(client, mode="existing", path=str(target), name="  Association  ")
    assert response.json()["folder_name"] == "Association"
    assert [f.name for f in app_settings.read_folders()] == ["Comptes perso", "Association"]


def test_existing_folder_with_a_taken_name_is_a_422(client, listed, no_restart, tmp_path):
    target = tmp_path / "dossier-y"
    make_base(target)
    assert post_folder(client, mode="existing", path=str(target), name="COMPTES PERSO").status_code == 422
    assert app_settings.read_data_dir() == listed.path and len(app_settings.read_folders()) == 1


def test_existing_folder_already_listed_is_simply_opened(client, listed, no_restart, tmp_path):
    target = tmp_path / "Archive"
    make_base(target)
    other = app_settings.add_folder(target, "Archive")
    response = post_folder(client, mode="existing", path=str(target), name="Un autre nom")
    assert response.status_code == 200, response.text
    assert response.json()["folder_id"] == other.id and response.json()["folder_name"] == "Archive"
    assert len(app_settings.read_folders()) == 2 and app_settings.read_data_dir() == target


def test_existing_folder_without_a_base_is_refused(client, listed, no_restart, tmp_path):
    target = tmp_path / "Vide"
    target.mkdir()
    response = post_folder(client, mode="existing", path=str(target))
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Aucune base NovaCompte dans ce dossier : pour en créer une, utilisez Nouveau dossier."
    )
    assert len(app_settings.read_folders()) == 1 and no_restart.calls == 0


def test_existing_folder_that_is_the_open_one_is_refused(client, listed, no_restart):
    response = post_folder(client, mode="existing", path=str(listed.path))
    assert response.status_code == 409 and response.json()["detail"] == "Ce dossier est déjà ouvert."
    assert security_state.status() == "unlocked" and no_restart.calls == 0


# ---- Open ----


def test_open_switches_and_restarts(client, listed, no_restart, tmp_path, monkeypatch):
    monkeypatch.setenv(runtime.LAUNCHER_ENV, "1")
    target = tmp_path / "Autre"
    target.mkdir()
    other = app_settings.add_folder(target, "Autre")
    response = client.post("/security/folders/open", json={"id": other.id})
    assert response.status_code == 200, response.text
    assert response.json() == {"restart": True, "folder_id": other.id, "folder_name": "Autre"}
    assert app_settings.read_data_dir() == target
    assert security_state.status() != "unlocked" and no_restart.calls == 1


def test_open_under_start_bat_stops_with_a_message(client, listed, no_restart, tmp_path):
    other = app_settings.add_folder(tmp_path, "Racine")
    response = client.post("/security/folders/open", json={"id": other.id})
    assert response.status_code == 200 and "relancez" in response.json()["message"].lower()


def test_open_refuses_unknown_id_the_open_folder_and_a_missing_folder(client, listed, no_restart, tmp_path):
    missing = app_settings.add_folder(tmp_path / "Disparu", "Disparu")
    assert client.post("/security/folders/open", json={"id": "inconnu"}).status_code == 404
    assert client.post("/security/folders/open", json={"id": listed.id}).status_code == 409
    response = client.post("/security/folders/open", json={"id": missing.id})
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Dossier introuvable : {tmp_path / 'Disparu'}. Rebranchez le disque, ou utilisez Retrouver dans Options."
    )
    assert app_settings.read_data_dir() == listed.path and no_restart.calls == 0


def test_open_a_listed_folder_without_a_base_is_allowed(client, listed, no_restart, tmp_path):
    (tmp_path / "Neuf").mkdir()
    other = app_settings.add_folder(tmp_path / "Neuf", "Neuf")
    assert client.post("/security/folders/open", json={"id": other.id}).status_code == 200


def test_a_failing_settings_file_is_a_500_and_restarts_nothing(client, listed, no_restart, tmp_path, monkeypatch):
    other = app_settings.add_folder(tmp_path, "Racine")

    def broken(folder_id):
        raise OSError("disque plein")

    monkeypatch.setattr(app_settings, "open_folder", broken)
    response = client.post("/security/folders/open", json={"id": other.id})
    assert response.status_code == 500 and response.json()["detail"] == folders_router.SETTINGS_WRITE_FAILED_MESSAGE
    assert no_restart.calls == 0


def test_switching_locks_before_the_setting_is_written(client, listed, no_restart, tmp_path, monkeypatch):
    other = app_settings.add_folder(tmp_path, "Racine")
    real_open = app_settings.open_folder
    seen = []

    def checking(folder_id):
        seen.append(security_state.status())
        return real_open(folder_id)

    monkeypatch.setattr(app_settings, "open_folder", checking)
    assert client.post("/security/folders/open", json={"id": other.id}).status_code == 200
    assert seen and seen[0] != "unlocked"


# ---- Another device ----


def test_the_posts_are_refused_from_another_device(listed, tmp_path):
    other_device = TestClient(from_address(app, "192.168.1.20"))
    for path, payload in (
        ("/security/folders", {"mode": "new", "path": str(tmp_path / "x"), "name": "X"}),
        ("/security/folders/open", {"id": listed.id}),
    ):
        response = other_device.post(path, json=payload)
        assert response.status_code == 403 and response.json()["detail"] == LOCAL_FOLDER_ONLY_MESSAGE
    assert not (tmp_path / "x").exists() and app_settings.read_data_dir() == listed.path


# ---- Status ----


def test_status_names_the_open_folder_for_this_computer_only(client, listed):
    local = client.get("/security/status").json()
    assert local["folder_name"] == "Comptes perso" and local["folder_id"] == listed.id and local["folder_count"] == 1
    remote = TestClient(from_address(app, "192.168.1.20")).get("/security/status").json()
    assert not {"folder_name", "folder_id", "folder_count"} & set(remote)


def test_status_counts_the_folders_even_when_the_open_one_is_not_listed(client, tmp_path):
    app_settings.add_folder(tmp_path / "A", "A")
    body = client.get("/security/status").json()
    assert body["folder_count"] == 1 and "folder_name" not in body and "folder_id" not in body


# ---- Last opening, first launch ----


def test_unlock_records_the_last_opening(client, listed):
    assert app_settings.find_folder(listed.id).last_opened is None
    security_state.lock()
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    assert app_settings.find_folder(listed.id).last_opened is not None


def test_a_failing_settings_file_does_not_stop_the_unlock(client, listed, monkeypatch):
    def broken(path, now=None):
        raise OSError("fichier illisible")

    monkeypatch.setattr(app_settings, "touch_folder_opened", broken)
    security_state.lock()
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200


def test_first_launch_choice_enters_the_list(monkeypatch, tmp_path):
    security_state.lock()
    use_root(monkeypatch, None)
    target = tmp_path / "Premier"
    response = TestClient(app).post("/security/data-dir", json={"path": str(target)})
    assert response.status_code == 200, response.text
    assert [(f.path, f.name) for f in app_settings.read_folders()] == [(target, "Premier")]


# ---- Without a session ----


@pytest.mark.real_security
def test_the_three_routes_answer_without_a_session_while_the_application_is_locked(client, listed, tmp_path):
    security_state.lock()
    assert client.get("/security/folders").status_code == 200
    assert client.post("/security/folders/open", json={"id": "inconnu"}).status_code == 404
    assert client.post("/security/folders", json={"mode": "existing", "path": str(tmp_path)}).status_code == 409
    assert client.patch("/security/folders/x", json={"name": "Y"}).status_code == 423
    assert "/security/folders" in guard.FREE_PATHS and "/security/folders/open" in guard.FREE_PATHS


# ---- Existing folder, blank name ----


@pytest.mark.parametrize("name", ["", "   "])
def test_existing_folder_with_a_blank_name_takes_the_suggested_one(client, listed, no_restart, tmp_path, name):
    target = tmp_path / "Mon Association"
    make_base(target)
    response = post_folder(client, mode="existing", path=str(target), name=name)
    assert response.status_code == 200, response.text
    assert response.json()["folder_name"] == "Mon Association"


# ---- Rename, relocate, remove ----


def tree(path) -> list[str]:
    """Every file and folder under path, as sorted relative paths: what a route must leave as it is."""
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))


def test_rename_changes_the_name_and_nothing_on_disk(client, listed, tmp_path):
    before = tree(listed.path)
    response = client.patch(f"/security/folders/{listed.id}", json={"name": "  Budget famille  "})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == listed.id and body["name"] == "Budget famille" and body["path"] == str(listed.path)
    assert body["exists"] is True and body["current"] is True
    assert app_settings.find_folder(listed.id).name == "Budget famille"
    assert tree(listed.path) == before and app_settings.read_data_dir() == listed.path


def test_rename_refuses_a_name_already_taken_but_accepts_its_own_name_in_another_case(client, listed, tmp_path):
    other = app_settings.add_folder(tmp_path / "Autre", "Association")
    taken = client.patch(f"/security/folders/{other.id}", json={"name": "comptes PERSO"})
    assert taken.status_code == 422 and taken.json()["detail"] == "Un autre dossier porte déjà ce nom."
    assert app_settings.find_folder(other.id).name == "Association"
    same = client.patch(f"/security/folders/{listed.id}", json={"name": "COMPTES perso"})
    assert same.status_code == 200 and same.json()["name"] == "COMPTES perso"
    for bad in ("", "   ", "x" * 61):
        assert client.patch(f"/security/folders/{listed.id}", json={"name": bad}).status_code == 422
    assert app_settings.find_folder(listed.id).name == "COMPTES perso"


def test_relocate_a_missing_folder_to_a_folder_holding_a_base(client, listed, tmp_path):
    missing = app_settings.add_folder(tmp_path / "Disparu", "Archive")
    found = tmp_path / "Retrouve"
    make_base(found)
    response = client.patch(f"/security/folders/{missing.id}", json={"path": str(found)})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["id"], body["name"], body["path"], body["exists"]) == (missing.id, "Archive", str(found), True)
    assert app_settings.find_folder(missing.id).path == found
    assert app_settings.read_data_dir() == listed.path and len(app_settings.read_folders()) == 2


def test_relocate_and_rename_can_come_together(client, listed, tmp_path):
    missing = app_settings.add_folder(tmp_path / "Disparu", "Archive")
    found = tmp_path / "Retrouve"
    make_base(found)
    response = client.patch(f"/security/folders/{missing.id}", json={"name": "Ancien", "path": str(found)})
    assert response.status_code == 200, response.text
    assert (response.json()["name"], response.json()["path"]) == ("Ancien", str(found))


def test_a_refused_relocation_does_not_keep_the_rename(client, listed, tmp_path):
    missing = app_settings.add_folder(tmp_path / "Disparu", "Archive")
    (tmp_path / "Vide").mkdir()
    response = client.patch(f"/security/folders/{missing.id}", json={"name": "Ancien", "path": str(tmp_path / "Vide")})
    assert response.status_code == 409
    assert app_settings.find_folder(missing.id).name == "Archive"


def test_relocate_refuses_a_present_folder_a_folder_without_base_and_a_path_already_listed(client, listed, tmp_path):
    present = tmp_path / "Present"
    make_base(present)
    present_entry = app_settings.add_folder(present, "Present")
    elsewhere = tmp_path / "Ailleurs"
    make_base(elsewhere)
    refused = client.patch(f"/security/folders/{present_entry.id}", json={"path": str(elsewhere)})
    assert refused.status_code == 409 and refused.json()["detail"] == "Ce dossier n'est pas introuvable."

    missing = app_settings.add_folder(tmp_path / "Disparu", "Archive")
    (tmp_path / "Vide").mkdir()
    no_base = client.patch(f"/security/folders/{missing.id}", json={"path": str(tmp_path / "Vide")})
    assert no_base.status_code == 409 and no_base.json()["detail"] == folders_router.NO_BASE_TO_RELOCATE_MESSAGE

    listed_elsewhere = tmp_path / "Deja liste"
    make_base(listed_elsewhere)
    app_settings.add_folder(listed_elsewhere, "Deja liste")
    twice = client.patch(f"/security/folders/{missing.id}", json={"path": str(listed_elsewhere)})
    assert twice.status_code == 409
    assert twice.json()["detail"] == "Ce dossier figure déjà dans la liste."
    assert app_settings.find_folder(missing.id).path == tmp_path / "Disparu"
    assert app_settings.find_folder(present_entry.id).path == present


def test_patch_without_a_field_is_a_422(client, listed):
    assert client.patch(f"/security/folders/{listed.id}", json={}).status_code == 422


def test_remove_keeps_every_file_on_disk(client, listed, tmp_path):
    other_path = tmp_path / "Association"
    make_base(other_path)
    other = app_settings.add_folder(other_path, "Association")
    before = tree(other_path)
    response = client.delete(f"/security/folders/{other.id}")
    assert response.status_code == 204 and response.content == b""
    assert app_settings.find_folder(other.id) is None
    assert [f.id for f in app_settings.read_folders()] == [listed.id]
    assert tree(other_path) == before and (other_path / "data" / "newmoney.db").read_bytes() == b"une base"


def test_remove_refuses_the_open_folder(client, listed):
    response = client.delete(f"/security/folders/{listed.id}")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Le dossier ouvert ne se retire pas de la liste : ouvrez-en un autre d'abord."
    )
    assert app_settings.find_folder(listed.id) is not None


def test_unknown_id_is_404_on_patch_and_delete(client, listed):
    assert client.patch("/security/folders/inconnu", json={"name": "X"}).status_code == 404
    assert client.patch("/security/folders/inconnu", json={"path": "C:\\x"}).status_code == 404
    assert client.delete("/security/folders/inconnu").status_code == 404
    assert len(app_settings.read_folders()) == 1


def test_a_failing_settings_file_is_a_500_on_patch_and_delete(client, listed, tmp_path, monkeypatch):
    other = app_settings.add_folder(tmp_path / "Autre", "Autre")

    def broken(*args, **kwargs):
        raise OSError("disque plein")

    for name in ("rename_folder", "relocate_folder", "remove_folder"):
        monkeypatch.setattr(app_settings, name, broken)
    found = tmp_path / "Retrouve"
    make_base(found)
    for response in (
        client.patch(f"/security/folders/{other.id}", json={"name": "Nouveau"}),
        client.patch(f"/security/folders/{other.id}", json={"path": str(found)}),
        client.delete(f"/security/folders/{other.id}"),
    ):
        assert response.status_code == 500
        assert response.json()["detail"] == folders_router.SETTINGS_WRITE_FAILED_MESSAGE


def test_patch_and_delete_are_refused_from_another_device_and_without_session(listed, tmp_path):
    other_device = TestClient(from_address(app, "192.168.1.20"))
    for response in (
        other_device.patch(f"/security/folders/{listed.id}", json={"name": "Pirate"}),
        other_device.delete(f"/security/folders/{listed.id}"),
    ):
        assert response.status_code == 403 and response.json()["detail"] == LOCAL_FOLDER_ONLY_MESSAGE
    assert app_settings.find_folder(listed.id).name == "Comptes perso"


@pytest.mark.real_security
def test_patch_and_delete_need_a_session(client, listed):
    security_state.lock()
    assert client.patch(f"/security/folders/{listed.id}", json={"name": "X"}).status_code == 423
    assert client.delete(f"/security/folders/{listed.id}").status_code == 423
    assert app_settings.find_folder(listed.id).name == "Comptes perso"


def test_move_from_options_keeps_the_name_of_the_folder(client, listed, no_restart, tmp_path):
    target = tmp_path / "Disque D" / "Comptes"
    response = client.post("/security/data-dir/move", json={"path": str(target)})
    assert response.status_code == 200, response.text
    folders = app_settings.read_folders()
    assert [(f.id, f.name, f.path) for f in folders] == [(listed.id, "Comptes perso", target)]
    assert app_settings.read_data_dir() == target and app_settings.read_previous_data_dir() == listed.path


# ---- Delete for good ----


@pytest.fixture
def deletion(monkeypatch, tmp_path) -> SimpleNamespace:
    """Record each call of data_folder.delete_folder_forever and the order of the steps, then really delete.

    The open folder of these tests is the isolated folder of conftest.isolated_runtime_paths,
    created per test (function scope) under pytest's tmp_path, so the real deletion is allowed;
    the assertions keep every deletion inside tmp_path.
    """
    assert db_module.DATA_ROOT is not None and db_module.DATA_ROOT.is_relative_to(tmp_path)
    real_delete = data_folder.delete_folder_forever
    real_release = data_folder.release_log_files
    spy = SimpleNamespace(calls=[], events=[])

    def recording_delete(folder, others):
        assert Path(folder).is_relative_to(tmp_path)
        spy.calls.append((Path(folder), [Path(o) for o in others]))
        spy.events.append(("delete", security_state.status()))
        real_delete(folder, others)

    def recording_release(folder):
        spy.events.append(("release", security_state.status()))
        real_release(folder)

    monkeypatch.setattr(data_folder, "delete_folder_forever", recording_delete)
    monkeypatch.setattr(data_folder, "release_log_files", recording_release)
    return spy


def delete_forever(client: TestClient, folder_id: str, name: str = "Comptes perso", password: str = PASSWORD):
    """POST /security/folders/{folder_id}/delete-forever with the name and the password typed by the user."""
    return client.post(f"/security/folders/{folder_id}/delete-forever", json={"name": name, "password": password})


def test_contents_describes_the_open_folder_and_names_the_others(client, listed, tmp_path):
    for relative in ("backups/a.db", "backups/b.db", "imports/2026/releve.csv", "logs/newmoney.log"):
        (listed.path / relative).parent.mkdir(parents=True, exist_ok=True)
        (listed.path / relative).write_bytes(b"x")
    app_settings.add_folder(tmp_path / "Association", "Association")
    app_settings.add_folder(tmp_path / "Archive", "Archive")

    response = client.get(f"/security/folders/{listed.id}/contents")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "name": "Comptes perso",
        "path": str(listed.path),
        "database": True,
        "keyfile": True,
        "backups": 2,
        "imports": 1,
        "logs": 1,
        "foreign": [],
        "network": False,
        "others": ["Association", "Archive"],
        "confirmation": "open",
    }


def test_contents_lists_the_foreign_entries_and_tells_a_network_folder(client, listed, monkeypatch):
    (listed.path / "notes.txt").write_text("a", encoding="utf-8")
    monkeypatch.setattr(app_settings, "is_network_path", lambda path: True)
    body = client.get(f"/security/folders/{listed.id}/contents").json()
    assert body["foreign"] == ["notes.txt"] and body["network"] is True and body["others"] == []


def test_contents_of_the_open_folder_says_it_is_the_open_one(client, listed):
    body = client.get(f"/security/folders/{listed.id}/contents").json()
    assert body["confirmation"] == "open" and "refusal" not in body


def test_contents_of_another_folder_tells_which_confirmation_it_needs(client, listed, tmp_path):
    protected = other_folder(tmp_path, "Association")
    (protected.path / "backups").mkdir()
    (protected.path / "backups" / "a.db").write_bytes(b"x")
    blank = app_settings.add_folder(tmp_path / "Neuf", "Neuf")
    blank.path.mkdir()
    (blank.path / "data").mkdir()

    body = client.get(f"/security/folders/{protected.id}/contents").json()
    assert body["confirmation"] == "password" and body["database"] is True and body["keyfile"] is True
    assert body["backups"] == 1 and body["others"] == ["Comptes perso", "Neuf"]
    assert client.get(f"/security/folders/{blank.id}/contents").json()["confirmation"] == "name"
    assert client.get("/security/folders/inconnu/contents").status_code == 404


@pytest.mark.parametrize("damage", ["no_keyfile", "unreadable_keyfile"])
def test_contents_of_another_folder_whose_password_cannot_be_checked(client, listed, tmp_path, damage):
    other = other_folder(tmp_path, "Association")
    keyfile = keys.keyfile_path(other.path / "data")
    if damage == "no_keyfile":
        keyfile.unlink()
    else:
        keyfile.write_text("pas du json", encoding="utf-8")
    body = client.get(f"/security/folders/{other.id}/contents").json()
    assert body["confirmation"] == "impossible"
    assert body["refusal"] == folders_router._password_uncheckable_message()


def test_contents_of_a_missing_folder_is_a_409(client, listed, tmp_path):
    missing = app_settings.add_folder(tmp_path / "Disparu", "Disparu")
    response = client.get(f"/security/folders/{missing.id}/contents")
    assert response.status_code == 409 and "introuvable" in response.json()["detail"]


def test_an_unreadable_folder_is_a_409_on_both_routes(client, listed, no_restart, deletion, monkeypatch):
    def unreadable(folder):
        raise data_folder.FolderNotDeletable("Le contenu de data n'a pas pu être lu (Accès refusé) : rien n'a été supprimé.")

    monkeypatch.setattr(data_folder, "foreign_entries", unreadable)
    for response in (client.get(f"/security/folders/{listed.id}/contents"), delete_forever(client, listed.id)):
        assert response.status_code == 409
        assert response.json()["detail"] == (
            "Le contenu de data n'a pas pu être lu (Accès refusé) : rien n'a été supprimé."
        )
    assert deletion.calls == [] and listed.path.is_dir() and security_state.status() == "unlocked"


def test_delete_forever_checks_the_name_then_the_password_then_the_content(client, listed, no_restart, deletion):
    assert delete_forever(client, listed.id, name="comptes perso").status_code == 422
    assert delete_forever(client, listed.id, name="Comptes perso", password="faux").status_code == 401
    assert deletion.calls == []
    assert listed.path.is_dir() and app_settings.find_folder(listed.id) is not None
    assert security_state.status() == "unlocked" and no_restart.calls == 0


def test_the_name_typed_again_must_be_exact(client, listed, no_restart, deletion):
    response = delete_forever(client, listed.id, name="Comptes  perso")
    assert response.status_code == 422 and response.json()["detail"] == "Le nom saisi ne correspond pas."
    # Spaces around the name are forgiven, not inside nor the case.
    assert delete_forever(client, listed.id, name="  Comptes perso  ", password="faux").status_code == 401
    assert deletion.calls == []


def test_a_wrong_password_is_delayed_like_an_unlock(client, listed, no_restart, deletion, monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(security_state, "clock", clock)
    wrong = delete_forever(client, listed.id, password="faux")
    assert wrong.status_code == 401 and wrong.json()["detail"] == "Mot de passe actuel incorrect"
    at_once = delete_forever(client, listed.id)
    assert at_once.status_code == 429 and int(at_once.headers["Retry-After"]) >= 1
    assert deletion.calls == [] and listed.path.is_dir()
    clock.advance(int(at_once.headers["Retry-After"]))
    assert delete_forever(client, listed.id).status_code == 200


def test_a_key_file_that_does_not_hold_the_key_of_the_base_is_a_409(client, listed, no_restart, deletion):
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), b"\x01" * 32, PASSWORD, kdf_params=FAST_KDF)
    assert delete_forever(client, listed.id).status_code == 409
    keys.keyfile_path(db_module.DATA_DIR).unlink()
    assert delete_forever(client, listed.id).status_code == 409
    assert deletion.calls == [] and listed.path.is_dir()


def test_a_foreign_file_refuses_with_its_name(client, listed, no_restart, deletion):
    (listed.path / "notes.txt").write_text("a", encoding="utf-8")
    response = delete_forever(client, listed.id)
    assert response.status_code == 409
    assert "notes.txt" in response.json()["detail"] and "Rien n'a été supprimé" in response.json()["detail"]
    assert deletion.calls == [] and (listed.path / "data" / "newmoney.db").is_file()
    assert security_state.status() == "unlocked" and no_restart.calls == 0


def test_only_the_first_ten_foreign_entries_are_named(client, listed, no_restart, deletion):
    for index in range(12):
        (listed.path / f"notes{index:02d}.txt").write_text("a", encoding="utf-8")
    detail = delete_forever(client, listed.id).json()["detail"]
    assert "notes09.txt" in detail and "notes10.txt" not in detail and "2 autre(s)" in detail


def test_a_listed_folder_around_the_open_one_refuses_with_its_name(client, listed, no_restart, deletion, tmp_path):
    app_settings.add_folder(tmp_path, "Racine")
    response = delete_forever(client, listed.id)
    assert response.status_code == 409 and '"Racine"' in response.json()["detail"]
    assert deletion.calls == [] and listed.path.is_dir() and security_state.status() == "unlocked"


def test_an_unknown_folder_is_a_404(client, listed, no_restart, deletion):
    assert delete_forever(client, "inconnu").status_code == 404
    assert deletion.calls == [] and listed.path.is_dir()


# ---- Delete for good a folder that is not open ----

OTHER_PASSWORD = "mot de passe association"


def other_folder(tmp_path, name: str, password: str = OTHER_PASSWORD) -> app_settings.Folder:
    """List a folder of tmp_path that is not the open one, with a base and a key file of its own under password."""
    path = tmp_path / name
    make_base(path)
    keys.write_keyfile(keys.keyfile_path(path / "data"), b"\x07" * 32, password, kdf_params=FAST_KDF)
    return app_settings.add_folder(path, name)


def files_of(path) -> dict[str, bytes]:
    """Every file under path with its bytes: what deleting another folder must leave exactly as it was."""
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


def assert_open_folder_untouched(listed, before: dict[str, bytes], no_restart) -> None:
    """The open folder still runs: unlocked, same data_dir, still listed, its files byte for byte, nothing restarted."""
    assert security_state.status() == "unlocked"
    assert app_settings.read_data_dir() == listed.path and db_module.DATA_ROOT == listed.path
    assert app_settings.find_folder(listed.id) is not None
    assert files_of(listed.path) == before
    assert no_restart.calls == 0


def test_another_folder_is_deleted_with_its_own_password_and_the_open_one_keeps_working(
    client, listed, no_restart, deletion, tmp_path
):
    other = other_folder(tmp_path, "Association")
    kept = other_folder(tmp_path, "Archive", password="mot de passe archive")
    before_open, before_kept = files_of(listed.path), files_of(kept.path)

    response = delete_forever(client, other.id, name="Association", password=OTHER_PASSWORD)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["restart"] is False and body["message"] == "Dossier supprimé"
    assert "folder_id" not in body and "folder_name" not in body
    assert not other.path.exists() and app_settings.find_folder(other.id) is None
    # Every other listed folder, the open one included, was passed on to the overlap check.
    assert deletion.calls == [(other.path, [listed.path, kept.path])]
    assert all(status == "unlocked" for _, status in deletion.events)
    assert_open_folder_untouched(listed, before_open, no_restart)
    assert files_of(kept.path) == before_kept
    # The session still works.
    assert client.get("/security/folders").status_code == 200


def test_the_password_of_the_open_folder_does_not_delete_another_folder(client, listed, no_restart, deletion, tmp_path):
    other = other_folder(tmp_path, "Association")
    before = files_of(other.path)
    response = delete_forever(client, other.id, name="Association", password=PASSWORD)
    assert response.status_code == 401 and response.json()["detail"] == "Mot de passe actuel incorrect"
    assert deletion.calls == [] and files_of(other.path) == before
    assert app_settings.find_folder(other.id) is not None and security_state.status() == "unlocked"


def test_a_wrong_password_of_another_folder_counts_in_the_unlock_delay(
    client, listed, no_restart, deletion, tmp_path, monkeypatch
):
    clock = FakeClock()
    monkeypatch.setattr(security_state, "clock", clock)
    other = other_folder(tmp_path, "Association")
    assert delete_forever(client, other.id, name="Association", password="faux").status_code == 401
    at_once = delete_forever(client, other.id, name="Association", password=OTHER_PASSWORD)
    assert at_once.status_code == 429 and int(at_once.headers["Retry-After"]) >= 1
    # The same delay applies to the open folder's checks: one throttle per client.
    assert delete_forever(client, listed.id).status_code == 429
    assert deletion.calls == [] and other.path.is_dir()
    clock.advance(int(at_once.headers["Retry-After"]))
    assert delete_forever(client, other.id, name="Association", password=OTHER_PASSWORD).status_code == 200


def test_the_name_of_another_folder_must_be_exact(client, listed, no_restart, deletion, tmp_path):
    other = other_folder(tmp_path, "Association")
    response = delete_forever(client, other.id, name="association", password=OTHER_PASSWORD)
    assert response.status_code == 422 and response.json()["detail"] == "Le nom saisi ne correspond pas."
    assert deletion.calls == [] and other.path.is_dir()


def test_a_folder_never_initialised_is_deleted_with_its_name_alone(client, listed, no_restart, deletion, tmp_path):
    blank = tmp_path / "Neuf"
    (blank / "data").mkdir(parents=True)
    (blank / "logs").mkdir()
    folder = app_settings.add_folder(blank, "Neuf")
    before = files_of(listed.path)
    response = delete_forever(client, folder.id, name="Neuf", password="")
    assert response.status_code == 200, response.text
    assert response.json()["restart"] is False
    assert not blank.exists() and app_settings.find_folder(folder.id) is None
    assert_open_folder_untouched(listed, before, no_restart)


@pytest.mark.parametrize("damage", ["no_keyfile", "unreadable_keyfile", "keyfile_not_json_object"])
def test_another_folder_whose_password_cannot_be_checked_is_refused(
    client, listed, no_restart, deletion, tmp_path, damage
):
    other = other_folder(tmp_path, "Association")
    keyfile = keys.keyfile_path(other.path / "data")
    if damage == "no_keyfile":
        keyfile.unlink()
    elif damage == "unreadable_keyfile":
        keyfile.write_text("pas du json", encoding="utf-8")
    else:
        keyfile.write_text("[1, 2]", encoding="utf-8")
    before = files_of(other.path)
    response = delete_forever(client, other.id, name="Association", password=OTHER_PASSWORD)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail == folders_router._password_uncheckable_message()
    assert "Retirer de la liste" in detail and "Rien n'a été supprimé" in detail
    assert deletion.calls == [] and files_of(other.path) == before
    assert app_settings.find_folder(other.id) is not None and security_state.status() == "unlocked"


def test_another_folder_missing_on_disk_is_refused_and_stays_listed(client, listed, no_restart, deletion, tmp_path):
    missing = app_settings.add_folder(tmp_path / "Disparu", "Disparu")
    response = delete_forever(client, missing.id, name="Disparu", password=OTHER_PASSWORD)
    assert response.status_code == 409 and "introuvable" in response.json()["detail"]
    assert deletion.calls == [] and app_settings.find_folder(missing.id) is not None
    assert security_state.status() == "unlocked"


def test_another_folder_with_a_foreign_file_is_refused(client, listed, no_restart, deletion, tmp_path):
    other = other_folder(tmp_path, "Association")
    (other.path / "notes.txt").write_text("a", encoding="utf-8")
    response = delete_forever(client, other.id, name="Association", password=OTHER_PASSWORD)
    assert response.status_code == 409 and "notes.txt" in response.json()["detail"]
    assert deletion.calls == [] and (other.path / "notes.txt").is_file()


def test_another_folder_around_the_open_one_is_refused(client, listed, no_restart, deletion, tmp_path, monkeypatch):
    """A listed folder that holds the open one: deleting it would erase the open folder.

    tmp_path also holds the test's settings; the foreign check is set aside so that the overlap
    check is the one that refuses.
    """
    monkeypatch.setattr(data_folder, "foreign_entries", lambda folder: [])
    around = app_settings.add_folder(listed.path.parent, "Autour")
    before = files_of(listed.path)
    response = delete_forever(client, around.id, name="Autour", password="")
    assert response.status_code == 409 and '"Comptes perso"' in response.json()["detail"]
    assert deletion.calls == []
    assert_open_folder_untouched(listed, before, no_restart)


def test_another_folder_around_an_unlisted_open_folder_is_refused(client, no_restart, deletion, tmp_path, monkeypatch):
    """The open folder is protected even when it is not in the list."""
    monkeypatch.setattr(data_folder, "foreign_entries", lambda folder: [])
    around = app_settings.add_folder(db_module.DATA_ROOT.parent, "Autour")
    response = delete_forever(client, around.id, name="Autour", password="")
    assert response.status_code == 409 and "dossier ouvert" in response.json()["detail"]
    assert deletion.calls == [] and db_module.DATA_ROOT.is_dir() and security_state.status() == "unlocked"


def test_a_partial_deletion_of_another_folder_keeps_it_listed_and_locks_nothing(
    client, listed, no_restart, tmp_path, monkeypatch
):
    other = other_folder(tmp_path, "Association")

    def partial(folder, others):
        raise data_folder.FolderDeleteError("Suppression incomplète : data/newmoney.db.")

    monkeypatch.setattr(data_folder, "delete_folder_forever", partial)
    response = delete_forever(client, other.id, name="Association", password=OTHER_PASSWORD)
    assert response.status_code == 500 and response.json()["detail"] == "Suppression incomplète : data/newmoney.db."
    assert app_settings.find_folder(other.id) is not None
    assert security_state.status() == "unlocked" and app_settings.read_data_dir() == listed.path
    assert no_restart.calls == 0


def test_a_list_that_cannot_be_written_after_deleting_another_folder_says_so(
    client, listed, no_restart, deletion, tmp_path, monkeypatch
):
    other = other_folder(tmp_path, "Association")

    def broken(folder_id):
        raise OSError("disque plein")

    monkeypatch.setattr(app_settings, "remove_folder", broken)
    response = delete_forever(client, other.id, name="Association", password=OTHER_PASSWORD)
    assert response.status_code == 500
    assert response.json()["detail"] == folders_router.OTHER_DELETED_BUT_LIST_NOT_UPDATED_MESSAGE
    assert not other.path.exists() and security_state.status() == "unlocked" and no_restart.calls == 0


def test_success_unlists_the_folder_opens_the_most_recent_one_left_and_restarts(
    client, listed, no_restart, deletion, tmp_path
):
    b, c = tmp_path / "B", tmp_path / "C"
    make_base(b)
    make_base(c)
    app_settings.add_folder(b, "Bureau")
    folder_c = app_settings.add_folder(c, "Compta")
    app_settings.add_folder(tmp_path / "D", "Disque débranché")
    app_settings.touch_folder_opened(b, now=datetime(2026, 12, 10, 9, 0, 0))
    app_settings.touch_folder_opened(c, now=datetime(2026, 12, 12, 9, 0, 0))
    app_settings.touch_folder_opened(tmp_path / "D", now=datetime(2026, 12, 13, 9, 0, 0))
    open_path = listed.path

    response = delete_forever(client, listed.id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["restart"] is True and body["folder_id"] == folder_c.id and body["folder_name"] == "Compta"
    assert not open_path.exists()
    assert app_settings.find_folder(listed.id) is None
    assert app_settings.read_data_dir() == c
    assert security_state.status() != "unlocked" and no_restart.calls == 1
    # The missing folder D was left out of the overlap check: only B and C were passed on.
    assert deletion.calls == [(open_path, [b, c])]
    assert (b / "data" / "newmoney.db").is_file() and (c / "data" / "newmoney.db").is_file()


def test_a_missing_listed_folder_does_not_block_the_deletion(client, listed, no_restart, deletion, tmp_path):
    app_settings.add_folder(tmp_path / "Disparu", "Disparu")
    response = delete_forever(client, listed.id)
    assert response.status_code == 200, response.text
    assert deletion.calls == [(listed.path, [])] and not listed.path.exists()
    # A missing folder is never opened: no folder is left to open.
    assert "folder_id" not in response.json() and app_settings.read_data_dir() is None


def test_success_with_no_folder_left_clears_data_dir(client, listed, no_restart, deletion):
    response = delete_forever(client, listed.id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert "folder_id" not in body and "folder_name" not in body
    assert app_settings.read_data_dir() is None and app_settings.read_folders() == []
    assert not listed.path.exists() and no_restart.calls == 1


def test_the_log_handler_of_the_folder_is_released_before_deleting(client, listed, no_restart, deletion, tmp_path):
    (listed.path / "logs").mkdir()
    handler = logging.FileHandler(listed.path / "logs" / "newmoney.log", encoding="utf-8")
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        response = delete_forever(client, listed.id)
    finally:
        root.removeHandler(handler)
        handler.close()
    assert response.status_code == 200, response.text
    assert [event for event, _ in deletion.events] == ["release", "delete"]
    assert all(status != "unlocked" for _, status in deletion.events)  # locked before both
    assert not listed.path.exists()
    beside_settings = app_settings.settings_path().parent / "logs" / "newmoney.log"
    assert any(getattr(h, "baseFilename", None) == str(beside_settings) for h in root.handlers)


def test_a_log_beside_the_settings_that_cannot_be_opened_does_not_stop_the_deletion(
    client, listed, no_restart, deletion, monkeypatch
):
    def refused(*args, **kwargs):
        raise OSError("accès refusé")

    monkeypatch.setattr(folders_router.logging, "FileHandler", refused)
    assert delete_forever(client, listed.id).status_code == 200
    assert not listed.path.exists()


def test_a_partial_deletion_keeps_the_folder_listed_and_says_what_is_left(client, listed, no_restart, monkeypatch):
    message = (
        f"Ces éléments du dossier {listed.path} n'ont pas pu être supprimés : data/newmoney.db. "
        "Fermez les programmes qui les utilisent et réessayez."
    )

    def partial(folder, others):
        raise data_folder.FolderDeleteError(message)

    monkeypatch.setattr(data_folder, "delete_folder_forever", partial)
    response = delete_forever(client, listed.id)
    assert response.status_code == 500 and response.json()["detail"] == message
    assert app_settings.find_folder(listed.id) is not None
    assert app_settings.read_data_dir() == listed.path and no_restart.calls == 0


def test_a_request_still_using_the_database_refuses_the_deletion(client, listed, no_restart, deletion, monkeypatch):
    """A request or MCP call in flight keeps its handle on the base: nothing is deleted, the app stays locked."""
    waits = []

    def still_busy(timeout):
        waits.append((timeout, security_state.status()))
        return False

    monkeypatch.setattr(db_module, "wait_for_idle_sessions", still_busy)
    response = delete_forever(client, listed.id)
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Une opération est en cours : réessayez dans un instant"
    assert waits and waits[0][1] != "unlocked"  # the wait comes after the lock
    assert deletion.calls == [] and (listed.path / "data" / "newmoney.db").is_file()
    assert keys.keyfile_path(db_module.DATA_DIR).is_file()
    assert app_settings.find_folder(listed.id) is not None and app_settings.read_data_dir() == listed.path
    assert security_state.status() != "unlocked" and no_restart.calls == 0


def test_a_deletion_is_refused_while_a_money_import_or_a_restore_runs(client, listed, no_restart, deletion):
    """The deletion takes the lock shared with the Money import and the restores (exclusive_database_operation)."""
    from backend.services import mny_rebuild

    with mny_rebuild.exclusive_database_operation():
        response = delete_forever(client, listed.id)
    assert response.status_code == 409, response.text
    assert deletion.calls == [] and listed.path.is_dir() and app_settings.find_folder(listed.id) is not None


def test_a_folder_that_vanished_before_the_deletion_is_not_unlisted(client, listed, no_restart, deletion, monkeypatch):
    """A disk dropped between the password check and the deletion: 409, nothing deleted, the folder stays listed."""
    real_lexists = os.path.lexists
    monkeypatch.setattr(os.path, "lexists", lambda path: Path(path) != listed.path and real_lexists(path))
    response = delete_forever(client, listed.id)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert "introuvable" in detail and "Rien n'a été supprimé" in detail and "reste dans la liste" in detail
    assert deletion.calls == [] and app_settings.find_folder(listed.id) is not None
    assert app_settings.read_data_dir() == listed.path and no_restart.calls == 0
    assert security_state.status() == "unlocked"


def test_a_disk_dropped_while_waiting_for_requests_is_not_reported_deleted(
    client, listed, no_restart, deletion, monkeypatch
):
    """The wait for running requests may last 10 s: the folder is looked for again after it."""
    real_lexists, gone = os.path.lexists, []
    monkeypatch.setattr(os.path, "lexists", lambda path: (Path(path) != listed.path or not gone) and real_lexists(path))
    monkeypatch.setattr(db_module, "wait_for_idle_sessions", lambda timeout: gone.append(True) or True)
    response = delete_forever(client, listed.id)
    assert response.status_code == 409, response.text
    assert "reste dans la liste" in response.json()["detail"]
    assert deletion.calls == [] and app_settings.find_folder(listed.id) is not None and no_restart.calls == 0


def test_the_log_beside_the_settings_is_added_only_once():
    """A second attempt after a refused deletion must not open the same log file a second time."""
    target = str(app_settings.settings_path().parent / "logs" / "newmoney.log")
    folders_router._log_beside_settings()
    folders_router._log_beside_settings()
    handlers = [h for h in logging.getLogger().handlers if getattr(h, "baseFilename", None) == target]
    assert len(handlers) == 1


def test_a_refusal_at_deletion_time_is_a_409_and_restarts_nothing(client, listed, no_restart, monkeypatch):
    def refused(folder, others):
        raise data_folder.FolderNotDeletable("Le dossier a changé pendant la vérification : rien n'a été supprimé.")

    monkeypatch.setattr(data_folder, "delete_folder_forever", refused)
    response = delete_forever(client, listed.id)
    assert response.status_code == 409 and "a changé" in response.json()["detail"]
    assert app_settings.find_folder(listed.id) is not None and no_restart.calls == 0


@pytest.mark.real_security
def test_after_a_partial_deletion_the_folder_can_still_be_unlisted_or_left(client, listed, no_restart, monkeypatch, tmp_path):
    other_path = tmp_path / "Association"
    make_base(other_path)
    other = app_settings.add_folder(other_path, "Association")

    def partial(folder, others):
        raise data_folder.FolderDeleteError("Ces éléments n'ont pas pu être supprimés : data/newmoney.db.")

    monkeypatch.setattr(data_folder, "delete_folder_forever", partial)
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    assert delete_forever(client, listed.id).status_code == 500
    assert security_state.status() != "unlocked"

    anonymous = TestClient(app)
    listing = anonymous.get("/security/folders")
    assert listing.status_code == 200 and {f["name"] for f in listing.json()["folders"]} == {"Comptes perso", "Association"}
    opened = anonymous.post("/security/folders/open", json={"id": other.id})
    assert opened.status_code == 200, opened.text
    assert app_settings.read_data_dir() == other_path and no_restart.calls == 1


@pytest.mark.real_security
def test_contents_and_delete_forever_need_a_session(client, listed, deletion):
    security_state.lock()
    assert client.get(f"/security/folders/{listed.id}/contents").status_code == 423
    assert delete_forever(client, listed.id).status_code == 423
    assert deletion.calls == [] and listed.path.is_dir()


def test_contents_and_delete_forever_are_refused_from_another_device(listed, deletion):
    other_device = TestClient(from_address(app, "192.168.1.20"))
    for response in (
        other_device.get(f"/security/folders/{listed.id}/contents"),
        delete_forever(other_device, listed.id),
    ):
        assert response.status_code == 403 and response.json()["detail"] == LOCAL_FOLDER_ONLY_MESSAGE
    assert deletion.calls == [] and listed.path.is_dir()


def test_a_settings_file_that_cannot_be_written_after_the_deletion_says_so(
    client, listed, no_restart, deletion, monkeypatch
):
    def broken(folder_id):
        raise OSError("disque plein")

    monkeypatch.setattr(app_settings, "remove_folder", broken)
    response = delete_forever(client, listed.id)
    assert response.status_code == 500
    assert response.json()["detail"] == folders_router.DELETED_BUT_LIST_NOT_UPDATED_MESSAGE
    assert not listed.path.exists() and no_restart.calls == 0


# ---- A folder without key file: the name alone only when it holds no data ----


def keyless_folder(tmp_path, name: str = "Sans cle") -> app_settings.Folder:
    """List a folder that is not open, with the NovaCompte layout but no key file and no base."""
    path = tmp_path / name
    for sub in ("data", "backups", "imports", "logs"):
        (path / sub).mkdir(parents=True)
    return app_settings.add_folder(path, name)


@pytest.mark.parametrize(
    "relative",
    [
        "backups/a.db",
        "imports/2026/releve.csv",
        "data/newmoney.db.restore",
        "data/newmoney.db.enc",
        "data/newmoney.keys.json.tmp",
        "data/newmoney.db-journal",
        "data/mny_extract/x.csv",
        "data/import_cache/y.json",
    ],
)
def test_a_keyless_folder_holding_data_cannot_be_deleted(client, listed, no_restart, deletion, tmp_path, relative):
    folder = keyless_folder(tmp_path)
    (folder.path / relative).parent.mkdir(parents=True, exist_ok=True)
    (folder.path / relative).write_bytes(b"x")
    body = client.get(f"/security/folders/{folder.id}/contents").json()
    assert body["confirmation"] == "impossible" and body["refusal"] == folders_router._password_uncheckable_message()
    response = delete_forever(client, folder.id, name="Sans cle", password="")
    assert response.status_code == 409 and response.json()["detail"] == folders_router._password_uncheckable_message()
    assert deletion.calls == [] and (folder.path / relative).read_bytes() == b"x"
    assert app_settings.find_folder(folder.id) is not None


def test_a_keyless_folder_with_only_logs_and_an_empty_base_is_deleted_on_its_name(
    client, listed, no_restart, deletion, tmp_path
):
    folder = keyless_folder(tmp_path)
    (folder.path / "logs" / "newmoney.log").write_text("journal", encoding="utf-8")
    (folder.path / "data" / "newmoney.db").write_bytes(b"")
    assert client.get(f"/security/folders/{folder.id}/contents").json()["confirmation"] == "name"
    assert delete_forever(client, folder.id, name="Sans cle", password="").status_code == 200
    assert not folder.path.exists()


@pytest.mark.parametrize("target", ["data", "keyfile"])
def test_a_folder_whose_data_cannot_be_looked_at_is_impossible(
    client, listed, no_restart, deletion, tmp_path, monkeypatch, target
):
    folder = keyless_folder(tmp_path)
    blocked = folder.path / "data" if target == "data" else keys.keyfile_path(folder.path / "data")
    real_scandir, real_lstat = os.scandir, os.lstat

    def refusing_scandir(path="."):
        if Path(path) == blocked:
            raise PermissionError(13, "Accès refusé", str(path))
        return real_scandir(path)

    def refusing_lstat(path, *args, **kwargs):
        if Path(path) == blocked:
            raise PermissionError(13, "Accès refusé", str(path))
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "scandir", refusing_scandir)
    monkeypatch.setattr(os, "lstat", refusing_lstat)
    assert folders_router._confirmation(folder) == ("impossible", folders_router._password_uncheckable_message())
    response = delete_forever(client, folder.id, name="Sans cle", password="")
    assert response.status_code == 409 and deletion.calls == [] and folder.path.is_dir()


def test_an_empty_password_of_another_folder_is_a_401(client, listed, no_restart, deletion, tmp_path):
    other = other_folder(tmp_path, "Association")
    before = files_of(other.path)
    response = delete_forever(client, other.id, name="Association", password="")
    assert response.status_code == 401 and response.json()["detail"] == "Mot de passe actuel incorrect"
    assert deletion.calls == [] and files_of(other.path) == before


def test_a_listed_folder_inside_the_open_one_is_refused(client, listed, no_restart, deletion, monkeypatch):
    monkeypatch.setattr(data_folder, "foreign_entries", lambda folder: [])
    inside = listed.path / "imports" / "Dedans"
    inside.mkdir(parents=True)
    folder = app_settings.add_folder(inside, "Dedans")
    before = files_of(listed.path)
    response = delete_forever(client, folder.id, name="Dedans", password="")
    assert response.status_code == 409 and '"Comptes perso"' in response.json()["detail"]
    assert deletion.calls == [] and inside.is_dir()
    assert_open_folder_untouched(listed, before, no_restart)
