"""Hardening of the server mode and of the lock: sessions, attempts, headers, uploads, startup backup."""

import errno
import shutil
from collections import namedtuple

import pytest
from fastapi.testclient import TestClient

import backend.database as db_module
from backend import app_settings
from backend.main import app
from backend.security import guard, keys, state
from backend.security.state import security_state
from tests.test_security_api import FakeClock

pytestmark = pytest.mark.real_security

PASSWORD = "correct horse battery"
"""Same as the password provision_password writes (checked by the first unlock of the tests)."""
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
DiskUsage = namedtuple("DiskUsage", "total used free")


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs so the routes stay fast."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def fresh_throttle(monkeypatch):
    """Start each test with no failed attempt from any address."""
    monkeypatch.setattr(security_state, "_failures", {})
    monkeypatch.setattr(security_state, "_blocked_until", {})


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    """Install a fake clock on the security state."""
    fake = FakeClock()
    monkeypatch.setattr(security_state, "clock", fake)
    return fake


@pytest.fixture
def password() -> str:
    """Give the isolated database a key file and return its password."""
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), security_state.current_key(), PASSWORD)
    security_state.lock()
    return PASSWORD


@pytest.fixture
def server_env(tmp_path, monkeypatch):
    """Server mode with a trusted proxy at 10.0.0.1."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", "")
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "10.0.0.1")


def behind_proxy(address: str, scheme: str = "https") -> TestClient:
    """A browser at address, reaching the server through the trusted proxy."""
    client = TestClient(app, client=("10.0.0.1", 5000), base_url=f"{scheme}://testserver")
    client.headers.update({"X-Forwarded-For": address, "X-Forwarded-Proto": scheme})
    return client


def unlock(client: TestClient, secret: str = PASSWORD):
    """POST /security/unlock."""
    return client.post("/security/unlock", json={"password": secret})


# ---- Sessions ----


def test_session_expires_alone_while_claude_keeps_the_application_unlocked(password, clock):
    """A browser left idle loses its session even when MCP calls keep the database open."""
    browser = TestClient(app)
    assert unlock(browser).status_code == 200
    for _ in range(4):
        clock.advance(5 * 60)
        security_state.touch()  # what an accepted MCP call does
    assert security_state.status() == "unlocked"
    assert browser.get("/accounts").status_code == 401


def test_activity_keeps_only_the_session_that_is_active(password, clock):
    """Two browsers: the one in use stays, the other expires after the idle delay."""
    used, idle = TestClient(app), TestClient(app)
    assert unlock(used).status_code == 200 and unlock(idle).status_code == 200
    for _ in range(4):
        clock.advance(5 * 60)
        assert used.post("/security/activity").status_code == 204
    assert used.get("/accounts").status_code == 200
    assert idle.get("/accounts").status_code == 401


def test_long_server_work_keeps_the_sessions(password, clock):
    """A Money import keeps the waiting browser logged in."""
    browser = TestClient(app)
    assert unlock(browser).status_code == 200
    for _ in range(4):
        clock.advance(5 * 60)
        security_state.keep_sessions_alive()
    assert browser.get("/accounts").status_code == 200


# ---- Attempts ----


def guess_from_everywhere(count: int) -> list[int]:
    """Send count wrong passwords, each from a new address; return the statuses."""
    return [unlock(behind_proxy(f"198.51.{i // 250}.{i % 250 + 1}"), "wrong password!!").status_code for i in range(count)]


def test_guesses_from_many_addresses_are_capped(server_env, password, clock):
    """Changing address does not buy unlimited guesses, and the wait asked is short."""
    statuses = guess_from_everywhere(state.GLOBAL_ATTEMPT_BURST)
    assert set(statuses) == {401}
    refused = unlock(behind_proxy("203.0.113.9"), "wrong password!!")
    assert refused.status_code == 429
    assert 0 < refused.json()["retry_after"] <= state.GLOBAL_ATTEMPT_REFILL_SECONDS
    clock.advance(state.GLOBAL_ATTEMPT_REFILL_SECONDS)
    assert unlock(behind_proxy("203.0.113.9")).status_code == 200


def test_owner_browser_is_not_locked_out_by_an_attack(server_env, password, clock):
    """A browser that already unlocked passes the global cap, from any address, with the right password."""
    owner = behind_proxy("192.0.2.1")
    assert unlock(owner).status_code == 200
    security_state.lock()
    guess_from_everywhere(state.GLOBAL_ATTEMPT_BURST + 3)
    owner.headers["X-Forwarded-For"] = "192.0.2.200"
    assert unlock(owner).status_code == 200


def test_forged_device_cookie_does_not_pass_the_cap(server_env, password, clock):
    """Only a cookie the server signed is believed."""
    guess_from_everywhere(state.GLOBAL_ATTEMPT_BURST)
    forger = behind_proxy("203.0.113.9")
    forger.cookies.set("nm_device", "aaaa.bbbb")
    assert unlock(forger).status_code == 429


def test_right_passwords_do_not_use_up_the_cap(server_env, password, clock):
    """Only failures spend the global budget."""
    for i in range(state.GLOBAL_ATTEMPT_BURST + 5):
        assert unlock(behind_proxy(f"192.0.2.{i + 1}")).status_code == 200


# ---- Headers and API docs ----


def test_scripts_are_limited_to_the_application(password):
    """The content policy forbids inline and foreign scripts."""
    policy = TestClient(app).get("/").headers["Content-Security-Policy"]
    assert "script-src 'self'" in policy and "unsafe" not in policy


def test_hsts_only_behind_the_proxy_over_https(server_env, password):
    """HSTS in server mode when the trusted proxy reports HTTPS, never otherwise."""
    assert behind_proxy("192.0.2.1").get("/").headers["Strict-Transport-Security"].startswith("max-age=")
    assert "Strict-Transport-Security" not in behind_proxy("192.0.2.1", "http").get("/").headers


def test_no_hsts_on_the_desktop(password):
    """The desktop application never sends HSTS, whatever the scheme."""
    response = TestClient(app, base_url="https://testserver").get("/")
    assert "Strict-Transport-Security" not in response.headers


def test_api_docs_are_absent_in_server_mode(server_env, password):
    """No Swagger page on a server: it would load scripts from a CDN."""
    browser = behind_proxy("192.0.2.1")
    assert unlock(browser).status_code == 200
    assert browser.get("/docs").status_code == 404
    assert browser.get("/redoc").status_code == 404


def test_api_docs_stay_on_the_desktop(password):
    """The desktop documentation page still works: it is the only page allowed outside scripts."""
    browser = TestClient(app)
    assert unlock(browser).status_code == 200
    response = browser.get("/docs")
    assert response.status_code == 200 and "swagger-ui" in response.text
    assert "script-src" not in response.headers["Content-Security-Policy"]


# ---- First-run uploads ----


@pytest.fixture
def empty_install():
    """No database: the state is setup."""
    security_state.lock()
    db_module.DB_PATH.unlink()


def send_export(client: TestClient):
    """Upload a few bytes to restore-export."""
    return client.post(
        "/security/restore-export", files={"file": ("e.zip", b"x" * 4096, "application/zip")}, data={"password": PASSWORD}
    )


def test_oversized_upload_is_refused(empty_install, monkeypatch):
    """A file above the limit is refused with a French message before it is read."""
    monkeypatch.setattr(guard, "MAX_UPLOAD_BYTES", 1024)
    response = send_export(TestClient(app))
    assert response.status_code == 413 and "trop volumineux" in response.json()["detail"]


def test_upload_without_length_is_refused(empty_install):
    """A body of unknown length cannot be bounded: it is refused."""
    response = TestClient(app).post(
        "/security/restore-export",
        content=iter([b"abc"]),
        headers={"Content-Type": "multipart/form-data; boundary=x"},
    )
    assert response.status_code == 411


def test_upload_is_refused_when_the_disk_is_too_full(empty_install, monkeypatch):
    """The free space is checked before the file is read."""
    monkeypatch.setattr(shutil, "disk_usage", lambda path: DiskUsage(100, 90, 10))
    response = send_export(TestClient(app))
    assert response.status_code == 507 and "disque" in response.json()["detail"]


# ---- Startup backup ----


def test_full_disk_does_not_stop_the_unlock(password, monkeypatch):
    """The application opens and says that the backup was not made; the next opening retries."""
    monkeypatch.setattr(security_state, "startup_backup_done", False)

    real_create_backup = state.create_backup

    def full_disk(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(state, "create_backup", full_disk)
    browser = TestClient(app)
    assert unlock(browser).status_code == 200
    assert "sauvegarde" in browser.get("/security/status").json()["backup_warning"]
    assert security_state.startup_backup_done is False
    monkeypatch.setattr(state, "create_backup", real_create_backup)
    security_state.lock()
    assert unlock(browser).status_code == 200
    assert "backup_warning" not in browser.get("/security/status").json()


# ---- A base from elsewhere never feeds the computer (C-247) ----


@pytest.mark.parametrize("route", ["restore-export", "import-existing"])
def test_installing_a_foreign_base_forgets_the_folder_marker(empty_install, monkeypatch, route):
    """The marker is gone before the file is installed, even when the upload is then refused."""
    forgotten = []
    monkeypatch.setattr(app_settings, "forget_migration_marker", forgotten.append)
    recovery = keys.format_recovery_key(b"k" * 32)
    data = {"password": PASSWORD, "recovery_key": recovery, "new_password": PASSWORD}
    TestClient(app).post(f"/security/{route}", files={"file": ("x", b"x" * 100)}, data=data)
    assert forgotten == [db_module.DATA_ROOT]
