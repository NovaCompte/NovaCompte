"""End-to-end tests of the server mode through the whole application, as Nginx Proxy Manager calls it.

TestClient cannot choose its peer address (starlette 0.38 has no client= argument), so a thin
ASGI wrapper sets scope["client"] before the real application: every middleware (trusted
proxy, route guard) and route then runs as in production.
"""

import pytest
from fastapi.testclient import TestClient

import backend.database as db_module
from backend.main import app
from backend.security import keys, setup_token
from backend.security.proxy import PROXY_ONLY_MESSAGE
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY

pytestmark = pytest.mark.real_security

PASSWORD = "correct horse battery"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
HOST = "money.exemple.fr"
PROXY = "192.168.1.10"
BROWSER = "192.168.0.50"
NPM_HEADERS = {"Host": HOST, "X-Forwarded-For": f"127.0.0.1, {BROWSER}", "X-Forwarded-Proto": "https"}
"""What the proxy sends: a forged leftmost entry from the browser, then the browser's real address."""


def from_peer(peer: str):
    """Return an ASGI app that runs the real application as if the TCP peer were peer."""

    async def wrapped(scope, receive, send):
        """Set the peer address on http and websocket scopes, then call the application."""
        if scope["type"] in ("http", "websocket"):
            scope = {**scope, "client": (peer, 5000)}
        await app(scope, receive, send)

    return wrapped


@pytest.fixture(autouse=True)
def server_env(tmp_path, monkeypatch):
    """Server mode behind one trusted proxy, fast key derivation, clean token and retry state."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", PROXY)
    setup_token.clear()
    yield
    setup_token.clear()
    security_state.record_success(BROWSER)


def test_unlock_through_the_proxy_sets_a_secure_cookie():
    """A password sent through the proxy over HTTPS gets a Secure, HttpOnly, SameSite=Strict session cookie."""
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)
    security_state.lock()
    client = TestClient(from_peer(PROXY), base_url=f"http://{HOST}")
    r = client.post(
        "/security/unlock", json={"password": PASSWORD}, headers={**NPM_HEADERS, "Origin": f"https://{HOST}"}
    )
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "nm_session=" in cookie
    assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
    assert security_state.status() == "unlocked"


def test_direct_lan_peer_with_forged_forwarded_for_is_refused():
    """A LAN device that calls the server directly is refused, even when it claims to be the proxy."""
    client = TestClient(from_peer(BROWSER), base_url=f"http://{HOST}")
    r = client.get("/security/status", headers={"Host": HOST, "X-Forwarded-For": PROXY})
    assert r.status_code == 403
    assert r.json()["detail"] == PROXY_ONLY_MESSAGE


def test_first_run_status_through_the_proxy_asks_for_the_token():
    """On an empty data folder the status read through the proxy asks for the setup token."""
    security_state.lock()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink(missing_ok=True)
    client = TestClient(from_peer(PROXY), base_url=f"http://{HOST}")
    body = client.get("/security/status", headers=NPM_HEADERS).json()
    assert body["status"] == "setup"
    assert body["setup_token_required"] is True and body["server_mode"] is True
