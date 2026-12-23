"""Tests for the route guard and the security routes: status, setup, unlock, lock."""

import re
import socket
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from sqlmodel import Session, SQLModel, create_engine

import backend.database as db_module
from backend.main import app
from backend.models import Setting
from backend.routers import security as security_router
from backend.security import guard, keys
from backend.security.guard import SecurityMiddleware
from backend.security.convert import list_plaintext_backups
from backend.security.sqlcipher import connect, is_plaintext_sqlite
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY

pytestmark = pytest.mark.real_security

PASSWORD = "correct horse battery"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
LOCKED_DETAIL = "NovaCompte est verrouillé"
EXPIRED_DETAIL = "Session expirée : déverrouillez NovaCompte"


class FakeClock:
    """Manually advanced clock, injected into the security state in place of time.monotonic."""

    def __init__(self) -> None:
        """Start at an arbitrary non-zero time."""
        self.now = 1000.0

    def __call__(self) -> float:
        """Return the current simulated time in seconds."""
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the simulated time forward."""
        self.now += seconds


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs so the routes (which run the real derivation) stay fast."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def forget_throttle():
    """Clear the retry delay of the test client address, which the process-wide state would carry to the next test."""
    yield
    security_state.record_success("testclient")


@pytest.fixture
def client() -> TestClient:
    """A browser-like client: it keeps the cookies it receives."""
    return TestClient(app)


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    """Install a fake clock on the security state, and count the idle delay again from its time.

    The isolated database was opened under the real clock, which starts near zero with the computer:
    on a machine started a few minutes ago, that deadline would fall inside the simulated time.
    """
    fake = FakeClock()
    monkeypatch.setattr(security_state, "clock", fake)
    security_state.touch()
    return fake


def provision_password() -> None:
    """Write the key file that wraps TEST_KEY under PASSWORD (the isolated database uses TEST_KEY)."""
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)


@pytest.fixture
def provisioned() -> None:
    """The isolated encrypted database now has a key file: it can be locked and unlocked."""
    provision_password()


@pytest.fixture
def empty_install() -> None:
    """Lock the state and remove the database: status becomes setup."""
    security_state.lock()
    db_module.DB_PATH.unlink()
    assert security_state.status() == "setup"


@pytest.fixture
def plain_install() -> None:
    """Replace the isolated database by a plaintext one holding a setting row: status becomes convert."""
    security_state.lock()
    db_module.DB_PATH.unlink()
    plain_engine = create_engine(f"sqlite:///{db_module.DB_PATH}")
    SQLModel.metadata.create_all(plain_engine)
    with Session(plain_engine) as session:
        session.add(Setting(key="demo", value="kept"))
        session.commit()
    plain_engine.dispose()
    assert security_state.status() == "convert"


def test_status_setup_then_setup_returns_recovery_key_once(client, empty_install):
    """The setup route creates an encrypted database, returns the recovery key once, then refuses."""
    assert client.get("/security/status").json() == {"status": "setup", "idle_minutes": None, "folder_count": 0}

    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 200
    body = response.json()
    assert body["plaintext_backups"] == []
    assert body["previous_keyfile"] is None
    db_key = keys.parse_recovery_key(body["recovery_key"])
    connect(db_module.DB_PATH, db_key).close()
    assert not is_plaintext_sqlite(db_module.DB_PATH)
    assert keys.read_db_key(keys.keyfile_path(db_module.DATA_DIR), PASSWORD) == db_key
    assert security_state.status() == "unlocked"
    cookie = next(c for c in response.headers.get_list("set-cookie") if c.startswith("nm_session=")).lower()
    assert "nm_session=" in cookie and "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert "max-age" not in cookie and "expires" not in cookie and "secure" not in cookie
    assert client.get("/accounts").status_code == 200
    assert body["recovery_key"] not in client.get("/security/status").text

    second = client.post("/security/setup", json={"password": PASSWORD})
    assert second.status_code == 409


def test_setup_converts_existing_plain_database(client, plain_install):
    """Converting keeps every row, encrypts the file and reports the pre-conversion plaintext backup."""
    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 200
    body = response.json()
    assert not is_plaintext_sqlite(db_module.DB_PATH)
    assert not db_module.DB_PATH.with_name("newmoney.db.enc").exists()
    assert body["previous_keyfile"] is None
    assert old_keyfiles() == []
    assert client.get("/settings/demo").json() == {"key": "demo", "value": "kept"}
    backups = list_plaintext_backups(db_module.BACKUPS_DIR)
    assert len(backups) == 1
    assert body["plaintext_backups"] == [backups[0].name]
    backup_connection = sqlite3.connect(backups[0])
    try:
        assert backup_connection.execute("SELECT value FROM settings WHERE key = 'demo'").fetchone() == ("kept",)
    finally:
        backup_connection.close()
    db_key = keys.parse_recovery_key(body["recovery_key"])
    connect(db_module.DB_PATH, db_key).close()


def test_data_route_is_423_when_locked_and_401_without_cookie(client, provisioned):
    """Unlocked without a cookie is 401, locked is 423, and a valid unlock opens the routes."""
    response = client.get("/accounts")
    assert response.status_code == 401
    assert response.json() == {"detail": EXPIRED_DETAIL}

    security_state.lock()
    response = client.get("/accounts")
    assert response.status_code == 423
    assert response.json() == {"detail": LOCKED_DETAIL}

    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    assert client.get("/accounts").status_code == 200


def test_free_paths_answer_while_locked(client, provisioned):
    """The page, the static files and /health need neither a session nor an unlocked state."""
    security_state.lock()

    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200
    assert client.get("/static/index.html").status_code == 200
    assert client.get("/security/status").json() == {"status": "locked", "idle_minutes": None, "folder_count": 0}


@pytest.mark.parametrize(
    "path, expected",
    [
        ("/", None),
        ("/static/js/api.js", None),
        ("/health", None),
        ("/security/status", None),
        ("/security/setup", None),
        ("/security/unlock", None),
        ("/security/recover", None),
        ("/security/import-existing", 409),  # a first-run upload, refused unread once configured
        ("/security/lock", None),
        ("/retour-banque", None),
        ("/retour-banquex", 401),
        ("/mcp/", 401),
        ("/MCP", 401),
        ("/accounts", 401),
        ("/settings/theme", 401),
        ("/security/password", 401),
        ("/security/plaintext-backups", 401),
        ("/staticx", 401),
    ],
)
def test_authorize_path_table(path, expected, provisioned):
    """authorize() names the refusal status per path when unlocked and no cookie is sent."""
    scope = {"type": "http", "path": path, "headers": []}

    refusal = guard.authorize(scope)

    assert (refusal.status if refusal else None) == expected


def test_authorize_mcp_without_a_token_names_the_no_token_message(provisioned):
    """Unlocked, no cookie, no token ever created: /mcp is refused 401 with the "Aucun jeton" message."""
    refusal = guard.authorize({"type": "http", "path": "/mcp", "headers": []})

    assert refusal == guard.Refusal(401, guard.MCP_NO_TOKEN_MESSAGE)
    assert refusal.detail == "Aucun jeton : créez-en un dans NovaCompte > Options > Assistants IA"


def test_second_client_needs_its_own_unlock(provisioned):
    """A second browser has no session until it unlocks, and doing so does not log out the first."""
    security_state.lock()
    client_a = TestClient(app)
    client_b = TestClient(app)
    assert client_a.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    assert client_a.get("/accounts").status_code == 200

    assert client_b.get("/accounts").status_code == 401
    assert client_b.post("/security/unlock", json={"password": PASSWORD}).status_code == 200

    assert client_b.get("/accounts").status_code == 200
    assert client_a.get("/accounts").status_code == 200


def test_wrong_password_401_then_429_with_retry_after(client, provisioned, clock):
    """A wrong password is 401, an immediate retry is 429 (even with the right password), then it recovers."""
    security_state.lock()

    first = client.post("/security/unlock", json={"password": "wrong password!"})
    assert first.status_code == 401
    assert first.json() == {"detail": "Mot de passe incorrect"}

    second = client.post("/security/unlock", json={"password": PASSWORD})
    assert second.status_code == 429
    body = second.json()
    assert body["retry_after"] >= 1
    assert body["detail"]
    assert security_state.status() == "locked"

    clock.advance(2)
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200


def test_setup_rejects_short_password(client, empty_install):
    """A password under 12 characters is refused with 422 and nothing is created."""
    response = client.post("/security/setup", json={"password": "short"})

    assert response.status_code == 422
    assert "12 caractères" in response.json()["detail"]
    assert security_state.status() == "setup"


def test_setup_in_setup_state_rolls_back_when_keyfile_cannot_be_written(client, empty_install, monkeypatch):
    """A failure after the empty database was created leaves a clean setup state to retry from."""

    def failing_write(*args, **kwargs):
        """Simulate a key file that cannot be written."""
        raise OSError("disk full")

    monkeypatch.setattr(keys, "write_keyfile", failing_write)

    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 500
    assert security_state.status() == "setup"
    assert not db_module.DB_PATH.exists()
    assert not keys.keyfile_path(db_module.DATA_DIR).exists()


@pytest.mark.parametrize("failing_step", ["write_keyfile", "_replace_database"])
def test_keyfile_write_failure_during_convert_returns_to_convert(client, plain_install, monkeypatch, failing_step):
    """A failure while committing the conversion leaves the plaintext database and no orphan key file."""
    from backend.routers import security as security_router

    def failing(*args, **kwargs):
        """Simulate the failing step."""
        raise OSError("simulated failure")

    target = keys if failing_step == "write_keyfile" else security_router
    monkeypatch.setattr(target, failing_step, failing)

    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 500
    assert security_state.status() == "convert"
    assert is_plaintext_sqlite(db_module.DB_PATH)
    assert not keys.keyfile_path(db_module.DATA_DIR).exists()
    assert not db_module.DB_PATH.with_name("newmoney.db.enc").exists()
    plain_connection = sqlite3.connect(db_module.DB_PATH)
    try:
        assert plain_connection.execute("SELECT value FROM settings WHERE key = 'demo'").fetchone() == ("kept",)
    finally:
        plain_connection.close()


def test_settings_route_refuses_security_keys(client, provisioned):
    """The generic settings route cannot read or write the security.* keys, other keys still work."""
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    with Session(db_module.engine) as session:
        session.add(Setting(key="security.mcp_token_hash", value="secret-hash"))
        session.commit()

    read = client.get("/settings/security.mcp_token_hash")
    write = client.put("/settings/security.idle_minutes", json={"value": "1"})
    assert read.status_code == 403
    assert "secret-hash" not in read.text
    assert write.status_code == 403
    with Session(db_module.engine) as session:
        assert session.get(Setting, "security.idle_minutes") is None

    assert client.put("/settings/theme", json={"value": "dark"}).status_code == 200
    assert client.get("/settings/theme").json() == {"key": "theme", "value": "dark"}


def test_status_reports_idle_minutes_only_with_a_valid_session(client, provisioned):
    """idle_minutes appears for a browser holding a session and for nobody else."""
    assert client.get("/security/status").json() == {"status": "unlocked", "idle_minutes": None, "folder_count": 0}

    security_state.lock()
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    assert client.get("/security/status").json() == {"status": "unlocked", "idle_minutes": 15, "folder_count": 0}


def test_portfolio_routes_are_423_when_locked(client, provisioned):
    """The portfolio routes are behind the same guard as the other data routes."""
    security_state.lock()
    assert client.get("/portfolio/accounts").status_code == 423
    assert client.put("/portfolio/prices", json={"date": "2026-09-30", "prices": {}}).status_code == 423


def test_lock_route_locks_and_ends_sessions(client, provisioned):
    """POST /security/lock answers 204, closes the database and invalidates the session."""
    security_state.lock()
    client.post("/security/unlock", json={"password": PASSWORD})

    response = client.post("/security/lock")

    assert response.status_code == 204
    assert security_state.status() == "locked"
    assert client.get("/accounts").status_code == 423
    client.post("/security/unlock", json={"password": PASSWORD})
    assert client.get("/accounts").status_code == 200


@pytest.mark.parametrize("state", ["database_missing", "keyfile_missing"])
def test_unlock_is_refused_when_not_locked_and_never_creates_a_database(client, provisioned, state):
    """Unlock answers 409 in the error states; in particular it does not create an empty database."""
    security_state.lock()
    if state == "database_missing":
        db_module.DB_PATH.unlink()
    else:
        keys.keyfile_path(db_module.DATA_DIR).unlink()
    assert security_state.status() == state

    response = client.post("/security/unlock", json={"password": PASSWORD})

    assert response.status_code == 409
    assert security_state.status() == state


def test_guard_does_not_extend_the_idle_deadline(client, provisioned, clock):
    """Only explicit activity extends the idle deadline: ordinary data requests must not."""
    security_state.lock()
    client.post("/security/unlock", json={"password": PASSWORD})

    clock.advance(10 * 60)
    assert client.get("/accounts").status_code == 200
    clock.advance(10 * 60)

    assert security_state.lock_if_idle() is True


def test_concurrent_unlocks_from_one_client_run_one_attempt(provisioned, monkeypatch):
    """A second unlock arriving while the first derives the key is answered 429, not run in parallel."""
    security_state.lock()
    first_started = threading.Event()
    release = threading.Event()
    real_read = keys.read_db_key
    calls = []

    def slow_read(path, password):
        """Block the first derivation until the test lets it go, and count the derivations."""
        calls.append(password)
        first_started.set()
        release.wait(timeout=10)
        return real_read(path, password)

    monkeypatch.setattr(keys, "read_db_key", slow_read)
    results = {}

    def first_attempt():
        """Send the first wrong password (it blocks inside slow_read)."""
        results["first"] = TestClient(app).post("/security/unlock", json={"password": "wrong password!"})

    thread = threading.Thread(target=first_attempt)
    thread.start()
    assert first_started.wait(timeout=10)

    second = TestClient(app).post("/security/unlock", json={"password": "another wrong one"})
    release.set()
    thread.join(timeout=10)

    assert second.status_code == 429
    assert second.json()["retry_after"] >= 1
    assert results["first"].status_code == 401
    assert len(calls) == 1


def test_attempt_slot_is_released_after_a_success(client, provisioned):
    """begin_attempt reserves the slot and end_attempt frees it: two sequential unlocks both pass."""
    security_state.lock()

    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200


OLD_PASSWORD = "an old stale password"
OLD_KEYFILE_PATTERN = re.compile(r"newmoney\.keys\.\d{8}_\d{6}\.json\.old")


def write_old_keyfile() -> tuple[bytes, bytes]:
    """Put a key file wrapping a fresh key under OLD_PASSWORD next to the database; return the key and the file bytes."""
    old_key = keys.generate_db_key()
    keyfile = keys.keyfile_path(db_module.DATA_DIR)
    keys.write_keyfile(keyfile, old_key, OLD_PASSWORD, kdf_params=FAST_KDF)
    return old_key, keyfile.read_bytes()


def old_keyfiles() -> list:
    """Return the key files set aside (*.json.old) in the data folder, sorted by name."""
    return sorted(db_module.DATA_DIR.glob("newmoney.keys.*.json.old"))


def test_keyfile_next_to_plain_database_is_kept_aside_by_the_conversion(client, plain_install):
    """A key file found next to a plaintext database is renamed to .old, never overwritten, and the answer names it."""
    old_key, old_content = write_old_keyfile()
    assert security_state.status() == "convert"

    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 200
    body = response.json()
    assert OLD_KEYFILE_PATTERN.fullmatch(body["previous_keyfile"])
    kept = db_module.DATA_DIR / body["previous_keyfile"]
    assert old_keyfiles() == [kept]
    assert kept.read_bytes() == old_content
    assert keys.read_db_key(kept, OLD_PASSWORD) == old_key
    db_key = keys.parse_recovery_key(body["recovery_key"])
    assert keys.read_db_key(keys.keyfile_path(db_module.DATA_DIR), PASSWORD) == db_key
    assert client.get("/settings/demo").json() == {"key": "demo", "value": "kept"}


@pytest.mark.parametrize("failing_step", ["write_keyfile", "_replace_database"])
def test_failed_conversion_keeps_the_old_keyfile_aside_and_recreates_nothing(client, plain_install, monkeypatch, failing_step):
    """When the conversion fails after the old key file was set aside, the .old stays and no key file is left."""
    old_key, old_content = write_old_keyfile()

    def failing(*args, **kwargs):
        """Simulate the failing step."""
        raise OSError("simulated failure")

    monkeypatch.setattr(keys if failing_step == "write_keyfile" else security_router, failing_step, failing)

    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 500
    assert security_state.status() == "convert"
    assert is_plaintext_sqlite(db_module.DB_PATH)
    assert not keys.keyfile_path(db_module.DATA_DIR).exists()
    assert not db_module.DB_PATH.with_name("newmoney.db.enc").exists()
    [kept] = old_keyfiles()
    assert kept.read_bytes() == old_content
    assert keys.read_db_key(kept, OLD_PASSWORD) == old_key


def test_conversion_failing_before_the_key_step_leaves_the_old_keyfile_in_place(client, plain_install, monkeypatch):
    """A failure while encrypting (before the key file step) leaves the old key file where it was, untouched."""
    _, old_content = write_old_keyfile()

    def failing_encrypt(*args, **kwargs):
        """Simulate an encryption failure."""
        raise OSError("simulated failure")

    monkeypatch.setattr(security_router, "encrypt_plain_database", failing_encrypt)

    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 500
    assert keys.keyfile_path(db_module.DATA_DIR).read_bytes() == old_content
    assert old_keyfiles() == []
    assert security_state.status() == "convert"


def test_convert_returns_recovery_key_when_the_encrypted_database_cannot_be_opened(client, plain_install, monkeypatch):
    """If opening fails after the replacement, the 500 body still hands over the only copy of the recovery key."""

    def failing_unlock(key):
        """Simulate an open failure."""
        raise RuntimeError("cannot open")

    monkeypatch.setattr(security_state, "unlock_with_key", failing_unlock)

    response = client.post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 500
    body = response.json()
    assert "clé de secours" in body["detail"]
    assert body["previous_keyfile"] is None
    db_key = keys.parse_recovery_key(body["recovery_key"])
    assert keys.read_db_key(keys.keyfile_path(db_module.DATA_DIR), PASSWORD) == db_key
    assert not is_plaintext_sqlite(db_module.DB_PATH)
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("path", ["/security/setup", "/security/lock", "/security/unlock"])
def test_foreign_origin_is_refused_on_free_post_routes(client, empty_install, path):
    """A POST whose Origin is another site is 403 and changes nothing; same-origin and no Origin pass."""
    foreign = client.post(path, json={"password": PASSWORD}, headers={"Origin": "http://evil.example"})
    null_origin = client.post(path, json={"password": PASSWORD}, headers={"Origin": "null"})

    assert foreign.status_code == 403
    assert null_origin.status_code == 403
    assert foreign.json() == {"detail": "Requête refusée : elle ne vient pas de NovaCompte"}
    assert security_state.status() == "setup"


def test_same_origin_and_missing_origin_pass_the_guard(client, empty_install):
    """The browser's own Origin (equal to Host) and a client without Origin are not refused."""
    same = client.post(
        "/security/lock", headers={"Origin": "http://testserver"}
    )
    none = client.post("/security/lock")

    assert same.status_code == 204
    assert none.status_code == 204


