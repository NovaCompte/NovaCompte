"""Startup settings file: location, round trip, atomic write, default folder and network detection."""

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from backend import app_settings, platforms

BASE_DIR = Path(__file__).resolve().parent.parent


def test_settings_path_follows_the_environment_variable(tmp_path, monkeypatch):
    target = tmp_path / "elsewhere" / "settings.json"
    monkeypatch.setenv(app_settings.SETTINGS_ENV, str(target))
    assert app_settings.settings_path() == target


@pytest.mark.skipif(platforms.is_mac(), reason="a Mac has its own settings folder: tests/test_mac_settings.py")
def test_settings_path_defaults_to_appdata(monkeypatch, tmp_path):
    monkeypatch.delenv(app_settings.SETTINGS_ENV, raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert app_settings.settings_path() == tmp_path / "Roaming" / "New Money" / "settings.json"


def test_read_returns_none_without_a_file():
    assert app_settings.read_data_dir() is None


def test_write_then_read_round_trip_creates_the_parent_folder(tmp_path, monkeypatch):
    target = tmp_path / "new parent" / "settings.json"
    monkeypatch.setenv(app_settings.SETTINGS_ENV, str(target))
    chosen = tmp_path / "mes données"
    app_settings.write_data_dir(chosen)
    assert app_settings.read_data_dir() == chosen
    stored = json.loads(target.read_text(encoding="utf-8"))
    assert stored["version"] == 2 and stored["data_dir"] == str(chosen)
    assert [(f["name"], f["path"]) for f in stored["folders"]] == [("mes données", str(chosen))]


def test_write_is_atomic_and_leaves_no_temporary_file(tmp_path, monkeypatch):
    target = tmp_path / "cfg" / "settings.json"
    monkeypatch.setenv(app_settings.SETTINGS_ENV, str(target))
    app_settings.write_data_dir(tmp_path / "a")
    app_settings.write_data_dir(tmp_path / "b")
    assert [p.name for p in target.parent.iterdir()] == ["settings.json"]
    assert app_settings.read_data_dir() == tmp_path / "b"


def test_write_reaches_the_disk_before_the_file_is_replaced(tmp_path, monkeypatch):
    """A power cut right after the replace must not leave an empty settings file: flush and fsync come first."""
    target = tmp_path / "cfg" / "settings.json"
    monkeypatch.setenv(app_settings.SETTINGS_ENV, str(target))
    events = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd):
        """Record the size the written file has on disk when it is synced."""
        events.append(("fsync", os.fstat(fd).st_size))
        real_fsync(fd)

    def replace(source, destination):
        """Record the replace."""
        events.append(("replace", Path(destination).name))
        real_replace(source, destination)

    monkeypatch.setattr(app_settings.os, "fsync", fsync)
    monkeypatch.setattr(app_settings.os, "replace", replace)
    app_settings.write_data_dir(tmp_path / "a")
    assert [name for name, _ in events] == ["fsync", "replace"]
    assert events[0][1] == len(target.read_bytes())


def test_accents_and_apostrophe_are_kept_identical(tmp_path):
    chosen = tmp_path / "Données d'été"
    app_settings.write_data_dir(chosen)
    assert app_settings.read_data_dir() == chosen


def test_read_ignores_a_corrupt_or_incomplete_file(tmp_path):
    target = app_settings.settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    for content in ("not json", "[]", '{"version": 1}', '{"data_dir": 12}', '{"data_dir": "  "}'):
        target.write_text(content, encoding="utf-8")
        assert app_settings.read_data_dir() is None


def test_default_data_dir_is_new_money_under_documents_outside_the_code_folder():
    default = app_settings.default_data_dir()
    assert default.name == "NovaCompte"
    assert default.is_absolute()
    assert BASE_DIR not in default.parents
    assert default.parent.name  # a real folder name, not the root


@pytest.mark.skipif(platforms.is_mac(), reason="network paths of Windows; those of a Mac: tests/test_mac_settings.py")
def test_unc_path_is_a_network_path():
    assert app_settings.is_network_path(Path(r"\\nas\partage"))
    assert app_settings.is_network_path(Path(r"\\?\UNC\nas\partage"))


def test_local_drive_path_is_not_a_network_path():
    assert not app_settings.is_network_path(Path("C:/x"))
    assert not app_settings.is_network_path(Path(r"\\?\C:\x"))


