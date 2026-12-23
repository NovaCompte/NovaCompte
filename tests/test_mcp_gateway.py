import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import backend.database as db_module
from backend import app_settings
from backend.main import app
from backend.models import Setting
from backend.security import keys
from backend.security.guard import SESSION_COOKIE
from backend.security.mcp_token import read_token_hashes
from backend.security.state import security_state
from tests.security_helpers import TEST_KEY

DISABLED_MESSAGE = "Accès MCP désactivé : activez-le dans NovaCompte > Options > Assistants IA"
NOT_RUNNING_MESSAGE = "Serveur MCP non démarré : redémarrez NovaCompte"

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}

INITIALIZE_REQUEST = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}


@pytest.fixture
def client():
    # conftest.py already points backend.database.engine at a temporary SQLite file.
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        yield test_client


def set_mcp_enabled(client: TestClient, value: str) -> None:
    response = client.put("/settings/mcp_enabled", json={"value": value})
    assert response.status_code == 200


def post_initialize(client: TestClient, headers: dict[str, str] | None = None):
    return client.post(
        "/mcp",
        json=INITIALIZE_REQUEST,
        headers={**MCP_HEADERS, **(headers or {})},
        follow_redirects=False,
    )


def test_mcp_disabled_by_default_returns_503_with_message(client):
    response = post_initialize(client)

    assert response.status_code == 503
    assert response.json() == {"detail": DISABLED_MESSAGE}


def test_mcp_enabled_initialize_succeeds(client):
    set_mcp_enabled(client, "true")

    response = post_initialize(client)

    assert response.status_code == 200
    assert '"serverInfo"' in response.text
    assert "NovaCompte" in response.text


@pytest.mark.parametrize("method", ["GET", "DELETE", "OPTIONS"])
def test_mcp_disabled_returns_503_for_every_method(client, method):
    response = client.request(method, "/mcp", headers=MCP_HEADERS, follow_redirects=False)

    assert response.status_code == 503
    assert response.json() == {"detail": DISABLED_MESSAGE}


def test_toggle_off_then_on_is_immediate(client):
    set_mcp_enabled(client, "true")
    assert post_initialize(client).status_code == 200

    set_mcp_enabled(client, "false")
    disabled = post_initialize(client)
    assert disabled.status_code == 503
    assert disabled.json() == {"detail": DISABLED_MESSAGE}

    set_mcp_enabled(client, "true")
    assert post_initialize(client).status_code == 200


def test_foreign_host_header_rejected(client):
    set_mcp_enabled(client, "true")

    response = post_initialize(client, headers={"Host": "evil.example"})

    assert response.status_code == 421


def test_foreign_origin_rejected(client):
    set_mcp_enabled(client, "true")

    response = post_initialize(client, headers={"Origin": "http://evil.example"})

    assert response.status_code == 403


def test_localhost_host_header_accepted(client):
    set_mcp_enabled(client, "true")

    response = post_initialize(client, headers={"Host": "localhost:8000"})

    assert response.status_code == 200


def test_post_to_mcp_without_trailing_slash_does_not_redirect(client):
    set_mcp_enabled(client, "true")

    response = post_initialize(client)

    assert response.status_code not in (301, 302, 303, 307, 308)
    assert response.status_code == 200


def test_app_can_start_twice():
    for _ in range(2):
        with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
            set_mcp_enabled(test_client, "true")
            assert post_initialize(test_client).status_code == 200


def test_mcp_request_without_lifespan_returns_503():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        session.add(Setting(key="mcp_enabled", value="true"))
        session.commit()

    # No "with": the lifespan does not run, so the MCP session manager is not started.
    test_client = TestClient(app, base_url="http://127.0.0.1:8000")
    response = post_initialize(test_client)

    assert response.status_code == 503
    assert response.json() == {"detail": NOT_RUNNING_MESSAGE}


# --- Bearer token (real route guard) ---------------------------------------------------

LOCKED_MESSAGE = "NovaCompte est verrouillé : déverrouillez l'application"
NO_TOKEN_MESSAGE = "Aucun jeton : créez-en un dans NovaCompte > Options > Assistants IA"
INVALID_TOKEN_MESSAGE = "Jeton MCP invalide"

real_guard = pytest.mark.real_security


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


@pytest.fixture
def browser() -> TestClient:
    """A browser-like client that holds a valid session cookie (the real guard is on)."""
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        test_client.cookies.set(SESSION_COOKIE, security_state.create_session())
        yield test_client


