"""Behaviour of the guard and the security routes under hostile or concurrent use.

Uploads and bodies sent without a session, session revocation, throttle grouping, the idle
deadline, response headers, and operations that overlap an unlock.
"""


import asyncio




import json


import threading


import pytest


from fastapi.testclient import TestClient


from sqlmodel import Session


from starlette.formparsers import MultiPartParser


import backend.database as db_module


from backend import runtime


from backend.main import app


from backend.security import keys, mcp_token, setup_token


from backend.security.state import security_state


from backend.services import full_export


from backend.services.mny_rebuild import exclusive_database_operation


from tests.security_helpers import TEST_KEY


from tests.test_data_folder import from_address


from tests.test_security_api import FakeClock


pytestmark = pytest.mark.real_security


PASSWORD = "correct horse battery"


NEW_PASSWORD = "another long password"


FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    """Lower the Argon2id costs so the routes stay fast."""
    monkeypatch.setattr(keys, "DEFAULT_KDF_PARAMS", FAST_KDF)


@pytest.fixture(autouse=True)
def fresh_throttle(monkeypatch):
    """Start each test with no failed attempt, and leave none behind."""
    monkeypatch.setattr(security_state, "_failures", {})
    monkeypatch.setattr(security_state, "_blocked_until", {})


@pytest.fixture(autouse=True)
def fresh_runtime(monkeypatch):
    """No restart nor stop requested, and none ever reaches a real process."""
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)


@pytest.fixture
def provisioned() -> None:
    """Give the isolated database a key file under PASSWORD."""
    keys.write_keyfile(keys.keyfile_path(db_module.DATA_DIR), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)