def test_relative_path_is_not_a_network_path():
    assert not app_settings.is_network_path(Path("data"))


_PRINT_PATHS = (
    "import json, backend.database as d;"
    "print(json.dumps({n: (str(getattr(d, n)) if getattr(d, n) is not None else None)"
    " for n in ('DATA_ROOT', 'DATA_DIR', 'BACKUPS_DIR', 'IMPORTS_DIR', 'LOGS_DIR', 'DB_PATH')}, ensure_ascii=False))"
)


def _database_paths_in_a_fresh_process(settings_file: Path) -> dict:
    """Import backend.database in a new interpreter, where the paths are computed at load, and return them."""
    env = {**os.environ, app_settings.SETTINGS_ENV: str(settings_file), "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "-c", _PRINT_PATHS], cwd=BASE_DIR, env=env, capture_output=True, check=True, timeout=120
    )
    return json.loads(result.stdout.decode("utf-8"))


def test_database_paths_are_derived_from_the_chosen_folder(tmp_path):
    chosen = tmp_path / "Données d'été"
    app_settings.write_data_dir(chosen)
    paths = _database_paths_in_a_fresh_process(app_settings.settings_path())
    assert paths == {
        "DATA_ROOT": str(chosen),
        "DATA_DIR": str(chosen / "data"),
        "BACKUPS_DIR": str(chosen / "backups"),
        "IMPORTS_DIR": str(chosen / "imports"),
        "LOGS_DIR": str(chosen / "logs"),
        "DB_PATH": str(chosen / "data" / "newmoney.db"),
    }


def test_database_paths_are_none_without_a_chosen_folder(tmp_path):
    paths = _database_paths_in_a_fresh_process(tmp_path / "no-such-settings.json")
    assert paths == {name: None for name in paths} and len(paths) == 6


def test_without_a_data_folder_the_database_cannot_be_opened(monkeypatch):
    import backend.database as database
    from backend.security.state import security_state

    for name in ("DATA_ROOT", "DATA_DIR", "BACKUPS_DIR", "IMPORTS_DIR", "LOGS_DIR", "DB_PATH"):
        monkeypatch.setattr(database, name, None)
    security_state.lock()
    database.ensure_runtime_dirs()  # nothing to create, must not raise
    assert security_state.status() == "choose_folder"
    with pytest.raises(database.DatabaseLocked):
        security_state.unlock_with_key(b"\x00" * 32)
    with pytest.raises(database.DatabaseLocked):
        database.create_db_engine(None, b"\x00" * 32)


def test_import_services_read_the_data_folder_at_call_time(tmp_path, monkeypatch):
    import backend.database as database
    from backend.services import bank_import, qif_money_import

    monkeypatch.setattr(database, "DATA_DIR", tmp_path / "d")
    monkeypatch.setattr(database, "IMPORTS_DIR", tmp_path / "i")
    for module in (bank_import, qif_money_import):
        assert module.cache_dir() == tmp_path / "d" / "import_cache"
        assert module.imports_dir() == tmp_path / "i"


def test_clear_data_dir_forgets_only_the_folder(tmp_path):
    from backend import app_settings

    app_settings.write_data_dir(tmp_path / "Données d'été")
    app_settings.clear_data_dir()
    assert app_settings.read_data_dir() is None
    content = json.loads(app_settings.settings_path().read_text(encoding="utf-8"))
    assert content["version"] == app_settings.SETTINGS_VERSION and "data_dir" not in content
    assert [folder["path"] for folder in content["folders"]] == [str(tmp_path / "Données d'été")]
    assert [path.name for path in app_settings.settings_path().parent.iterdir()] == ["settings.json"]


def test_clear_data_dir_without_a_settings_file_does_nothing():
    from backend import app_settings

    app_settings.clear_data_dir()
    assert not app_settings.settings_path().exists()


def test_previous_data_dir_is_written_and_read_back(tmp_path):
    chosen, old = tmp_path / "nouveau", tmp_path / "ancien"
    app_settings.write_data_dir(chosen, previous=old)
    stored = json.loads(app_settings.settings_path().read_text(encoding="utf-8"))
    assert stored["version"] == 2 and stored["data_dir"] == str(chosen) and stored["previous_data_dir"] == str(old)
    assert app_settings.read_data_dir() == chosen
    assert app_settings.read_previous_data_dir() == old