@pytest.fixture
def anonymous() -> TestClient:
    """A client without cookie, like an MCP client."""
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        yield test_client


def create_token(browser: TestClient) -> str:
    """Create (or regenerate) the MCP token through the route and return it."""
    response = browser.post("/security/mcp-token")
    assert response.status_code == 200
    return response.json()["token"]


def bearer(token: str) -> dict[str, str]:
    """Authorization header carrying token."""
    return {"Authorization": f"Bearer {token}"}


@real_guard
def test_locked_mcp_answers_423_with_the_fixed_message(browser, anonymous):
    """A locked application refuses MCP before reading anything, token or not."""
    token = create_token(browser)
    security_state.lock()

    response = post_initialize(anonymous, headers=bearer(token))

    assert response.status_code == 423
    assert response.json() == {"detail": LOCKED_MESSAGE}


@real_guard
def test_mcp_without_any_token_created_answers_401_with_the_fixed_message(anonymous):
    """No token was ever created: the MCP refuses and tells where to create one."""
    response = post_initialize(anonymous, headers=bearer("whatever"))

    assert response.status_code == 401
    assert response.json() == {"detail": NO_TOKEN_MESSAGE}


@real_guard
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong-token"},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic abc"},
        {"Authorization": "tokenonly"},
    ],
)
def test_mcp_with_missing_or_wrong_token_is_401(browser, anonymous, headers):
    """No header, a wrong token, an empty one or another scheme: 401 Jeton MCP invalide."""
    create_token(browser)

    response = post_initialize(anonymous, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_TOKEN_MESSAGE}


@real_guard
@pytest.mark.parametrize("method", ["GET", "DELETE", "OPTIONS"])
def test_every_mcp_method_needs_the_token(browser, anonymous, method):
    """Streaming (GET) and session closing (DELETE) calls are guarded like the POST."""
    create_token(browser)

    response = anonymous.request(method, "/mcp", headers=MCP_HEADERS, follow_redirects=False)

    assert response.status_code == 401


@real_guard
def test_mcp_with_the_right_token_reaches_the_gateway(browser, anonymous):
    """The right token (scheme in any case, no cookie, no Origin) passes; the gateway still honors the switch."""
    token = create_token(browser)

    assert post_initialize(anonymous, headers=bearer(token)).status_code == 503  # switch still off
    set_mcp_enabled(browser, "true")

    assert post_initialize(anonymous, headers=bearer(token)).status_code == 200
    assert post_initialize(anonymous, headers={"Authorization": f"bearer {token}"}).status_code == 200


@real_guard
def test_foreign_origin_is_refused_even_with_the_right_token(browser, anonymous):
    """The Origin check comes first: a web page cannot drive /mcp with a stolen token from a browser."""
    token = create_token(browser)
    set_mcp_enabled(browser, "true")

    response = post_initialize(anonymous, headers={**bearer(token), "Origin": "http://evil.example"})

    assert response.status_code == 403


@real_guard
def test_regenerating_the_token_invalidates_the_previous_one(browser, anonymous):
    """A new token replaces the old one at once."""
    set_mcp_enabled(browser, "true")
    old_token = create_token(browser)
    assert post_initialize(anonymous, headers=bearer(old_token)).status_code == 200

    new_token = create_token(browser)

    assert new_token != old_token
    assert post_initialize(anonymous, headers=bearer(old_token)).status_code == 401
    assert post_initialize(anonymous, headers=bearer(new_token)).status_code == 200


@real_guard
def test_only_the_hash_of_the_token_is_stored(browser):
    """The settings table holds the SHA-256 of the token, never the token."""
    token = create_token(browser)

    with Session(db_module.engine) as session:
        row = session.get(Setting, "security.mcp_tokens")

    assert json.loads(row.value)["claude_desktop"] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in row.value
    settings = app_settings.settings_path().read_text(encoding="utf-8")
    assert app_settings.read_mcp_tokens()["claude_desktop"]["hash"] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in settings


def create_client_token(browser: TestClient, client: str) -> str:
    """Create (or regenerate) the token of one client through the route and return it."""
    response = browser.post("/security/mcp-token", json={"client": client})
    assert response.status_code == 200
    return response.json()["token"]