def test_foreign_origin_is_refused_on_authenticated_routes_too(client, provisioned):
    """Origin is checked before the session: a foreign PUT is 403 even with a valid session."""
    security_state.lock()
    client.post("/security/unlock", json={"password": PASSWORD})

    response = client.put("/settings/theme", json={"value": "dark"}, headers={"Origin": "http://evil.example"})

    assert response.status_code == 403
    assert client.get("/settings/theme", headers={"Origin": "http://evil.example"}).status_code == 200


async def _accepting_app(scope, receive, send):
    """Tiny ASGI app that accepts any websocket, standing in for a route behind the guard."""
    await receive()
    await send({"type": "websocket.accept"})


def test_websocket_is_refused_without_session(provisioned):
    """A websocket to a data path is closed by the guard (unlocked without cookie, and locked)."""
    guarded = TestClient(SecurityMiddleware(_accepting_app))

    with pytest.raises(WebSocketDisconnect) as unlocked_error:
        with guarded.websocket_connect("/live"):
            pass
    security_state.lock()
    with pytest.raises(WebSocketDisconnect):
        with guarded.websocket_connect("/live"):
            pass

    assert unlocked_error.value.code == 1008


def test_authorize_judges_websocket_scopes_and_ignores_lifespan(provisioned):
    """authorize applies the http rules to websocket scopes and leaves lifespan alone."""
    refusal = guard.authorize({"type": "websocket", "path": "/live", "headers": []})

    assert refusal.status == 401
    assert guard.authorize({"type": "lifespan"}) is None