def test_writing_a_data_dir_without_previous_forgets_the_previous_one(tmp_path):
    app_settings.write_data_dir(tmp_path / "a", previous=tmp_path / "old")
    app_settings.write_data_dir(tmp_path / "b")
    assert app_settings.read_previous_data_dir() is None
    assert "previous_data_dir" not in json.loads(app_settings.settings_path().read_text(encoding="utf-8"))


def test_clear_previous_data_dir_keeps_the_data_dir(tmp_path):
    app_settings.write_data_dir(tmp_path / "a", previous=tmp_path / "old")
    app_settings.clear_previous_data_dir()
    assert app_settings.read_previous_data_dir() is None
    assert app_settings.read_data_dir() == tmp_path / "a"
    assert [p.name for p in app_settings.settings_path().parent.iterdir()] == ["settings.json"]


def test_clear_previous_data_dir_without_a_file_does_nothing():
    app_settings.clear_previous_data_dir()
    assert not app_settings.settings_path().exists()


@pytest.mark.parametrize("content", ["not json", "[]", '{"version": 1, "previous_data_dir": ""}', '{"previous_data_dir": 3}'])
def test_read_previous_data_dir_ignores_an_unusable_file(content):
    path = app_settings.settings_path()
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    assert app_settings.read_previous_data_dir() is None


# --- Named list of account folders (settings version 2) ---


def write_raw(content: dict) -> None:
    """Write the settings file directly, bypassing app_settings (to build version 1 or odd files)."""
    target = app_settings.settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(content), encoding="utf-8")


def stored_settings() -> dict:
    """Return the settings file as written on disk."""
    return json.loads(app_settings.settings_path().read_text(encoding="utf-8"))


def test_version_1_file_is_migrated_with_names_from_the_paths(tmp_path):
    write_raw({"version": 1, "data_dir": str(tmp_path / "Perso"),
               "recent_data_dirs": [str(tmp_path / "Perso"), str(tmp_path / "Asso"), str(tmp_path / "x" / "Perso")],
               "previous_data_dir": str(tmp_path / "ancien")})
    folders = app_settings.read_folders()
    assert [(f.name, f.path) for f in folders] == [
        ("Perso", tmp_path / "Perso"), ("Asso", tmp_path / "Asso"), ("Perso (2)", tmp_path / "x" / "Perso")]
    assert len({f.id for f in folders}) == 3
    stored = stored_settings()
    assert stored["version"] == 2 and "recent_data_dirs" not in stored
    assert stored["previous_data_dir"] == str(tmp_path / "ancien")
    assert app_settings.read_data_dir() == tmp_path / "Perso"
    assert app_settings.read_folders() == folders  # the ids are stable once written


def test_migration_survives_a_read_only_settings_file(tmp_path, monkeypatch):
    write_raw({"version": 1, "data_dir": str(tmp_path / "Perso")})

    def refuse(content):
        """Simulate a settings file that cannot be rewritten."""
        raise OSError("read only")

    monkeypatch.setattr(app_settings, "_write_settings", refuse)
    assert [f.name for f in app_settings.read_folders()] == ["Perso"]
    assert app_settings.read_data_dir() == tmp_path / "Perso"


def test_current_folder_is_the_entry_of_data_dir(tmp_path):
    app_settings.write_data_dir(tmp_path / "A")
    app_settings.add_folder(tmp_path / "B")
    assert app_settings.current_folder().name == "A"
    assert app_settings.current_folder().path == tmp_path / "A"


def test_current_folder_is_none_without_a_data_dir_or_in_server_mode(tmp_path, monkeypatch):
    assert app_settings.current_folder() is None
    app_settings.write_data_dir(tmp_path / "A")
    monkeypatch.setattr(app_settings.server_mode, "enabled", lambda: True)
    assert app_settings.current_folder() is None


def test_add_folder_returns_the_existing_entry_for_the_same_path_whatever_the_case(tmp_path):
    first = app_settings.add_folder(tmp_path / "Comptes", "Comptes perso")
    again = app_settings.add_folder(Path(str(tmp_path / "Comptes").upper()), "Autre nom")
    assert again == first
    assert len(app_settings.read_folders()) == 1
    assert app_settings.folder_for_path(tmp_path / "comptes") == first