@real_guard
def test_each_client_has_its_own_token(browser, anonymous):
    """Regenerating the Claude Code token leaves the Claude Desktop one working (C-183)."""
    set_mcp_enabled(browser, "true")
    old_code = create_client_token(browser, "claude_code")
    desktop = create_client_token(browser, "claude_desktop")
    assert post_initialize(anonymous, headers=bearer(old_code)).status_code == 200

    new_code = create_client_token(browser, "claude_code")

    assert post_initialize(anonymous, headers=bearer(old_code)).status_code == 401
    assert post_initialize(anonymous, headers=bearer(new_code)).status_code == 200
    assert post_initialize(anonymous, headers=bearer(desktop)).status_code == 200


@real_guard
def test_unknown_client_name_is_422(browser):
    assert browser.post("/security/mcp-token", json={"client": "chatgpt"}).status_code == 422


@real_guard
def test_legacy_token_still_opens_the_gateway(browser, anonymous):
    """A base from before C-183 holds one hash under the old key: its token keeps working."""
    set_mcp_enabled(browser, "true")
    with Session(db_module.engine) as session:
        session.add(Setting(key="security.mcp_token_hash", value=hashlib.sha256(b"old-token").hexdigest()))
        session.commit()

    assert post_initialize(anonymous, headers=bearer("old-token")).status_code == 200


@real_guard
def test_accepted_call_is_noted_for_its_client(browser, anonymous):
    """The Options tab shows the last accepted call of each client."""
    set_mcp_enabled(browser, "true")
    code = create_client_token(browser, "claude_code")
    create_client_token(browser, "claude_desktop")

    post_initialize(anonymous, headers={**bearer(code), "User-Agent": "claude-code/9"})

    clients = browser.get("/mcp/info").json()["clients"]
    assert clients["claude_code"]["client"] == "claude-code/9"
    assert "claude_desktop" not in clients


@real_guard
def test_token_creation_needs_a_session(browser, anonymous):
    """An MCP client holding the token cannot mint a new one: the route needs the browser session."""
    token = create_token(browser)

    response = anonymous.post("/security/mcp-token", headers=bearer(token))

    assert response.status_code == 401
    assert anonymous.delete("/security/mcp-token/claude_desktop", headers=bearer(token)).status_code == 401


@real_guard
def test_accepted_mcp_call_pushes_the_idle_deadline_but_refused_ones_do_not(monkeypatch):
    """Only a call with the right token counts as activity (section 5 of the design)."""
    clock = FakeClock()
    monkeypatch.setattr(security_state, "clock", clock)
    security_state.lock()
    security_state.unlock_with_key(TEST_KEY)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.cookies.set(SESSION_COOKIE, security_state.create_session())
        token = create_token(client)
        set_mcp_enabled(client, "true")
        client.cookies.clear()

        clock.advance(10 * 60)
        assert post_initialize(client, headers=bearer("wrong")).status_code == 401
        clock.advance(10 * 60)
        assert security_state.lock_if_idle() is True  # the refused call did not push the deadline

        security_state.unlock_with_key(TEST_KEY)
        clock.advance(10 * 60)
        assert post_initialize(client, headers=bearer(token)).status_code == 200
        clock.advance(10 * 60)
        assert security_state.lock_if_idle() is False  # the accepted one did


@real_guard
def test_mcp_with_an_unreadable_settings_table_answers_423(anonymous, monkeypatch):
    """A database error while reading the token hash is the locked refusal, never a 500."""
    monkeypatch.setattr(db_module, "engine", create_engine("sqlite://"))  # no settings table

    response = post_initialize(anonymous, headers=bearer("whatever"))

    assert response.status_code == 423
    assert response.json() == {"detail": LOCKED_MESSAGE}


@real_guard
def test_read_token_hashes_maps_database_errors_to_database_locked(monkeypatch):
    """read_token_hashes raises DatabaseLocked for a missing engine and for an unreadable table."""
    monkeypatch.setattr(db_module, "engine", create_engine("sqlite://"))
    with pytest.raises(db_module.DatabaseLocked):
        read_token_hashes()
    monkeypatch.setattr(db_module, "engine", None)
    with pytest.raises(db_module.DatabaseLocked):
        read_token_hashes()


@real_guard
def test_mcp_path_variants_do_not_reach_the_gateway_without_a_session(anonymous):
    """/mcp/ and /MCP are ordinary guarded paths: a session is required, the bearer token is not a way in."""
    for path in ("/mcp/", "/MCP"):
        assert anonymous.post(path, json={}, headers={"Authorization": "Bearer x"}, follow_redirects=False).status_code == 401