BAD_HOST_DETAIL = "Adresse non autorisée"
LOCAL_SETUP_DETAIL = "La création du mot de passe se fait depuis l'ordinateur qui fait tourner NovaCompte"


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "localhost:8000",
        "LOCALHOST:8000",
        "127.0.0.1",
        "127.0.0.1:8000",
        "[::1]",
        "[::1]:8000",
        "192.168.1.20:8000",
        "10.0.0.5",
        "[fe80::1]:8000",
        socket.gethostname(),
        socket.gethostname().upper() + ":8000",
        socket.gethostname().lower() + ":8000",
    ],
)
def test_authorize_accepts_local_names_ip_literals_and_the_machine_name(host, provisioned):
    """The Host header may be localhost, an IP literal or this computer's name, with or without a port."""
    scope = {"type": "http", "path": "/", "headers": [(b"host", host.encode())]}

    assert guard.authorize(scope) is None


@pytest.mark.parametrize(
    "host",
    ["evil.example", "attacker.example:8000", "localhost.evil.example", "localhost:abc", "[::1", "127.0.0.1:", "a@localhost"],
)
def test_authorize_refuses_any_other_host(host, provisioned):
    """A DNS rebinding name (or a malformed Host) is refused with 400, even on the free paths."""
    for path in ("/", "/security/setup", "/accounts"):
        scope = {"type": "http", "path": path, "headers": [(b"host", host.encode())]}

        assert guard.authorize(scope) == guard.Refusal(400, BAD_HOST_DETAIL), path


