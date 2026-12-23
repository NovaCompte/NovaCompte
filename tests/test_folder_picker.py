"""The "Parcourir..." button: the Windows folder dialog opened by the server (POST /security/pick-folder)."""

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.security import guard
from backend.security.state import security_state
from backend.services import folder_picker
from tests.test_security_api import from_address

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


@pytest.fixture
def fake_dialog(monkeypatch):
    """Replace the dialog by a recorder answering `answer` (None: cancelled)."""
    calls = {"initial": [], "answer": r"D:\Mes données\NovaCompte"}

    def pick(initial=None):
        calls["initial"].append(initial)
        return calls["answer"]

    monkeypatch.setattr(folder_picker, "pick_folder", pick)
    return calls


def test_the_route_returns_the_folder_picked(fake_dialog):
    response = TestClient(app).post("/security/pick-folder", json={"initial": r"C:\Users\vous\Documents"})
    assert response.status_code == 200
    assert response.json() == {"path": r"D:\Mes données\NovaCompte"}
    assert fake_dialog["initial"] == [r"C:\Users\vous\Documents"]


def test_a_cancelled_dialog_returns_no_path(fake_dialog):
    fake_dialog["answer"] = None
    response = TestClient(app).post("/security/pick-folder", json={})
    assert response.status_code == 200
    assert response.json() == {"path": None}


@pytest.mark.real_security
def test_the_route_is_free_while_locked_and_saves_nothing(fake_dialog, monkeypatch):
    """The first-run screen has no session; the route only fills the field of the page."""
    security_state.lock()
    assert "/security/pick-folder" in guard.FREE_PATHS
    written = []
    monkeypatch.setattr("backend.app_settings.write_data_dir", lambda *a, **k: written.append(a))
    response = TestClient(app).post("/security/pick-folder", json={"initial": None})
    assert response.status_code == 200
    assert written == []


@pytest.mark.parametrize("address", ["192.168.1.20", "10.0.0.5"])
def test_another_device_cannot_open_the_dialog(fake_dialog, address):
    response = TestClient(from_address(app, address)).post("/security/pick-folder", json={})
    assert response.status_code == 403
    assert fake_dialog["initial"] == []


@pytest.mark.parametrize(
    "error, status",
    [
        (folder_picker.PickerBusyError("open"), 409),
        (folder_picker.PickerUnavailableError("no"), 501),
        (OSError("shell"), 500),
        (TypeError("ctypes"), 500),
    ],
)
def test_dialog_failures_are_french_errors(monkeypatch, error, status):
    def fail(initial=None):
        raise error

    monkeypatch.setattr(folder_picker, "pick_folder", fail)
    response = TestClient(app).post("/security/pick-folder", json={})
    assert response.status_code == status
    assert isinstance(response.json()["detail"], str) and response.json()["detail"]


@pytest.mark.real_security
def test_a_foreign_origin_cannot_open_the_dialog(fake_dialog):
    response = TestClient(app).post(
        "/security/pick-folder", json={}, headers={"Origin": "https://evil.example"}
    )
    assert response.status_code == 403
    assert fake_dialog["initial"] == []


def test_the_starting_folder_is_the_deepest_existing_one(tmp_path):
    existing = tmp_path / "a"
    existing.mkdir()
    assert folder_picker._starting_folder(str(existing / "b" / "c")) == str(existing)
    assert folder_picker._starting_folder(f'"{existing}"') == str(existing)
    assert folder_picker._starting_folder("relatif\\dossier") is None
    assert folder_picker._starting_folder("   ") is None
    assert folder_picker._starting_folder(None) is None


def test_one_dialog_at_a_time(monkeypatch):
    """A second request while a dialog is open is refused instead of stacking dialogs."""
    monkeypatch.setattr(folder_picker.sys, "platform", "win32")
    opened, release = threading.Event(), threading.Event()

    def browse(initial):
        opened.set()
        release.wait(5)
        return "C:\\Choisi"

    monkeypatch.setattr(folder_picker, "_browse", browse)
    result = {}
    first = threading.Thread(target=lambda: result.setdefault("path", folder_picker.pick_folder()))
    first.start()
    assert opened.wait(5)
    with pytest.raises(folder_picker.PickerBusyError):
        folder_picker.pick_folder()
    release.set()
    first.join(5)
    assert result["path"] == "C:\\Choisi"
    monkeypatch.setattr(folder_picker, "_browse", lambda initial: None)
    assert folder_picker.pick_folder() is None  # the lock is free again


def test_a_dialog_error_reaches_the_caller(monkeypatch):
    monkeypatch.setattr(folder_picker.sys, "platform", "win32")

    def browse(initial):
        raise OSError("shell32")

    monkeypatch.setattr(folder_picker, "_browse", browse)
    with pytest.raises(OSError):
        folder_picker.pick_folder()


def test_outside_windows_the_dialog_is_unavailable(monkeypatch):
    monkeypatch.setattr(folder_picker.sys, "platform", "linux")
    with pytest.raises(folder_picker.PickerUnavailableError):
        folder_picker.pick_folder()


def test_both_folder_fields_get_the_browse_button():
    index = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert index.index("/static/js/folder-picker.js") < index.index("/static/js/lock.js")
    assert 'window.folderPicker.attach(folder.input' in (FRONTEND / "js" / "lock.js").read_text(encoding="utf-8")
    security = (FRONTEND / "js" / "security.js").read_text(encoding="utf-8")
    assert 'window.folderPicker.attach(byId("security-datadir-path")' in security
    picker = (FRONTEND / "js" / "folder-picker.js").read_text(encoding="utf-8")
    assert '"/security/pick-folder"' in picker and "Parcourir..." in picker
