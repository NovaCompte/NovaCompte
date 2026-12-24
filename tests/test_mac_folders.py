"""Folders on a Mac: how two paths are compared, the files the Finder adds, and who may read the data.

The tests pretend to run on a Mac, except those about the rights, which only a POSIX system keeps.
"""

import os
import stat
import unicodedata
from pathlib import Path

import pytest

import backend.database as db_module
from backend import app_settings, platforms
from backend.services import data_folder, database_file

posix_only = pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX rights")
FINDER_FILE = ".DS_Store"


@pytest.fixture
def pretend_mac(monkeypatch):
    """The code believes it runs on a Mac, where nobody else holds a database."""
    monkeypatch.setattr(platforms, "is_mac", lambda: True)
    monkeypatch.setattr(database_file, "_held_on_mac", lambda path: False)


def rights(path: Path) -> int:
    """The permission bits of path."""
    return stat.S_IMODE(path.stat().st_mode)


def account_folder(root: Path) -> Path:
    """A folder holding what NovaCompte writes, with a file of the Finder at every level."""
    for name in data_folder.FOLDER_LAYOUT:
        (root / name).mkdir(parents=True)
        (root / name / FINDER_FILE).write_bytes(b"finder")
    (root / FINDER_FILE).write_bytes(b"finder")
    (root / "data" / "newmoney.db").write_bytes(b"base")
    return root


# --- Same folder ---------------------------------------------------------------------------------


def test_the_case_of_the_letters_does_not_matter_on_a_mac(pretend_mac, tmp_path):
    assert data_folder.same_folder(tmp_path / "Comptes", tmp_path / "comptes")


def test_the_two_ways_of_writing_an_accent_are_one_folder_on_a_mac(pretend_mac, tmp_path):
    """The Finder hands out decomposed accents, the keyboard types composed ones."""
    composed, decomposed = (unicodedata.normalize(form, "Données") for form in ("NFC", "NFD"))
    assert composed != decomposed
    assert data_folder.same_folder(tmp_path / composed, tmp_path / decomposed)
    assert data_folder.is_inside(tmp_path / decomposed / "2026", tmp_path / composed.upper())


def test_two_folders_stay_two_folders_on_a_mac(pretend_mac, tmp_path):
    assert not data_folder.same_folder(tmp_path / "Comptes", tmp_path / "Comptes 2")
    assert not data_folder.is_inside(tmp_path / "Comptes 2", tmp_path / "Comptes")


def test_accents_still_tell_two_folders_apart_outside_a_mac(monkeypatch, tmp_path):
    monkeypatch.setattr(platforms, "is_mac", lambda: False)
    composed, decomposed = (unicodedata.normalize(form, "Données") for form in ("NFC", "NFD"))
    assert not data_folder.same_folder(tmp_path / composed, tmp_path / decomposed)


# --- What the Finder leaves behind ---------------------------------------------------------------


def test_a_file_of_the_finder_is_not_foreign(pretend_mac, tmp_path):
    assert data_folder.foreign_entries(account_folder(tmp_path / "Comptes")) == []


def test_a_folder_named_like_the_file_of_the_finder_is_foreign(pretend_mac, tmp_path):
    root = tmp_path / "Comptes"
    (root / FINDER_FILE).mkdir(parents=True)
    assert data_folder.foreign_entries(root) == [FINDER_FILE]


def test_a_file_of_the_finder_is_foreign_outside_a_mac(monkeypatch, tmp_path):
    monkeypatch.setattr(platforms, "is_mac", lambda: False)
    assert data_folder.foreign_entries(account_folder(tmp_path / "Comptes")) == [FINDER_FILE]


def test_a_folder_goes_away_with_the_files_of_the_finder(pretend_mac, tmp_path):
    root = account_folder(tmp_path / "Comptes")
    data_folder.delete_folder_forever(root, [])
    assert not root.exists()


def test_an_old_folder_goes_away_with_the_files_of_the_finder(pretend_mac, tmp_path):
    old, new = account_folder(tmp_path / "ancien"), tmp_path / "nouveau"
    (new / "data").mkdir(parents=True)
    (new / "data" / "newmoney.db").write_bytes(b"base")
    assert data_folder.old_folder_problems(old, new) == []
    data_folder.delete_old_folder(old, new)
    assert not old.exists()