def test_rebinding_host_is_refused_end_to_end_and_mcp_keeps_its_own_check(client, empty_install):
    """A page served under a foreign name gets 400 on every route; /mcp is left to the SDK's Host check."""
    page = client.get("/", headers={"Host": "rebind.example:8000"})
    setup = client.post("/security/setup", json={"password": PASSWORD}, headers={"Host": "rebind.example:8000"})

    assert page.status_code == 400
    assert page.json() == {"detail": BAD_HOST_DETAIL}
    assert setup.status_code == 400
    assert security_state.status() == "setup"
    assert guard.authorize({"type": "http", "path": "/mcp", "headers": [(b"host", b"rebind.example")]}) != guard.Refusal(
        400, BAD_HOST_DETAIL
    )


def from_address(asgi_app, address: str):
    """Wrap asgi_app so every request seems to come from address (TestClient always says "testclient")."""

    async def wrapped(scope, receive, send):
        """Replace the client address of the scope, then call the wrapped application."""
        if scope["type"] in ("http", "websocket"):
            scope = {**scope, "client": (address, 50000)}
        await asgi_app(scope, receive, send)

    return wrapped


@pytest.mark.parametrize("address", ["192.168.1.20", "10.0.0.5", "fe80::1"])
def test_setup_from_another_device_is_refused(empty_install, address):
    """Only the computer running NovaCompte may create the password: a LAN client gets 403 and nothing is created."""
    response = TestClient(from_address(app, address)).post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 403
    assert response.json() == {"detail": LOCAL_SETUP_DETAIL}
    assert security_state.status() == "setup"
    assert not keys.keyfile_path(db_module.DATA_DIR).exists()