@pytest.fixture
def server_env(tmp_path, monkeypatch):
    """Server mode, without trusted proxy (the proxy middleware stays neutral)."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")


def unlocked_client(password: str = PASSWORD) -> TestClient:
    """A client holding a valid session."""
    client = TestClient(app)
    assert client.post("/security/unlock", json={"password": password}).status_code == 200
    return client


@pytest.fixture
def parsed_uploads(monkeypatch) -> list[bool]:
    """Record each time a multipart body is read: the framework does it before the route runs."""
    seen: list[bool] = []
    original = MultiPartParser.parse

    async def spy(self):
        seen.append(True)
        return await original(self)

    monkeypatch.setattr(MultiPartParser, "parse", spy)
    return seen


UPLOADS = [
    ("/security/import-existing", {"recovery_key": "x", "new_password": PASSWORD}),
    ("/security/restore-export", {"password": PASSWORD}),
]


@pytest.mark.parametrize("path, data", UPLOADS)
def test_an_upload_without_the_setup_token_is_refused_before_it_is_read(
    server_env, parsed_uploads, path, data
):
    """Anyone on the internet can reach these two routes: their file must not be written to disk first."""
    setup_token.issue()
    try:
        response = TestClient(app).post(path, files={"file": ("big.bin", b"x" * 2_000_000)}, data=data)
    finally:
        setup_token.clear()
    assert response.status_code == 403
    assert "Jeton d'installation" in response.json()["detail"]
    assert parsed_uploads == []


@pytest.mark.parametrize("path, data", UPLOADS)
def test_an_upload_to_a_configured_application_is_refused_before_it_is_read(provisioned, parsed_uploads, path, data):
    response = TestClient(app).post(path, files={"file": ("big.bin", b"x" * 2_000_000)}, data=data)
    assert response.status_code == 409
    assert parsed_uploads == []


@pytest.mark.parametrize("path", ["/security/unlock", "/security/recover", "/security/folders", "/app/heartbeat"])
def test_a_huge_body_on_a_route_open_without_session_is_refused(provisioned, path):
    security_state.lock()
    body = json.dumps({"password": "a" * 1_000_000})
    response = TestClient(app).post(path, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 413


def test_a_huge_chunked_body_without_content_length_is_refused_too(provisioned):
    security_state.lock()

    def chunks():
        for _ in range(100):
            yield b"a" * 10_000

    response = TestClient(app).post("/security/unlock", content=chunks())
    assert response.status_code == 413


def test_locking_from_the_internet_needs_a_session_on_a_server(server_env, provisioned):
    """An anonymous request could otherwise throw the owner (and Claude) out at will."""
    owner = unlocked_client()
    assert TestClient(app).post("/security/lock").status_code == 401
    assert security_state.status() == "unlocked"
    assert owner.post("/security/lock").status_code == 204
    assert security_state.status() == "locked"


def test_locking_from_another_device_of_the_network_needs_a_session(provisioned):
    unlocked_client()
    other = TestClient(from_address(app, "192.168.1.20"))
    assert other.post("/security/lock").status_code == 401
    assert security_state.status() == "unlocked"


def test_changing_the_password_ends_the_other_sessions(provisioned):
    """The usual reason to change a password is that someone else may know it."""
    owner, intruder = unlocked_client(), unlocked_client()
    response = owner.post("/security/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert response.status_code == 204
    assert intruder.get("/accounts").status_code == 401
    assert owner.get("/accounts").status_code == 200


def test_addresses_of_one_ipv6_network_share_the_retry_delay(provisioned):
    """A single subscriber owns a whole /64: changing address must not buy a new guess."""
    security_state.lock()
    first = TestClient(from_address(app, "2001:db8:1:2::1"))
    second = TestClient(from_address(app, "2001:db8:1:2:ffff::7"))
    neighbour = TestClient(from_address(app, "2001:db8:1:3::1"))
    wrong = {"password": "not the right password"}
    assert first.post("/security/unlock", json=wrong).status_code == 401
    assert second.post("/security/unlock", json=wrong).status_code == 429
    assert neighbour.post("/security/unlock", json=wrong).status_code == 401


def test_password_derivations_do_not_all_run_at_once(monkeypatch):
    """Each one takes 64 MiB: many addresses guessing together must queue, not exhaust the memory."""
    running, peak, guard_lock, release = [0], [0], threading.Lock(), threading.Event()

    def slow_hash(**kwargs):
        with guard_lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        release.wait(0.5)
        with guard_lock:
            running[0] -= 1
        return b"k" * 32

    monkeypatch.setattr(keys, "hash_secret_raw", slow_hash)
    threads = [threading.Thread(target=keys._derive, args=("p", b"s" * 16, 1, 8, 1)) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak[0] <= keys.MAX_PARALLEL_DERIVATIONS


@pytest.mark.parametrize("name, value", [("memory_cost", 2**31), ("time_cost", 10**6), ("parallelism", 10**4)])
def test_a_key_file_with_absurd_costs_is_refused_without_deriving(tmp_path, monkeypatch, name, value):
    """A tampered or foreign key file must not make NovaCompte allocate gigabytes."""
    path = tmp_path / keys.KEYFILE_NAME
    keys.write_keyfile(path, TEST_KEY, PASSWORD, kdf_params=FAST_KDF)
    document = json.loads(path.read_text(encoding="utf-8"))
    document["kdf"][name] = value
    path.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(keys, "hash_secret_raw", lambda **kwargs: pytest.fail("derivation started"))
    with pytest.raises(keys.KeyFileError):
        keys.read_db_key(path, PASSWORD)


def test_a_session_used_after_the_idle_deadline_is_refused_before_the_watcher_ticks(provisioned, monkeypatch):
    """After a sleep of the computer, the first request must not slip in before the periodic check."""
    clock = FakeClock()
    monkeypatch.setattr(security_state, "clock", clock)
    security_state.lock()  # so that the unlock arms the deadline on this clock
    client = unlocked_client()
    clock.advance(security_state.idle_minutes * 60 + 1)
    assert client.get("/accounts").status_code == 423
    assert security_state.status() == "locked"


@pytest.mark.parametrize("path", ["/", "/health", "/accounts"])
def test_every_answer_forbids_framing_sniffing_and_referrers(path):
    headers = TestClient(app).get(path).headers
    assert headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "same-origin"  # no-referrer would send "Origin: null" with a beacon


def test_a_host_with_an_ipv6_zone_is_refused():
    """The zone is free text, and the Host ends up on the command line of the Claude Code CLI (C-188)."""
    response = TestClient(app).get("/health", headers={"Host": "[fe80::1%&calc&]:8000"})
    assert response.status_code == 400


def test_two_tokens_created_together_are_both_kept(monkeypatch):
    """Both clients' hashes live in one JSON value: a concurrent rewrite must not drop one (C-188)."""
    barrier = threading.Barrier(2)
    original = mcp_token._hashes_in

    def slow_read(session):
        hashes = original(session)
        try:
            barrier.wait(0.5)
        except threading.BrokenBarrierError:
            pass
        return hashes

    with Session(db_module.engine) as session:
        session.add(mcp_token.Setting(key=mcp_token.MCP_TOKENS_SETTING, value="{}"))
        session.commit()
    monkeypatch.setattr(mcp_token, "_hashes_in", slow_read)

    def create(client_name):
        with Session(db_module.engine) as session:
            mcp_token.create_token(session, client_name)

    threads = [threading.Thread(target=create, args=(c,)) for c in (mcp_token.CLAUDE_CODE, mcp_token.CLAUDE_DESKTOP)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    monkeypatch.setattr(mcp_token, "_hashes_in", original)
    assert set(mcp_token.read_token_hashes()) == {mcp_token.CLAUDE_CODE, mcp_token.CLAUDE_DESKTOP}


def test_unlocking_waits_while_the_database_is_being_copied_or_replaced(provisioned):
    """A move or a restore locks first: reopening meanwhile would lose what is written during the copy."""
    security_state.lock()
    client = TestClient(app)
    with exclusive_database_operation():
        response = client.post("/security/unlock", json={"password": PASSWORD})
        recovery = client.post(
            "/security/recover",
            json={"recovery_key": keys.format_recovery_key(TEST_KEY), "new_password": NEW_PASSWORD},
        )
        assert response.status_code == 409
        assert recovery.status_code == 409
        assert db_module.engine is None
    assert keys.read_db_key(keys.keyfile_path(db_module.DATA_DIR), PASSWORD) == TEST_KEY
    assert client.post("/security/unlock", json={"password": PASSWORD}).status_code == 200


@pytest.mark.parametrize(
    "path, files, data",
    [
        ("/export/restore", {"file": ("e.zip", b"zip")}, {"password": PASSWORD}),
        ("/backups/restore-upload", {"file": ("b.db", b"db")}, None),
    ],
)
def test_a_restore_does_not_freeze_the_server(provisioned, monkeypatch, path, files, data):
    """Its blocking work (and its wait for running requests) must not run on the event loop."""
    from backend.routers import system

    on_loop = []

    def probe(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        raise full_export.ArchiveError("stop") if path == "/export/restore" else ValueError("stop")

    monkeypatch.setattr(system.full_export, "unpack_and_check", probe)
    monkeypatch.setattr(system, "restore_from_file", probe)
    response = unlocked_client().post(path, files=files, data=data)
    assert response.status_code in (400, 422)
    assert on_loop == [False]


@pytest.mark.parametrize("name", ["backup:2.db", "b" * 250 + ".db"])
def test_an_uploaded_backup_may_have_any_name(provisioned, name):
    """The working copy does not take the name sent by the browser (500 on Windows for some)."""
    response = unlocked_client().post("/backups/restore-upload", files={"file": (name, b"not a database")})
    assert response.status_code == 422
    assert not list(db_module.BACKUPS_DIR.glob("_upload_tmp_*"))


def test_a_failed_export_leaves_no_partial_archive(provisioned, monkeypatch):
    def fail(db_copy, keyfile, imports_dir, imports, target):
        target.write_bytes(b"half an archive with the database and the key file")
        raise OSError("disk full")

    monkeypatch.setattr(full_export, "build_archive", fail)
    client = unlocked_client()
    with pytest.raises(OSError):
        client.get("/export/full")
    assert not list(db_module.BACKUPS_DIR.glob("_export_tmp_*"))
