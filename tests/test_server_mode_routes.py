"""Tests of the PC-only routes refused in server mode and of the self restart under Docker."""

import pytest
from fastapi.testclient import TestClient

from backend import runtime
from backend.main import app


@pytest.fixture
def server_env(tmp_path, monkeypatch):
    """Server mode with the data folder fixed by configuration and no trusted proxy."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", "")
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)


@pytest.fixture
def client() -> TestClient:
    """A client over the application."""
    return TestClient(app)


@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/security/data-dir"),
        ("post", "/security/data-dir/reset"),
        ("post", "/security/pick-folder"),
        ("post", "/security/data-dir/move"),
        ("post", "/security/data-dir/delete-old"),
        ("get", "/security/folders"),
        ("post", "/security/folders"),
        ("post", "/security/folders/open"),
        ("patch", "/security/folders/x"),
        ("delete", "/security/folders/x"),
        ("get", "/security/folders/x/contents"),
        ("post", "/security/folders/x/delete-forever"),
    ],
)
def test_folder_routes_refused_in_server_mode(server_env, client, method, path):
    """Every data folder route answers 409 (before the body is validated) in server mode."""
    kwargs = {"json": {}} if method in ("post", "patch") else {}
    r = getattr(client, method)(path, **kwargs)
    assert r.status_code == 409 and "NEWMONEY_DATA_DIR" in r.json()["detail"]


def test_presence_signals_are_noops_in_server_mode(server_env, client):
    """Presence signals answer 204 without any loopback check and note nothing."""
    from backend import app_lifecycle

    calls = []
    original = app_lifecycle.note_heartbeat
    app_lifecycle.note_heartbeat = lambda page_id: calls.append(page_id)
    try:
        assert client.post("/app/heartbeat", json={"id": "p1"}).status_code == 204
        assert client.post("/app/closing", json={"id": "p1"}).status_code == 204
    finally:
        app_lifecycle.note_heartbeat = original
    assert calls == []


def test_extension_show_and_claude_code_connect_refused(server_env, client):
    """The PC-only MCP helpers answer 409 in server mode."""
    from backend.routers import mcp_info

    expected = {
        "/mcp/extension/show": mcp_info.SERVER_MODE_EXTENSION_MESSAGE,
        "/mcp/claude-code/connect": mcp_info.SERVER_MODE_MESSAGE,
        "/mcp/claude-code/disconnect": mcp_info.SERVER_MODE_MESSAGE,
    }
    for path, message in expected.items():
        r = client.post(path)
        assert r.status_code == 409 and r.json()["detail"] == message, path


def test_mcp_info_reports_no_cli_in_server_mode(server_env, client):
    """/mcp/info says no Claude Code CLI is available in server mode."""
    assert client.get("/mcp/info").json()["claude_cli"] is False


def test_restart_stops_the_registered_server_in_server_mode(server_env):
    """request_restart sets should_exit on the registered server: Docker starts it again."""

    class FakeServer:
        should_exit = False

    server = FakeServer()
    runtime.attach_server(server)
    assert runtime.restarts_by_itself() is True
    runtime.request_restart()
    assert server.should_exit is True and runtime.restart_requested()


def test_restore_in_server_mode_asks_restart_without_message(server_env, client, monkeypatch):
    """A successful restore answers restart True with no message, and requests the restart."""
    asked = []
    monkeypatch.setattr(runtime, "request_restart", lambda: asked.append("restart"))
    monkeypatch.setattr(runtime, "request_stop", lambda: asked.append("stop"))
    backup = client.post("/backup").json()

    r = client.post(f"/backups/{backup['filename']}/restore")

    assert r.status_code == 200
    body = r.json()
    assert body["restart"] is True and not body.get("message")
    assert asked == ["restart"]


def test_restart_leaves_the_server_alone_outside_server_mode(monkeypatch):
    """Without launcher nor server mode, request_restart only raises its flag."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    monkeypatch.delenv(runtime.LAUNCHER_ENV, raising=False)
    monkeypatch.setattr(runtime, "_requests", runtime._Requests())

    class FakeServer:
        should_exit = False

    server = FakeServer()
    runtime.attach_server(server)
    runtime.request_restart()
    assert server.should_exit is False and runtime.restart_requested()


def test_restart_in_server_mode_without_server_warns(server_env, caplog):
    """In server mode with no registered server, request_restart logs a warning instead of staying silent."""
    with caplog.at_level("WARNING", logger="backend.runtime"):
        runtime.request_restart()
    assert "restarted by hand" in caplog.text


def test_data_dir_missing_status_says_server_mode(server_env, client, monkeypatch, tmp_path):
    """A missing volume in server mode: the status says server_mode, and the reset route stays refused."""
    import backend.database as db_module
    from backend.security.state import security_state

    absent = tmp_path / "absent"
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(absent))
    monkeypatch.setattr(db_module, "DATA_ROOT", absent)
    security_state.lock()
    body = client.get("/security/status").json()
    assert body["status"] == "data_dir_missing" and body["server_mode"] is True
    assert client.post("/security/data-dir/reset").status_code == 409


def test_status_has_no_server_mode_field_for_the_executable(monkeypatch, client):
    """The desktop application never sees the server_mode field in the status."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    assert "server_mode" not in client.get("/security/status").json()