@pytest.mark.parametrize("address", ["127.0.0.1", "127.1.2.3", "::1", "::ffff:127.0.0.1"])
def test_setup_from_the_computer_itself_is_accepted(empty_install, address):
    """A loopback client (IPv4, IPv6 or IPv4-mapped) creates the password."""
    response = TestClient(from_address(app, address)).post("/security/setup", json={"password": PASSWORD})

    assert response.status_code == 200
    assert security_state.status() == "unlocked"


def test_import_existing_from_another_device_is_refused(provisioned):
    """The adoption of an existing database is refused from a LAN client too, before anything is written."""
    content = start_import_install()

    response = import_request(TestClient(from_address(app, "192.168.1.20")), content)

    assert response.status_code == 403
    assert response.json() == {"detail": LOCAL_SETUP_DETAIL}
    assert security_state.status() == "setup"
    assert not db_module.DB_PATH.exists()
    assert not db_module.DB_PATH.with_name(IMPORT_NAME).exists()


def test_import_existing_from_the_computer_itself_is_accepted(provisioned):
    """From a loopback client the import works as usual."""
    content = start_import_install()

    response = import_request(TestClient(from_address(app, "127.0.0.1")), content)

    assert response.status_code == 200
    assert security_state.status() == "unlocked"


@pytest.mark.parametrize(
    "host, expected",
    [
        ("127.0.0.1", True),
        ("127.255.0.1", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("192.168.1.20", False),
        ("::ffff:192.168.1.20", False),
        ("0.0.0.0", False),
        ("localhost", False),
        ("testclient", False),
        ("", False),
        (None, False),
    ],
)
def test_is_loopback_address(host, expected):
    """Only loopback IP literals count; names (even localhost or the test client's) never do in production code."""
    assert guard.is_loopback_address(host) is expected


RECOVERY_KEY = keys.format_recovery_key(TEST_KEY)
NEW_PASSWORD = "another long password"
IMPORT_NAME = "newmoney.db.import"


def keyfile_key(password: str) -> bytes:
    """Unwrap the database key from the key file with password."""
    return keys.read_db_key(keys.keyfile_path(db_module.DATA_DIR), password)


def mistype(recovery_key: str) -> str:
    """Return recovery_key with its last character changed, so its checksum fails."""
    return recovery_key[:-1] + ("A" if recovery_key[-1] != "A" else "B")


def make_plaintext_backup(name: str) -> None:
    """Create a plaintext SQLite file called name in the backups folder."""
    db_module.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_module.BACKUPS_DIR / name)
    try:
        connection.execute("CREATE TABLE settings (key TEXT, value TEXT)")
        connection.commit()
    finally:
        connection.close()