def test_add_folder_without_a_name_suggests_one_from_the_path(tmp_path):
    assert app_settings.add_folder(tmp_path / "Association").name == "Association"
    assert app_settings.add_folder(tmp_path / "x" / "Association").name == "Association (2)"
    assert app_settings.suggest_folder_name(tmp_path / "y" / "Association") == "Association (3)"


def test_name_is_trimmed_and_limited_to_60_characters():
    assert app_settings.clean_folder_name("  Association  ") == "Association"
    for bad in ("", "   ", "x" * 61):
        with pytest.raises(app_settings.FolderNameError):
            app_settings.clean_folder_name(bad)
    assert app_settings.clean_folder_name("x" * 60) == "x" * 60


def test_name_must_be_unique_without_case_except_for_the_folder_itself(tmp_path):
    folder = app_settings.add_folder(tmp_path / "A", "Association")
    with pytest.raises(app_settings.FolderNameError):
        app_settings.clean_folder_name("ASSOCIATION")
    assert app_settings.clean_folder_name("ASSOCIATION", exclude_id=folder.id) == "ASSOCIATION"
    with pytest.raises(app_settings.FolderNameError):
        app_settings.add_folder(tmp_path / "B", "association")


def test_rename_changes_only_the_name(tmp_path):
    folder = app_settings.add_folder(tmp_path / "A", "Avant")
    renamed = app_settings.rename_folder(folder.id, "  Après ")
    assert renamed == app_settings.Folder(folder.id, "Après", folder.path, folder.last_opened)
    assert app_settings.find_folder(folder.id) == renamed


def test_relocate_keeps_the_id_and_the_name(tmp_path):
    folder = app_settings.add_folder(tmp_path / "A", "Mes comptes")
    moved = app_settings.relocate_folder(folder.id, tmp_path / "ailleurs")
    assert (moved.id, moved.name, moved.path) == (folder.id, "Mes comptes", tmp_path / "ailleurs")
    assert app_settings.read_folders() == [moved]


def test_relocate_refuses_a_path_already_listed_for_another_entry(tmp_path):
    app_settings.add_folder(tmp_path / "A")
    other = app_settings.add_folder(tmp_path / "B")
    with pytest.raises(ValueError):
        app_settings.relocate_folder(other.id, tmp_path / "A")


def test_remove_folder_leaves_data_dir_and_the_others(tmp_path):
    app_settings.write_data_dir(tmp_path / "A")
    other = app_settings.add_folder(tmp_path / "B")
    third = app_settings.add_folder(tmp_path / "C")
    app_settings.remove_folder(other.id)
    assert [f.path for f in app_settings.read_folders()] == [tmp_path / "A", third.path]
    assert app_settings.read_data_dir() == tmp_path / "A"


@pytest.mark.parametrize("call", [
    lambda: app_settings.rename_folder("inconnu", "Nom"),
    lambda: app_settings.relocate_folder("inconnu", Path("x")),
    lambda: app_settings.remove_folder("inconnu"),
    lambda: app_settings.open_folder("inconnu"),
])
def test_unknown_id_raises_key_error(call):
    with pytest.raises(KeyError):
        call()


def test_open_folder_sets_data_dir_and_forgets_the_previous_folder(tmp_path):
    app_settings.write_data_dir(tmp_path / "A", previous=tmp_path / "ancien")
    target = app_settings.add_folder(tmp_path / "B")
    opened = app_settings.open_folder(target.id)
    assert opened == target
    assert app_settings.read_data_dir() == tmp_path / "B"
    assert app_settings.read_previous_data_dir() is None


def test_touch_folder_opened_writes_the_local_time_to_the_second(tmp_path):
    folder = app_settings.add_folder(tmp_path / "A")
    app_settings.touch_folder_opened(tmp_path / "A", datetime(2026, 12, 13, 9, 12, 0, 654321))
    assert app_settings.find_folder(folder.id).last_opened == "2026-12-13T09:12:00"


