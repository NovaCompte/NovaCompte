"""On a Mac: where the settings and the data go, which folders deserve a warning, one NovaCompte at a time, the lock delay."""

import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import app_settings, platforms
from backend.main import app
from backend.security import clock
from backend.security.state import SecurityState
from backend.services import data_folder
from launcher import instance

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="asks a real macOS")

MOUNTS = """\
/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)
devfs on /dev (devfs, local, nobrowse)
/dev/disk3s5 on /System/Volumes/Data (apfs, local, journaled, nobrowse, protect, root data)
map auto_home on /System/Volumes/Data/home (autofs, automounted, nobrowse)
//claire@nas._smb._tcp.local/Mes%20comptes on /Volumes/Mes comptes (smbfs, nodev, nosuid, mounted by claire)
nas:/volume1/famille on /Volumes/famille (nfs, nodev, nosuid, mounted by claire)
//claire@ancien/public on /Volumes/public (afpfs, nodev, nosuid)
https://dav.example.test/ on /Volumes/dav (webdav, nodev, noexec, nosuid)
/dev/disk6s1 on /Volumes/CLE USB (msdos, local, nodev, nosuid, noowners)
"""
"""Output of /sbin/mount on a Mac with network shares, reworked."""


@pytest.fixture
def home(monkeypatch, tmp_path) -> Path:
    """The code believes it runs on a Mac whose user folder is a temporary one, with the mounts above."""
    monkeypatch.setattr(platforms, "is_mac", lambda: True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(app_settings, "_mac_mounts", lambda: MOUNTS)
    monkeypatch.delenv(app_settings.SETTINGS_ENV, raising=False)
    return tmp_path


# --- Places --------------------------------------------------------------------------------------


def test_the_settings_go_where_a_mac_keeps_them(home, monkeypatch):
    assert app_settings.settings_path() == home / "Library" / "Application Support" / "NovaCompte" / "settings.json"
    monkeypatch.setenv(app_settings.SETTINGS_ENV, str(home / "ailleurs.json"))
    assert app_settings.settings_path() == home / "ailleurs.json"


def test_the_suggested_folder_is_outside_the_folders_icloud_takes(home):
    assert app_settings.default_data_dir() == home / "NovaCompte"
    assert app_settings.folder_warning(app_settings.default_data_dir()) is None


# --- Folders that deserve a warning ----------------------------------------------------------------


@pytest.mark.parametrize("path, network", [
    ("/Volumes/Mes comptes/NovaCompte", True),
    ("/Volumes/mes comptes", True),
    ("/Volumes/famille/x", True),
    ("/Volumes/public/x", True),
    ("/Volumes/dav/x", True),
    ("/Volumes/CLE USB/NovaCompte", False),
    ("/Volumes/famille 2/x", False),
    ("/Users/claire/NovaCompte", False),
])
def test_a_network_share_is_told_by_its_volume(home, path, network):
    assert app_settings.is_network_path(Path(path)) is network
    assert (app_settings.folder_warning(Path(path)) == data_folder.NETWORK_MESSAGE) is network


@pytest.mark.parametrize("place", ["Library/Mobile Documents/com~apple~CloudDocs", "Library/CloudStorage/OneDrive-Personnel",
                                   "Desktop", "Documents", "documents", "Dropbox"])
def test_a_folder_sent_to_an_online_service_is_told(home, place):
    assert app_settings.folder_warning(home / place / "NovaCompte") == app_settings.SYNCED_MESSAGE


@pytest.mark.parametrize("place", ["Documents perso", "Comptes", "Library/Application Support/x"])
def test_a_folder_that_stays_on_the_mac_has_no_warning(home, place):
    assert app_settings.folder_warning(home / place) is None


def test_the_synced_folders_are_a_matter_of_the_mac_only(monkeypatch, tmp_path):
    monkeypatch.setattr(platforms, "is_mac", lambda: False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert app_settings.folder_warning(tmp_path / "Documents" / "NovaCompte") is None


def test_choosing_a_synced_folder_asks_for_a_confirmation(home, monkeypatch, tmp_path):
    """The page already knows this answer: the one given for a network share."""
    monkeypatch.setenv(app_settings.SETTINGS_ENV, str(tmp_path / "reglages" / "settings.json"))
    monkeypatch.setattr("backend.database.DATA_ROOT", None)
    target = home / "Documents" / "NovaCompte"
    refused = TestClient(app).post("/security/data-dir", json={"path": str(target)})
    assert refused.status_code == 409
    assert refused.json() == {"detail": app_settings.SYNCED_MESSAGE, "network": True}
    assert not target.exists()


@mac_only
def test_the_real_mounts_can_be_read():
    assert " on / (apfs" in app_settings._mac_mounts()
    assert not app_settings.is_network_path(Path.home())


# --- One NovaCompte at a time --------------------------------------------------------------------


HOLDER = textwrap.dedent("""
    import sys
    from launcher import instance
    print(instance.acquire(), flush=True)
    sys.stdin.read()
""")


def _other_novacompte() -> tuple[subprocess.Popen, str]:
    """Start another process that tries to take the lock and keeps it; return it with its answer."""
    process = subprocess.Popen([sys.executable, "-c", HOLDER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                               cwd=Path(__file__).resolve().parent.parent)
    return process, process.stdout.readline().strip()


@pytest.fixture
def released():
    """Free the lock of this process after the test."""
    yield
    instance.release()


@mac_only
def test_a_second_novacompte_does_not_get_the_lock(released):
    assert instance.acquire() is True
    assert instance.acquire() is True  # asked twice by the same process: still ours
    other, answer = _other_novacompte()
    other.communicate(timeout=10)
    assert answer == "False"


@mac_only
def test_a_killed_novacompte_frees_the_lock(released):
    other, answer = _other_novacompte()
    assert answer == "True"
    assert instance.acquire() is False
    other.kill()
    other.wait(timeout=10)
    assert instance.acquire() is True


@mac_only
def test_a_released_lock_can_be_taken_by_another(released):
    """A restart: this process lets go, the new one takes over."""
    assert instance.acquire() is True
    instance.release()
    other, answer = _other_novacompte()
    other.communicate(timeout=10)
    assert answer == "True"
    assert (app_settings.settings_path().parent / "instance.lock").is_file()


# --- The lock delay --------------------------------------------------------------------------------


def test_the_lock_delay_uses_the_clock_that_counts_sleep():
    assert SecurityState().clock is clock.elapsed


def test_outside_a_mac_the_usual_clock_is_kept(monkeypatch):
    monkeypatch.setattr(platforms, "is_mac", lambda: False)
    assert abs(clock.elapsed() - time.monotonic()) < 0.1


def test_on_a_mac_the_clock_goes_on_during_sleep(monkeypatch):
    """time.monotonic stops while a Mac sleeps: a closed lid would leave the accounts open for hours."""
    monkeypatch.setattr(platforms, "is_mac", lambda: True)
    monkeypatch.setattr(clock.time, "CLOCK_MONOTONIC_RAW", 4, raising=False)
    monkeypatch.setattr(clock.time, "clock_gettime", lambda which: 1234.5 if which == 4 else pytest.fail("wrong clock"), raising=False)
    assert clock.elapsed() == 1234.5


@mac_only
def test_the_real_clock_of_a_mac_moves():
    before = clock.elapsed()
    time.sleep(0.05)
    assert 0.04 < clock.elapsed() - before < 1



@mac_only
def test_the_clock_is_the_one_of_macos_that_counts_sleep():
    """mach_continuous_time is the clock Apple documents as going on during sleep."""
    import ctypes

    class Timebase(ctypes.Structure):
        _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]

    system = ctypes.CDLL(None)
    system.mach_continuous_time.restype = ctypes.c_uint64
    base = Timebase()
    system.mach_timebase_info(ctypes.byref(base))
    assert abs(system.mach_continuous_time() * base.numer / base.denom / 1e9 - clock.elapsed()) < 0.1
