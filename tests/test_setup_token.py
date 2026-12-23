"""Tests of the one-time setup token that guards the first-run routes in server mode."""

import logging

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, create_engine

import backend.database as db_module
from backend.main import app
from backend.routers.security import SERVER_CONVERT_MESSAGE
from backend.security import keys, setup_token
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY

pytestmark = pytest.mark.real_security

PASSWORD = "correct horse battery"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
HOST = "money.exemple.fr"


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs so the setup route stays fast."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def fresh_token_state():
    """Keep the in-memory token and the retry delay from leaking between tests."""
    setup_token.clear()
    yield
    setup_token.clear()
    security_state.record_success("testclient")


@pytest.fixture
def server_env(tmp_path, monkeypatch):
    """Server mode with one declared host name and no trusted proxy."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")


@pytest.fixture
def server_env_setup(server_env):
    """Server mode over an empty data folder: no database, no key file, state "setup"."""
    security_state.lock()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink(missing_ok=True)
    assert security_state.status() == "setup"


@pytest.fixture
def client() -> TestClient:
    """A browser-like client addressing the declared host name."""
    return TestClient(app, headers={"Host": HOST})


def test_setup_refused_without_token_in_server_mode(server_env_setup, client):
    """Without a token the setup is refused with the explanatory message."""
    r = client.post("/security/setup", json={"password": PASSWORD})
    assert r.status_code == 403
    assert r.json()["detail"].startswith("Jeton d'installation absent ou faux")


def test_setup_refused_with_wrong_token(server_env_setup, client):
    """A wrong token is refused even when another one is issued."""
    setup_token.issue()
    r = client.post("/security/setup", json={"password": PASSWORD}, headers={"X-Setup-Token": "faux"})
    assert r.status_code == 403
    assert security_state.status() == "setup"


def test_setup_accepted_with_token(server_env_setup, client):
    """The issued token lets the setup through."""
    token = setup_token.issue()
    r = client.post("/security/setup", json={"password": PASSWORD}, headers={"X-Setup-Token": token})
    assert r.status_code == 200
    assert security_state.status() == "unlocked"


def test_setup_token_dies_once_configured(server_env_setup, client):
    """A successful setup clears the token."""
    token = setup_token.issue()
    client.post("/security/setup", json={"password": PASSWORD}, headers={"X-Setup-Token": token})
    assert setup_token.is_valid(token) is False


def test_failed_setup_keeps_the_token(server_env_setup, client):
    """A rejected password (422) does not burn the token."""
    token = setup_token.issue()
    r = client.post("/security/setup", json={"password": "court"}, headers={"X-Setup-Token": token})
    assert r.status_code == 422
    assert setup_token.is_valid(token) is True


def test_import_existing_requires_token(server_env_setup, client):
    """import-existing is guarded by the token too (checked before the recovery key or the file is used)."""
    r = client.post(
        "/security/import-existing",
        files={"file": ("m.db", b"x")},
        data={"recovery_key": "x", "new_password": PASSWORD},
    )
    assert r.status_code == 403


def test_restore_export_requires_token(server_env_setup, client):
    """restore-export is refused without the token and reaches the archive check with it."""
    files = {"file": ("e.zip", b"pas une archive")}
    assert client.post("/security/restore-export", files=files, data={"password": PASSWORD}).status_code == 403
    token = setup_token.issue()
    r = client.post(
        "/security/restore-export", files=files, data={"password": PASSWORD}, headers={"X-Setup-Token": token}
    )
    assert r.status_code == 400
    assert setup_token.is_valid(token) is True


def test_status_says_token_required(server_env_setup, client):
    """The status tells the page that the token field must be shown."""
    assert client.get("/security/status").json()["setup_token_required"] is True


def test_status_has_no_token_field_in_server_mode_once_configured(server_env, client):
    """The field is only sent in the setup state."""
    assert "setup_token_required" not in client.get("/security/status").json()


def test_status_has_no_token_field_outside_server_mode(monkeypatch):
    """The desktop application never sees the field."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    security_state.lock()
    db_module.DB_PATH.unlink()
    plain = TestClient(app)
    body = plain.get("/security/status").json()
    assert body["status"] == "setup" and "setup_token_required" not in body


def test_desktop_setup_still_uses_the_loopback_rule(monkeypatch):
    """Outside server mode no token is needed from a local client."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    security_state.lock()
    db_module.DB_PATH.unlink()
    r = TestClient(app).post("/security/setup", json={"password": PASSWORD})
    assert r.status_code == 200


def test_is_valid_rejects_missing_values():
    """None and the empty string are never valid, even with a token issued."""
    setup_token.issue()
    assert setup_token.is_valid(None) is False
    assert setup_token.is_valid("") is False


def test_issue_logs_the_token(caplog):
    """The token is shown in the server log (the operator reads it there)."""
    with caplog.at_level(logging.WARNING):
        token = setup_token.issue()
    assert f"Jeton d'installation NovaCompte : {token}" in caplog.text


def test_lifespan_issues_token_only_in_setup_state(server_env_setup):
    """Starting in server mode in the setup state issues a token."""
    with TestClient(app, headers={"Host": HOST}):
        pass
    # the token was issued during startup: nothing presented can match it by chance, so check via issue replacement
    assert setup_token._token is not None


def test_lifespan_issues_no_token_when_configured(server_env):
    """A configured server (state unlocked or locked) issues no token."""
    assert security_state.status() != "setup"
    with TestClient(app, headers={"Host": HOST}):
        pass
    assert setup_token._token is None


def test_lifespan_issues_no_token_outside_server_mode(monkeypatch):
    """The desktop application never issues a token, even in the setup state."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    security_state.lock()
    db_module.DB_PATH.unlink()
    with TestClient(app, headers={"Host": HOST}):
        pass
    assert setup_token._token is None


def test_import_existing_with_token_succeeds_and_clears_it(server_env, client):
    """A successful import-existing with the token opens a session and burns the token."""
    security_state.lock()
    content = db_module.DB_PATH.read_bytes()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink(missing_ok=True)
    assert security_state.status() == "setup"
    token = setup_token.issue()
    r = client.post(
        "/security/import-existing",
        files={"file": ("newmoney.db", content)},
        data={"recovery_key": keys.format_recovery_key(TEST_KEY), "new_password": PASSWORD},
        headers={"X-Setup-Token": token},
    )
    assert r.status_code == 200
    assert "nm_session=" in r.headers["set-cookie"]
    assert security_state.status() == "unlocked"
    assert setup_token.is_valid(token) is False


def test_convert_is_refused_in_server_mode_with_the_way_out(server_env, client):
    """A plaintext database cannot be converted on a server: 409 with the Windows route, nothing changed."""
    security_state.lock()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink(missing_ok=True)
    plain_engine = create_engine(f"sqlite:///{db_module.DB_PATH}")
    SQLModel.metadata.create_all(plain_engine)
    plain_engine.dispose()
    assert security_state.status() == "convert"
    status = client.get("/security/status").json()
    assert status["server_mode"] is True and "setup_token_required" not in status
    r = client.post("/security/setup", json={"password": PASSWORD})
    assert r.status_code == 409
    assert r.json()["detail"] == SERVER_CONVERT_MESSAGE
    assert "application Windows" in SERVER_CONVERT_MESSAGE and "export complet" in SERVER_CONVERT_MESSAGE
    assert security_state.status() == "convert"