def test_touch_ignores_a_path_outside_the_list(tmp_path):
    app_settings.touch_folder_opened(tmp_path / "A", datetime(2026, 12, 13, 9, 12, 0))
    assert not app_settings.settings_path().exists()
    app_settings.add_folder(tmp_path / "B")
    before = app_settings.settings_path().read_bytes()
    app_settings.touch_folder_opened(tmp_path / "A", datetime(2026, 12, 13, 9, 12, 0))
    assert app_settings.settings_path().read_bytes() == before


def test_most_recent_present_folder_skips_missing_folders_and_the_excluded_one(tmp_path):
    names = ("old", "recent", "missing", "undated", "newest")
    for name in names:
        if name != "missing":
            (tmp_path / name).mkdir()
        app_settings.add_folder(tmp_path / name)
    stamps = {"old": 1, "recent": 5, "missing": 9, "newest": 7}
    for name, day in stamps.items():
        app_settings.touch_folder_opened(tmp_path / name, datetime(2026, 12, day, 8, 0, 0))
    assert app_settings.most_recent_present_folder().name == "newest"
    newest = app_settings.folder_for_path(tmp_path / "newest")
    assert app_settings.most_recent_present_folder(exclude_id=newest.id).name == "recent"


def test_most_recent_present_folder_puts_undated_folders_last(tmp_path):
    for name in ("undated", "dated"):
        (tmp_path / name).mkdir()
        app_settings.add_folder(tmp_path / name)
    assert app_settings.most_recent_present_folder().name == "undated"  # no date at all: the first one
    app_settings.touch_folder_opened(tmp_path / "dated", datetime(2026, 1, 1, 0, 0, 0))
    assert app_settings.most_recent_present_folder().name == "dated"
    assert app_settings.most_recent_present_folder(exclude_id=app_settings.folder_for_path(tmp_path / "dated").id).name == "undated"


def test_most_recent_present_folder_is_none_when_nothing_is_present(tmp_path):
    app_settings.add_folder(tmp_path / "gone")
    assert app_settings.most_recent_present_folder() is None


def test_write_data_dir_adds_the_folder_to_the_list_and_keeps_the_other_keys(tmp_path):
    write_raw({"version": 2, "data_dir": str(tmp_path / "A"),
               "folders": [{"id": "a1", "name": "Avant", "path": str(tmp_path / "A"), "last_opened": None}],
               "mcp_tokens": {"claude_code": {"hash": None, "source": "created"}}, "autre": 3})
    app_settings.write_data_dir(tmp_path / "B")
    app_settings.write_data_dir(tmp_path / "B")
    stored = stored_settings()
    assert stored["mcp_tokens"] == {"claude_code": {"hash": None, "source": "created"}} and stored["autre"] == 3
    assert [(f["id"], f["name"]) for f in stored["folders"]] == [("a1", "Avant"), (stored["folders"][1]["id"], "B")]
    assert stored["data_dir"] == str(tmp_path / "B")


def test_write_data_dir_with_previous_moves_the_entry_and_keeps_its_name(tmp_path):
    app_settings.write_data_dir(tmp_path / "A")
    entry = app_settings.rename_folder(app_settings.current_folder().id, "Mes comptes")
    app_settings.write_data_dir(tmp_path / "B", previous=tmp_path / "A")
    assert app_settings.read_folders() == [app_settings.Folder(entry.id, "Mes comptes", tmp_path / "B", None)]
    assert app_settings.read_previous_data_dir() == tmp_path / "A"


def test_clear_data_dir_keeps_the_list(tmp_path):
    app_settings.write_data_dir(tmp_path / "A")
    app_settings.add_folder(tmp_path / "B")
    app_settings.clear_data_dir()
    assert app_settings.read_data_dir() is None
    assert [f.name for f in app_settings.read_folders()] == ["A", "B"]


def test_read_folders_is_empty_in_server_mode(monkeypatch, tmp_path):
    app_settings.add_folder(tmp_path / "A")
    monkeypatch.setattr(app_settings.server_mode, "enabled", lambda: True)
    assert app_settings.read_folders() == []


def test_other_keys_survive_every_write(tmp_path):
    write_raw({"version": 2, "mcp_tokens": {"x": 1}})
    folder = app_settings.add_folder(tmp_path / "A")
    app_settings.rename_folder(folder.id, "B")
    app_settings.open_folder(folder.id)
    app_settings.touch_folder_opened(tmp_path / "A", datetime(2026, 1, 1))
    app_settings.clear_previous_data_dir()
    app_settings.clear_data_dir()
    app_settings.remove_folder(folder.id)
    assert stored_settings()["mcp_tokens"] == {"x": 1}