# --- The token follows the computer (I-243) ------------------------------------------------


def put_database_hashes(hashes: dict[str, str]) -> None:
    """Write the token hashes of the open folder's database directly, as another folder would hold them."""
    with Session(db_module.engine) as session:
        setting = session.get(Setting, "security.mcp_tokens") or Setting(key="security.mcp_tokens", value="")
        setting.value = json.dumps(hashes)
        session.add(setting)
        session.commit()


@real_guard
def test_a_token_created_in_one_folder_opens_another_folder(browser, anonymous):
    """The hash is kept on the computer: a folder whose database has no token still lets Claude in."""
    set_mcp_enabled(browser, "true")
    token = create_token(browser)

    put_database_hashes({})  # a new folder: its database holds no token

    assert post_initialize(anonymous, headers=bearer(token)).status_code == 200


@real_guard
def test_a_replaced_token_is_refused_even_where_the_database_still_has_its_hash(browser, anonymous):
    """Another folder's database may keep the old hash: once replaced, the old token works nowhere."""
    set_mcp_enabled(browser, "true")
    token_a = create_token(browser)
    token_b = create_token(browser)

    put_database_hashes({"claude_desktop": hashlib.sha256(token_a.encode()).hexdigest()})

    assert post_initialize(anonymous, headers=bearer(token_a)).status_code == 401
    assert post_initialize(anonymous, headers=bearer(token_b)).status_code == 200


UNLOCK_PASSWORD = "mot de passe jetons"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}


def write_version_1_settings(data_dir) -> None:
    """Write a settings file of the version before I-243 whose data folder is data_dir, and migrate it."""
    settings = app_settings.settings_path()
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"version": 1, "data_dir": str(data_dir)}), encoding="utf-8")
    app_settings.read_folders()


def test_unlock_adopts_the_token_of_the_folder(anonymous, monkeypatch):
    """At the unlock of a folder known before the update, a hash found only in its database is copied to the computer."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, UNLOCK_PASSWORD, kdf_params=FAST_KDF)
    write_version_1_settings(db_module.DATA_ROOT)
    database_hash = hashlib.sha256(b"folder token").hexdigest()
    put_database_hashes({"claude_desktop": database_hash})
    assert app_settings.read_mcp_tokens() == {}
    security_state.lock()

    assert anonymous.post("/security/unlock", json={"password": UNLOCK_PASSWORD}).status_code == 200

    assert app_settings.read_mcp_tokens() == {"claude_desktop": {"hash": database_hash, "source": "copied"}}


@real_guard
def test_a_token_found_in_a_folder_added_later_works_nowhere_else(browser, anonymous, monkeypatch, tmp_path):
    """A base from someone else, opened after the update: its token is not copied, so another folder refuses it."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, UNLOCK_PASSWORD, kdf_params=FAST_KDF)
    write_version_1_settings(tmp_path / "Comptes perso")  # the user's own folder, from before the update
    app_settings.add_folder(db_module.DATA_ROOT, "Base importée")  # the open folder, listed later
    set_mcp_enabled(browser, "true")
    foreign = "jeton venu d'ailleurs"
    put_database_hashes({"claude_desktop": hashlib.sha256(foreign.encode()).hexdigest()})
    security_state.lock()

    assert anonymous.post("/security/unlock", json={"password": UNLOCK_PASSWORD}).status_code == 200

    assert app_settings.read_mcp_tokens() == {}  # nothing copied to the computer
    assert post_initialize(anonymous, headers=bearer(foreign)).status_code == 200  # valid in its own folder only
    put_database_hashes({})  # the user's own folder: its database holds no token of that client
    assert post_initialize(anonymous, headers=bearer(foreign)).status_code == 401


@real_guard
def test_locked_refusal_names_the_listed_folder(browser, anonymous):
    """With a listed folder, the 423 refusal tells which folder is open."""
    app_settings.write_data_dir(db_module.DATA_ROOT)
    app_settings.rename_folder(app_settings.current_folder().id, "Comptes perso")
    token = create_token(browser)
    security_state.lock()

    response = post_initialize(anonymous, headers=bearer(token))

    assert response.status_code == 423
    assert response.json() == {"detail": LOCKED_MESSAGE + ' (dossier "Comptes perso")'}