def start_import_install() -> bytes:
    """Return the bytes of the encrypted database holding a "demo" setting, then empty the install (state setup)."""
    with Session(db_module.engine) as session:
        session.add(Setting(key="demo", value="imported"))
        session.commit()
    security_state.lock()
    content = db_module.DB_PATH.read_bytes()
    db_module.DB_PATH.unlink()
    keys.keyfile_path(db_module.DATA_DIR).unlink(missing_ok=True)
    assert security_state.status() == "setup"
    return content


def import_request(client: TestClient, content: bytes, recovery_key: str = RECOVERY_KEY, password: str = NEW_PASSWORD):
    """Post an existing database file to the import route."""
    return client.post(
        "/security/import-existing",
        files={"file": ("newmoney.db", content)},
        data={"recovery_key": recovery_key, "new_password": password},
    )


def test_recover_with_recovery_key_sets_new_password(client, provisioned, clock):
    """The recovery key (any case, spaces, no dashes) opens the base, sets a new password and logs in."""
    security_state.lock()
    sloppy_key = RECOVERY_KEY.replace("-", " ").lower()

    response = client.post("/security/recover", json={"recovery_key": sloppy_key, "new_password": NEW_PASSWORD})

    assert response.status_code == 200
    assert response.json() == {"status": "unlocked"}
    assert "nm_session=" in response.headers["set-cookie"]
    assert client.get("/accounts").status_code == 200
    assert keyfile_key(NEW_PASSWORD) == TEST_KEY
    security_state.lock()
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 401
    clock.advance(2)
    assert client.post("/security/unlock", json={"password": NEW_PASSWORD}).status_code == 200


def test_recover_without_keyfile(client, provisioned):
    """With the key file gone (keyfile_missing), the recovery key opens the base and recreates the file."""
    security_state.lock()
    keys.keyfile_path(db_module.DATA_DIR).unlink()
    assert security_state.status() == "keyfile_missing"

    response = client.post("/security/recover", json={"recovery_key": RECOVERY_KEY, "new_password": NEW_PASSWORD})

    assert response.status_code == 200
    assert security_state.status() == "unlocked"
    assert keyfile_key(NEW_PASSWORD) == TEST_KEY
    assert client.get("/accounts").status_code == 200


def test_recover_with_mistyped_key_is_400_not_401(client, provisioned):
    """A key failing its checksum is "invalide" (400) before any attempt is counted, so a retry is not delayed."""
    security_state.lock()

    response = client.post(
        "/security/recover", json={"recovery_key": mistype(RECOVERY_KEY), "new_password": NEW_PASSWORD}
    )

    assert response.status_code == 400
    assert "Clé de secours invalide" in response.json()["detail"]
    assert security_state.status() == "locked"
    assert keyfile_key(PASSWORD) == TEST_KEY
    retry = client.post("/security/recover", json={"recovery_key": RECOVERY_KEY, "new_password": NEW_PASSWORD})
    assert retry.status_code == 200


def test_recover_with_a_key_that_does_not_open_the_base_is_401_then_throttled(client, provisioned):
    """A well-formed but wrong key is a refused guess: 401, then 429, and the key file is untouched."""
    security_state.lock()
    other_key = keys.format_recovery_key(keys.generate_db_key())

    first = client.post("/security/recover", json={"recovery_key": other_key, "new_password": NEW_PASSWORD})
    second = client.post("/security/recover", json={"recovery_key": RECOVERY_KEY, "new_password": NEW_PASSWORD})

    assert first.status_code == 401
    assert second.status_code == 429
    assert security_state.status() == "locked"
    assert keyfile_key(PASSWORD) == TEST_KEY