@pytest.mark.parametrize("folders", [
    "not a list", [42, None], [{"name": "sans id", "path": "C:/x"}], [{"id": "a", "name": "sans chemin"}]])
def test_unusable_entries_are_ignored(tmp_path, folders):
    write_raw({"version": 2, "data_dir": str(tmp_path / "A"), "folders": folders})
    assert app_settings.read_folders() == []
    assert app_settings.read_data_dir() == tmp_path / "A"


def test_two_entries_for_the_same_folder_read_as_one(tmp_path):
    write_raw({"version": 2, "folders": [
        {"id": "a", "name": "Premier", "path": str(tmp_path / "A")},
        {"id": "b", "name": "Second", "path": str(tmp_path / "a")}]})
    assert [f.id for f in app_settings.read_folders()] == ["a"]


# ---- Claude token hashes of this computer ----


def test_mcp_tokens_round_trip_and_keep_the_folders(tmp_path):
    folder = app_settings.add_folder(tmp_path / "A", "Comptes perso")
    app_settings.write_mcp_token("claude_desktop", "a" * 64, "copied")
    app_settings.write_mcp_token("claude_code", None, "created")
    assert app_settings.read_mcp_tokens() == {
        "claude_desktop": {"hash": "a" * 64, "source": "copied"},
        "claude_code": {"hash": None, "source": "created"},
    }
    assert app_settings.read_folders() == [folder]


def test_write_mcp_token_replaces_only_its_client():
    app_settings.write_mcp_token("claude_desktop", "a" * 64, "copied")
    app_settings.write_mcp_token("claude_code", "b" * 64, "created")
    app_settings.write_mcp_token("claude_desktop", "c" * 64, "created")
    assert stored_settings()["mcp_tokens"] == {
        "claude_desktop": {"hash": "c" * 64, "source": "created"},
        "claude_code": {"hash": "b" * 64, "source": "created"},
    }


def test_write_mcp_token_refuses_an_unknown_source():
    with pytest.raises(ValueError):
        app_settings.write_mcp_token("claude_desktop", "a" * 64, "guessed")
    assert not app_settings.settings_path().exists()


def test_read_mcp_tokens_is_empty_without_a_file():
    assert app_settings.read_mcp_tokens() == {}


@pytest.mark.parametrize("tokens", [
    "x", 7, None, [{"hash": "a", "source": "created"}],
    {"claude_desktop": 7},
    {"claude_desktop": {"hash": "a" * 64}},
    {"claude_desktop": {"hash": "a" * 64, "source": "guessed"}},
    {"claude_desktop": {"hash": 7, "source": "created"}},
    {"claude_desktop": {"hash": "", "source": "created"}},
    {"claude_desktop": {"hash": None, "source": "copied"}},
])
def test_unusable_mcp_token_entries_are_dropped(tokens):
    write_raw({"version": 2, "mcp_tokens": tokens})
    assert app_settings.read_mcp_tokens() == {}


def test_well_formed_entries_survive_a_broken_neighbour():
    write_raw({"version": 2, "mcp_tokens": {"claude_desktop": "x", "claude_code": {"hash": None, "source": "created"}}})
    assert app_settings.read_mcp_tokens() == {"claude_code": {"hash": None, "source": "created"}}


def test_read_mcp_tokens_is_empty_for_a_file_that_is_not_json():
    target = app_settings.settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("{not json", encoding="utf-8")
    assert app_settings.read_mcp_tokens() == {}


def test_read_mcp_tokens_never_raises_on_a_locked_file(monkeypatch):
    def locked(*args, **kwargs):
        raise PermissionError("verrouillé")

    app_settings.write_mcp_token("claude_desktop", "a" * 64, "copied")
    monkeypatch.setattr(Path, "read_text", locked)
    assert app_settings.read_mcp_tokens() == {}
    with pytest.raises(OSError):
        app_settings.write_mcp_token("claude_code", "b" * 64, "created")


def migrated_folder(path: Path) -> Path:
    """Write a version 1 settings file whose data_dir is path and read it once: path is then a migrated folder."""
    write_raw({"version": 1, "data_dir": str(path)})
    app_settings.read_folders()
    return path


