"""What the page and the messages say on a Mac, and how the helpers of the page work there."""

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import platforms
from backend.main import app
from backend.routers import folders, mcp_info, security
from backend.security import claude_cli
from backend.services import folder_picker


@pytest.fixture
def pretend_mac(monkeypatch):
    """The code believes it runs on a Mac."""
    monkeypatch.setattr(platforms, "is_mac", lambda: True)


@pytest.fixture
def no_native_picker():
    """Take the Mac dialog away after the test."""
    yield
    folder_picker.set_native_picker(None)


@pytest.mark.parametrize("system, name", [("darwin", "mac"), ("win32", "windows"), ("linux", "linux")])
def test_health_tells_the_page_which_system_it_runs_on(monkeypatch, system, name):
    monkeypatch.setattr(platforms.sys, "platform", system)
    assert TestClient(app).get("/health").json()["platform"] == name


# --- Folder dialog -------------------------------------------------------------------------------


def test_the_mac_window_answers_the_folder_dialog(monkeypatch, tmp_path, no_native_picker):
    monkeypatch.setattr(folder_picker.sys, "platform", "darwin")
    asked = []
    folder_picker.set_native_picker(lambda initial: asked.append(initial) or "/Users/claire/NovaCompte")
    assert folder_picker.pick_folder(str(tmp_path / "absent")) == "/Users/claire/NovaCompte"
    assert asked == [str(tmp_path)]  # the closest folder that exists


def test_one_mac_folder_dialog_at_a_time(monkeypatch, no_native_picker):
    monkeypatch.setattr(folder_picker.sys, "platform", "darwin")
    shown, close = threading.Event(), threading.Event()

    def dialog(initial):
        shown.set()
        close.wait(5)

    folder_picker.set_native_picker(dialog)
    first = threading.Thread(target=folder_picker.pick_folder)
    first.start()
    assert shown.wait(5)
    with pytest.raises(folder_picker.PickerBusyError):
        folder_picker.pick_folder()
    close.set()
    first.join(5)


def test_without_a_window_there_is_no_dialog_outside_windows(monkeypatch):
    monkeypatch.setattr(folder_picker.sys, "platform", "darwin")
    with pytest.raises(folder_picker.PickerUnavailableError):
        folder_picker.pick_folder()


# --- Finder and Claude Code ------------------------------------------------------------------------


def test_the_finder_shows_the_extension(monkeypatch, pretend_mac):
    started = []
    monkeypatch.setattr(mcp_info.subprocess, "Popen", lambda command, **options: started.append(command))
    assert mcp_info.show_in_file_explorer(Path("/Users/claire/Mes données/newmoney.mcpb")) is True
    assert started == [["/usr/bin/open", "-R", str(Path("/Users/claire/Mes données/newmoney.mcpb"))]]


def test_claude_code_is_found_where_a_mac_has_it(monkeypatch, pretend_mac, tmp_path):
    """An application started from the Dock has a short PATH: the usual folders are looked at too."""
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: None)
    monkeypatch.setattr(claude_cli.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(claude_cli, "MAC_TOOL_FOLDERS", (tmp_path / "opt",))
    assert claude_cli.find_claude() is None
    for folder in (tmp_path / "opt", tmp_path / ".local" / "bin"):
        folder.mkdir(parents=True)
        (folder / "claude").write_text("")
        assert claude_cli.find_claude() == folder / "claude"


def test_the_usual_folders_of_a_mac():
    assert claude_cli.MAC_TOOL_FOLDERS == (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))


def test_claude_code_finds_node_on_a_mac(monkeypatch, pretend_mac, tmp_path):
    """The npm version of Claude Code is a script for node, itself outside the PATH of the Dock."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    folders_seen = claude_cli._environment()["PATH"].split(claude_cli.os.pathsep)
    assert str(Path("/opt/homebrew/bin")) in folders_seen and str(Path("/usr/local/bin")) in folders_seen
    assert claude_cli._environment()["PATH"].startswith("/usr/bin:/bin")


# --- Messages --------------------------------------------------------------------------------------


def test_a_path_of_the_user_folder_can_be_typed_the_short_way(monkeypatch, pretend_mac, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert security._chosen_folder("~/NovaCompte") == tmp_path / "NovaCompte"


def test_the_messages_do_not_name_windows_on_a_mac(pretend_mac):
    refused = TestClient(app).post("/security/data-dir", json={"path": "NovaCompte"})
    assert "C:\\" not in security._relative_folder_message() and "/Users/vous/NovaCompte" in security._relative_folder_message()
    assert "Finder" in folders._password_uncheckable_message()
    assert "Explorateur" not in folders._password_uncheckable_message()
    assert refused.status_code in (409, 422)


def test_the_messages_stay_the_same_elsewhere(monkeypatch):
    monkeypatch.setattr(platforms, "is_mac", lambda: False)
    assert security._relative_folder_message().endswith("C:\\Users\\vous\\Documents\\NovaCompte")
    assert folders._password_uncheckable_message().endswith("dans l'Explorateur.")
