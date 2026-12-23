"""Tests of the declared host names and the Secure session cookie in server mode."""

import pytest
from fastapi.testclient import TestClient

import backend.database as db_module
from backend.main import app
from backend.security import keys
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY

pytestmark = pytest.mark.real_security

PASSWORD = "correct horse battery"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
HOST = "money.exemple.fr"


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs so the unlock route stays fast."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def forget_throttle():
    """Clear the retry delay of the test client address after each test."""
    yield
    security_state.record_success("testclient")


@pytest.fixture
def server_env(tmp_path, monkeypatch):
    """Server mode with one declared host name and no trusted proxy (the proxy middleware stays neutral)."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")


@pytest.fixture
def client() -> TestClient:
    """A browser-like client over plain HTTP."""
    return TestClient(app)


def _provision() -> None:
    """Write the key file that wraps TEST_KEY under PASSWORD."""
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)


def test_declared_host_is_accepted_in_server_mode(server_env, client):
    """A Host header listed in NEWMONEY_ALLOWED_HOSTS passes the guard in server mode."""
    assert client.get("/security/status", headers={"Host": HOST}).status_code == 200


def test_undeclared_name_is_still_refused(server_env, client):
    """A name that is not declared is refused even in server mode."""
    r = client.get("/security/status", headers={"Host": "evil.example"})
    assert r.status_code == 400 and r.json()["detail"] == "Adresse non autorisée"


def test_declared_host_refused_outside_server_mode(client, monkeypatch):
    """Outside server mode the variable is ignored."""
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", HOST)
    assert client.get("/security/status", headers={"Host": HOST}).status_code == 400


def test_same_origin_post_passes_behind_proxy(server_env, client):
    """A POST whose Origin matches the declared Host is not foreign."""
    security_state.lock()  # already locked: nothing to protect, so no session is needed
    r = client.post("/security/lock", headers={"Host": HOST, "Origin": f"https://{HOST}"})
    assert r.status_code == 204


def test_session_cookie_is_secure_over_https(server_env):
    """Unlocking through an https URL sets a Secure cookie."""
    _provision()
    https_client = TestClient(app, base_url=f"https://{HOST}")
    r = https_client.post("/security/unlock", json={"password": PASSWORD})
    assert r.status_code == 200
    assert "Secure" in r.headers["set-cookie"]


def test_session_cookie_not_secure_over_http(client):
    """Over plain local HTTP the cookie is not Secure (unchanged behaviour)."""
    _provision()
    r = client.post("/security/unlock", json={"password": PASSWORD})
    assert r.status_code == 200
    assert "Secure" not in r.headers["set-cookie"]