def test_a_move_leaves_the_files_of_the_finder_where_they_are(pretend_mac, tmp_path):
    """Both folders were shown by the Finder: its two different files must not look like a conflict."""
    source, target = account_folder(tmp_path / "ancien"), tmp_path / "nouveau"
    (target / "data").mkdir(parents=True)
    (target / "data" / FINDER_FILE).write_bytes(b"another view")
    data_folder.move_root(source, target)
    assert (target / "data" / "newmoney.db").read_bytes() == b"base"
    assert (target / "data" / FINDER_FILE).read_bytes() == b"another view"


def test_a_folder_holding_only_the_file_of_the_finder_is_empty(pretend_mac, tmp_path):
    folder = tmp_path / "Comptes"
    folder.mkdir()
    (folder / FINDER_FILE).write_bytes(b"finder")
    assert data_folder.is_empty_folder(folder)
    (folder / "photo.jpg").write_bytes(b"mine")
    assert not data_folder.is_empty_folder(folder)


# --- Who may read the data -----------------------------------------------------------------------


@posix_only
def test_the_folders_novacompte_creates_are_for_their_owner_only(pretend_mac, tmp_path):
    root = tmp_path / "Comptes"
    data_folder.prepare_folder(root)
    assert [rights(path) for path in (root, *(root / name for name in data_folder.FOLDER_LAYOUT))] == [0o700] * 5


@posix_only
def test_a_chosen_folder_that_existed_keeps_its_rights(pretend_mac, tmp_path):
    root = tmp_path / "Comptes"
    root.mkdir(mode=0o755)
    data_folder.prepare_folder(root)
    assert rights(root) == 0o755
    assert rights(root / "data") == 0o700


@pytest.mark.parametrize("start", [False, True], ids=["chosen", "opened again"])
def test_the_own_folders_of_a_copied_account_folder_become_private(pretend_mac, tmp_path, monkeypatch, start):
    """A folder copied from a PC is readable by every account of the Mac; the folder the user chose stays as it is."""
    root = account_folder(tmp_path / "Comptes")
    changed = []
    monkeypatch.setattr(platforms.os, "chmod", lambda path, mode: changed.append((Path(path), mode)))
    if start:
        for name in ("DATA", "BACKUPS", "IMPORTS", "LOGS"):
            monkeypatch.setattr(db_module, f"{name}_DIR", root / name.lower())
        monkeypatch.setattr(db_module, "DATA_ROOT", root)
        db_module.ensure_runtime_dirs()
    else:
        data_folder.prepare_folder(root)
    assert sorted(changed) == sorted((root / name, 0o700) for name in data_folder.FOLDER_LAYOUT)


@posix_only
def test_a_folder_put_back_at_the_start_is_for_its_owner_only(pretend_mac, tmp_path, monkeypatch):
    for name in ("DATA", "BACKUPS", "IMPORTS", "LOGS"):
        monkeypatch.setattr(db_module, f"{name}_DIR", tmp_path / name.lower())
    monkeypatch.setattr(db_module, "DATA_ROOT", tmp_path)
    db_module.ensure_runtime_dirs()
    assert rights(tmp_path / "imports") == 0o700


@posix_only
def test_the_folder_of_the_settings_is_for_its_owner_only(pretend_mac, tmp_path, monkeypatch):
    monkeypatch.setenv(app_settings.SETTINGS_ENV, str(tmp_path / "NovaCompte" / "settings.json"))
    app_settings._write_settings({})
    assert rights(tmp_path / "NovaCompte") == 0o700


@posix_only
def test_the_rights_of_the_docker_server_do_not_change(monkeypatch, tmp_path):
    monkeypatch.setattr(platforms, "is_mac", lambda: False)
    expected = tmp_path / "plain"
    expected.mkdir()
    data_folder.prepare_folder(tmp_path / "Comptes")
    assert rights(tmp_path / "Comptes" / "data") == rights(expected)


def test_a_disk_that_keeps_no_rights_is_still_usable(pretend_mac, tmp_path, monkeypatch):
    """A USB key formatted for Windows refuses the change: NovaCompte says so in its log and goes on."""
    def refused(*args, **kwargs):
        raise PermissionError("not supported")

    monkeypatch.setattr(platforms.os, "chmod", refused)
    data_folder.prepare_folder(tmp_path / "Comptes")
    assert (tmp_path / "Comptes" / "data").is_dir()