def test_recover_refuses_short_password_and_unlocked_state(client, provisioned):
    """Recovery is 409 while unlocked and 422 for a short new password; neither touches the key file."""
    unlocked = client.post("/security/recover", json={"recovery_key": RECOVERY_KEY, "new_password": NEW_PASSWORD})
    security_state.lock()
    short = client.post("/security/recover", json={"recovery_key": RECOVERY_KEY, "new_password": "short"})

    assert unlocked.status_code == 409
    assert short.status_code == 422
    assert keyfile_key(PASSWORD) == TEST_KEY


def test_change_password_then_old_backup_still_restores(client, provisioned, clock):
    """Changing the password rewrites only the key file: a backup made before it restores, new password unlocks."""
    from backend.services.backup import create_backup

    client.post("/security/unlock", json={"password": PASSWORD})
    backup = create_backup(db_module.DB_PATH, db_module.BACKUPS_DIR)

    response = client.post("/security/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})

    assert response.status_code == 204
    assert keyfile_key(NEW_PASSWORD) == TEST_KEY
    restored = client.post(f"/backups/{backup.name}/restore")
    assert restored.status_code == 200
    security_state.lock()
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 401
    clock.advance(2)
    assert client.post("/security/unlock", json={"password": NEW_PASSWORD}).status_code == 200
    assert client.get("/accounts").status_code == 200


def test_change_password_refuses_wrong_current_short_new_and_no_session(client, provisioned):
    """A wrong current password is 401 then throttled, a short new one 422, no session 401; the key file stays."""
    client.post("/security/unlock", json={"password": PASSWORD})

    short = client.post("/security/password", json={"current_password": PASSWORD, "new_password": "short"})
    wrong = client.post(
        "/security/password", json={"current_password": "not the password", "new_password": NEW_PASSWORD}
    )
    throttled = client.post("/security/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    anonymous = TestClient(app).post(
        "/security/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )

    assert short.status_code == 422
    assert wrong.status_code == 401
    assert wrong.json()["detail"] == security_router.WRONG_CURRENT_PASSWORD_MESSAGE == "Mot de passe actuel incorrect"
    assert throttled.status_code == 429
    assert anonymous.status_code == 401
    assert keyfile_key(PASSWORD) == TEST_KEY


def test_idle_minutes_bounds(client, provisioned):
    """4 and 121 are 422, 30 is saved, applied at once, shown by status and kept across a lock."""
    client.post("/security/unlock", json={"password": PASSWORD})

    assert client.put("/security/settings", json={"idle_minutes": 4}).status_code == 422
    assert client.put("/security/settings", json={"idle_minutes": 121}).status_code == 422
    response = client.put("/security/settings", json={"idle_minutes": 30})

    assert response.status_code == 200
    assert response.json() == {"idle_minutes": 30}
    assert client.get("/security/status").json() == {"status": "unlocked", "idle_minutes": 30, "folder_count": 0}
    security_state.lock()
    client.post("/security/unlock", json={"password": PASSWORD})
    assert client.get("/security/status").json()["idle_minutes"] == 30


def test_activity_pushes_the_idle_deadline(client, provisioned, clock):
    """POST /security/activity answers 204 and restarts the countdown."""
    client.post("/security/unlock", json={"password": PASSWORD})

    clock.advance(10 * 60)
    assert client.post("/security/activity").status_code == 204
    clock.advance(10 * 60)
    assert security_state.lock_if_idle() is False
    clock.advance(6 * 60)
    assert security_state.lock_if_idle() is True


def test_activity_and_settings_need_a_session(provisioned):
    """An unlocked application refuses the activity signal and the settings of a browser without a session."""
    anonymous = TestClient(app)

    assert anonymous.post("/security/activity").status_code == 401
    assert anonymous.put("/security/settings", json={"idle_minutes": 30}).status_code == 401
    assert anonymous.post("/security/purge-plaintext-backups", json={"filenames": []}).status_code == 401


@pytest.mark.parametrize(
    "forged",
    [
        "../data/newmoney.db",
        "..\\data\\newmoney.db",
        "sub/newmoney_a.db",
        "newmoney.db",
        "other_20240101.db",
        "newmoney_20240101.txt",
        "newmoney_missing.db",
        "newmoney_encrypted.db",
    ],
)
def test_purge_refuses_forged_or_encrypted_names(client, provisioned, forged):
    """A forged, foreign, missing or already encrypted name refuses the whole request and deletes nothing."""
    client.post("/security/unlock", json={"password": PASSWORD})
    make_plaintext_backup("newmoney_20240101_000000_000001.db")
    (db_module.BACKUPS_DIR / "newmoney_encrypted.db").write_bytes(db_module.DB_PATH.read_bytes())
    (db_module.BACKUPS_DIR / "other_20240101.db").write_bytes(b"SQLite format 3\x00" + bytes(100))
    before = sorted(path.name for path in db_module.BACKUPS_DIR.iterdir())

    response = client.post(
        "/security/purge-plaintext-backups", json={"filenames": ["newmoney_20240101_000000_000001.db", forged]}
    )

    assert response.status_code == 400
    assert sorted(path.name for path in db_module.BACKUPS_DIR.iterdir()) == before
    assert db_module.DB_PATH.exists()


def test_purge_deletes_only_listed_plaintext_backups(client, provisioned):
    """Listed plaintext backups are deleted (once); unlisted plaintext ones and encrypted ones stay."""
    from backend.services.backup import create_backup

    client.post("/security/unlock", json={"password": PASSWORD})
    make_plaintext_backup("newmoney_20240101_000000_000001.db")
    make_plaintext_backup("newmoney_20240102_000000_000001.db")
    encrypted = create_backup(db_module.DB_PATH, db_module.BACKUPS_DIR)

    response = client.post(
        "/security/purge-plaintext-backups",
        json={"filenames": ["newmoney_20240101_000000_000001.db", "newmoney_20240101_000000_000001.db"]},
    )

    assert response.status_code == 200
    assert response.json() == {"deleted": ["newmoney_20240101_000000_000001.db"]}
    assert [path.name for path in list_plaintext_backups(db_module.BACKUPS_DIR)] == [
        "newmoney_20240102_000000_000001.db"
    ]
    assert encrypted.exists()
    assert client.post("/security/purge-plaintext-backups", json={"filenames": []}).json() == {"deleted": []}


def test_plaintext_backups_lists_only_plaintext_copies_and_needs_a_session(client, provisioned):
    """The list gives the plaintext newmoney_*.db copies, sorted; encrypted and foreign files stay out."""
    from backend.services.backup import create_backup

    assert TestClient(app).get("/security/plaintext-backups").status_code == 401
    client.post("/security/unlock", json={"password": PASSWORD})
    assert client.get("/security/plaintext-backups").json() == {"filenames": []}

    make_plaintext_backup("newmoney_20240102_000000_000001.db")
    make_plaintext_backup("newmoney_20240101_000000_000001.db")
    make_plaintext_backup("other_20240101.db")
    create_backup(db_module.DB_PATH, db_module.BACKUPS_DIR)

    response = client.get("/security/plaintext-backups")

    assert response.status_code == 200
    assert response.json() == {
        "filenames": ["newmoney_20240101_000000_000001.db", "newmoney_20240102_000000_000001.db"]
    }


def test_import_existing_only_in_setup_state(client, provisioned):
    """An already configured application refuses the import (409) and keeps its database and key file."""
    content = db_module.DB_PATH.read_bytes()

    response = import_request(client, content)

    assert response.status_code == 409
    assert keyfile_key(PASSWORD) == TEST_KEY
    assert not db_module.DB_PATH.with_name(IMPORT_NAME).exists()


def test_import_existing_opens_with_recovery_key(client, provisioned):
    """An encrypted base plus its recovery key becomes the database, protected by the new password."""
    content = start_import_install()

    response = import_request(client, content)

    assert response.status_code == 200
    assert response.json() == {"status": "unlocked"}
    assert "nm_session=" in response.headers["set-cookie"]
    assert security_state.status() == "unlocked"
    assert keyfile_key(NEW_PASSWORD) == TEST_KEY
    assert client.get("/settings/demo").json() == {"key": "demo", "value": "imported"}
    assert not db_module.DB_PATH.with_name(IMPORT_NAME).exists()


@pytest.mark.parametrize("problem", ["wrong_key", "mistyped_key", "short_password", "garbage", "plaintext"])
def test_import_existing_failures_leave_the_setup_state(client, provisioned, problem):
    """A wrong key, bad key, short password, garbage or plaintext file is refused and leaves nothing behind."""
    content = start_import_install()
    key, password, expected = RECOVERY_KEY, NEW_PASSWORD, 400
    if problem == "wrong_key":
        key = keys.format_recovery_key(keys.generate_db_key())
    elif problem == "mistyped_key":
        key = mistype(RECOVERY_KEY)
    elif problem == "short_password":
        password, expected = "short", 422
    elif problem == "garbage":
        content = b"this is not a database" * 100
    else:
        content = b"SQLite format 3\x00" + bytes(1000)

    response = import_request(client, content, key, password)

    assert response.status_code == expected
    assert security_state.status() == "setup"
    assert not db_module.DB_PATH.exists()
    assert not keys.keyfile_path(db_module.DATA_DIR).exists()
    assert not db_module.DB_PATH.with_name(IMPORT_NAME).exists()
    if problem == "plaintext":
        assert "dossier" in response.json()["detail"]


def test_bank_return_page_answers_while_locked_and_holds_no_data(client, provisioned):
    """The bank sends the browser back without the session cookie (SameSite=Strict): the
    page must load anyway, and it carries nothing but the script that hands the address to NovaCompte."""
    security_state.lock()

    response = client.get("/retour-banque?code=abc&state=xyz")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert '<meta name="referrer" content="no-referrer">' in response.text
    assert '<script src="/static/js/retour-banque.js"></script>' in response.text
    assert "abc" not in response.text and "xyz" not in response.text