def test_adopt_mcp_tokens_never_overwrites_an_entry_present_in_the_file(tmp_path):
    """The check is made on the file being written, not on an earlier snapshot."""
    folder = migrated_folder(tmp_path / "Perso")
    app_settings.write_mcp_token("claude_desktop", "n" * 64, "created")

    adopted = app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64, "claude_code": "c" * 64}, folder)

    assert adopted == ["claude_code"]
    assert app_settings.read_mcp_tokens() == {
        "claude_desktop": {"hash": "n" * 64, "source": "created"},
        "claude_code": {"hash": "c" * 64, "source": "copied"},
    }


def test_adopt_mcp_tokens_writes_nothing_when_nothing_is_new(tmp_path, monkeypatch):
    folder = migrated_folder(tmp_path / "Perso")
    app_settings.write_mcp_token("claude_desktop", None, "created")
    writes = []
    monkeypatch.setattr(app_settings, "_write_settings", lambda content: writes.append(content))

    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, folder) == []
    assert app_settings.adopt_mcp_tokens({}, folder) == []
    assert writes == []


@pytest.mark.parametrize("raw", ["{not json", "[1, 2]"])
def test_adopt_mcp_tokens_leaves_a_damaged_file_as_it_is(raw, tmp_path):
    target = app_settings.settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(raw, encoding="utf-8")

    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, tmp_path / "Perso") == []
    assert target.read_text(encoding="utf-8") == raw


def test_adopt_mcp_tokens_copies_from_a_folder_of_the_version_1_migration(tmp_path):
    folder = migrated_folder(tmp_path / "Perso")
    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, folder) == ["claude_desktop"]
    assert app_settings.read_mcp_tokens() == {"claude_desktop": {"hash": "o" * 64, "source": "copied"}}


def test_adopt_mcp_tokens_copies_nothing_from_a_folder_added_after_the_migration(tmp_path):
    """A folder opened later (another person's base, a restored export) must not feed the computer-wide entry."""
    migrated_folder(tmp_path / "Perso")
    added = app_settings.add_folder(tmp_path / "Importe", "Importé")
    app_settings.write_data_dir(tmp_path / "Neuf")
    before = app_settings.settings_path().read_bytes()

    for path in (added.path, tmp_path / "Neuf", tmp_path / "Inconnu"):
        assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, path) == []
    assert app_settings.settings_path().read_bytes() == before


def test_adopt_mcp_tokens_copies_nothing_without_a_settings_file(tmp_path):
    """No file: no folder came from the migration (a fresh install has no old token to carry over)."""
    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, tmp_path / "Perso") == []
    assert not app_settings.settings_path().exists()


def test_the_migration_marks_only_its_own_entries(tmp_path):
    write_raw({"version": 1, "data_dir": str(tmp_path / "Perso"), "recent_data_dirs": [str(tmp_path / "Asso")]})
    app_settings.add_folder(tmp_path / "Plus tard")
    marked = {Path(e["path"]).name: e.get("from_v1") for e in stored_settings()["folders"]}
    assert marked == {"Perso": True, "Asso": True, "Plus tard": None}


def test_the_migration_marker_survives_every_writer(tmp_path):
    perso = migrated_folder(tmp_path / "Perso")
    entry = app_settings.folder_for_path(perso)
    other = app_settings.add_folder(tmp_path / "Asso")
    app_settings.rename_folder(entry.id, "Comptes perso")
    app_settings.touch_folder_opened(perso, datetime(2026, 12, 13, 9, 0, 0))
    app_settings.open_folder(other.id)
    app_settings.open_folder(entry.id)
    app_settings.write_data_dir(tmp_path / "Encore", previous=perso)
    app_settings.write_data_dir(tmp_path / "Encore")
    app_settings.write_mcp_token("claude_code", None, "created")
    app_settings.clear_previous_data_dir()
    app_settings.clear_data_dir()
    stored = {e["id"]: e for e in stored_settings()["folders"]}
    assert stored[entry.id]["from_v1"] is True and stored[entry.id]["path"] == str(tmp_path / "Encore")
    assert "from_v1" not in stored[other.id]
    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, tmp_path / "Encore") == ["claude_desktop"]


@pytest.mark.parametrize("version", [1, None])
def test_the_migration_keeps_a_folders_list_already_in_the_file(tmp_path, version):
    """Version 3.0.0 keeps unknown keys but stamps version 1: going back to it once must not lose the list."""
    content = {"data_dir": str(tmp_path / "Perso"),
               "recent_data_dirs": [str(tmp_path / "PERSO"), str(tmp_path / "Nouveau")],
               "folders": [{"id": "a1", "name": "Comptes perso", "path": str(tmp_path / "Perso"),
                            "last_opened": "2026-12-13T09:00:00", "from_v1": True},
                           {"id": "b2", "name": "Association", "path": str(tmp_path / "Asso"), "last_opened": None}]}
    if version is not None:
        content["version"] = version
    write_raw(content)

    folders = app_settings.read_folders()

    assert [(f.id, f.name, f.path, f.last_opened) for f in folders][:2] == [
        ("a1", "Comptes perso", tmp_path / "Perso", "2026-12-13T09:00:00"),
        ("b2", "Association", tmp_path / "Asso", None)]
    assert [(f.name, f.path) for f in folders[2:]] == [("Nouveau", tmp_path / "Nouveau")]
    stored = stored_settings()
    assert stored["version"] == 2 and "recent_data_dirs" not in stored
    assert [e.get("from_v1") for e in stored["folders"]] == [True, None, True]


def test_settings_writers_never_lose_a_concurrent_change(tmp_path, monkeypatch):
    """Two writers in two threads: the second waits for the first, so neither change is saved over."""
    import threading

    app_settings.add_folder(tmp_path / "Perso")
    real_write = app_settings._write_settings
    main = threading.current_thread()
    other_thread: list[threading.Thread] = []

    def write_with_a_rival(content):
        """On the first write of the main thread, start a token creation in another thread, then write."""
        if threading.current_thread() is main and not other_thread:
            rival = threading.Thread(target=app_settings.write_mcp_token, args=("claude_code", "n" * 64, "created"))
            other_thread.append(rival)
            rival.start()
            rival.join(timeout=0.5)  # without the lock the rival saves now, and this stale write erases it
        real_write(content)

    monkeypatch.setattr(app_settings, "_write_settings", write_with_a_rival)
    app_settings.touch_folder_opened(tmp_path / "Perso", datetime(2026, 12, 13, 9, 0, 0))
    other_thread[0].join()

    assert app_settings.folder_for_path(tmp_path / "Perso").last_opened == "2026-12-13T09:00:00"
    assert app_settings.read_mcp_tokens() == {"claude_code": {"hash": "n" * 64, "source": "created"}}


# ---- The migration marker follows the data, never a foreign base (C-247) ----


def test_moving_an_unmarked_folder_onto_a_marked_entry_drops_the_marker(tmp_path):
    """The data moved there come from a folder added later: its tokens must not reach the computer."""
    marked = migrated_folder(tmp_path / "Perso")
    app_settings.add_folder(tmp_path / "Ami", "Ami")
    app_settings.write_data_dir(marked, previous=tmp_path / "Ami")
    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, marked) == []


def test_moving_a_marked_folder_onto_a_listed_entry_keeps_the_marker(tmp_path):
    """The data still come from a folder known before the update."""
    marked = migrated_folder(tmp_path / "Perso")
    app_settings.add_folder(tmp_path / "Cible", "Cible")
    app_settings.write_data_dir(tmp_path / "Cible", previous=marked)
    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, tmp_path / "Cible") == ["claude_desktop"]


def test_relocating_a_marked_folder_drops_the_marker(tmp_path):
    """Nothing proves the folder found again holds the same base."""
    marked = migrated_folder(tmp_path / "Perso")
    entry = app_settings.folder_for_path(marked)
    app_settings.relocate_folder(entry.id, tmp_path / "Ailleurs")
    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, tmp_path / "Ailleurs") == []


def test_forgetting_the_marker_of_a_folder(tmp_path):
    """Used before a base from elsewhere is installed in a folder."""
    marked = migrated_folder(tmp_path / "Perso")
    app_settings.forget_migration_marker(marked)
    assert app_settings.adopt_mcp_tokens({"claude_desktop": "o" * 64}, marked) == []
