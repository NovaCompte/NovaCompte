import asyncio

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.mcp.server import mcp_server
from backend.mcp.tools import TOOL_KINDS
from backend.security import guard, mcp_usage


@pytest.fixture
def client():
    # conftest.py already points backend.database.engine at a temporary SQLite file.
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        yield test_client


def test_info_reflects_host_and_port():
    with TestClient(app, base_url="http://127.0.0.1:8123") as client:
        body = client.get("/mcp/info").json()
    assert body["url"] == "http://127.0.0.1:8123/mcp"


def test_info_lists_every_registered_tool_with_kind(client):
    tools = client.get("/mcp/info").json()["tools"]

    registered = {tool.name for tool in asyncio.run(mcp_server.list_tools())}
    assert {tool["name"] for tool in tools} == registered
    for tool in tools:
        assert tool["description"]
        assert tool["kind"] == TOOL_KINDS[tool["name"]]
        assert tool["kind"] in ("lecture", "écriture")


def test_info_enabled_flag_follows_setting(client):
    assert client.get("/mcp/info").json()["enabled"] is False

    client.put("/settings/mcp_enabled", json={"value": "true"})
    assert client.get("/mcp/info").json()["enabled"] is True

    client.put("/settings/mcp_enabled", json={"value": "false"})
    assert client.get("/mcp/info").json()["enabled"] is False


def test_info_available_when_mcp_disabled(client):
    response = client.get("/mcp/info")

    assert response.status_code == 200
    assert client.post("/mcp", json={}).status_code == 503


def test_info_route_not_shadowed_by_mcp_gateway(client):
    client.put("/settings/mcp_enabled", json={"value": "true"})

    response = client.get("/mcp/info")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "tools" in response.json()


def test_info_token_configured_follows_token_creation(client):
    """token_configured is False until a token is created, then True, and the hash is never revealed."""
    assert client.get("/mcp/info").json()["token_configured"] is False

    token = client.post("/security/mcp-token").json()["token"]

    body = client.get("/mcp/info").json()
    assert body["token_configured"] is True
    assert body["tokens"] == {"claude_code": False, "claude_desktop": True, "other_assistant": False}
    assert token not in str(body)


def _judge(token, user_agent):
    """Run the MCP gateway check (guard._authorize_mcp, which the autouse fixture does not bypass) on a request."""
    headers = [(b"user-agent", user_agent.encode())]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    return guard._authorize_mcp({"type": "http", "path": "/mcp", "headers": headers})


def test_info_reports_last_use_and_last_refusal(client):
    """A wrong token is noted as the last refusal with its client; a right one as the last use.

    Regenerating a client's token forgets the refusal and that client's last use; the overall
    last use stays, it may belong to the other client, whose token did not change (C-183).
    """
    mcp_usage.reset()
    token = client.post("/security/mcp-token").json()["token"]
    body = client.get("/mcp/info").json()
    assert body["last_use"] is None and body["last_refusal"] is None

    assert _judge("old-token", "claude-desktop-test").status == 401
    refusal = client.get("/mcp/info").json()["last_refusal"]
    assert refusal["client"] == "claude-desktop-test"
    assert refusal["detail"] == "Jeton MCP invalide"
    assert refusal["at"]

    assert _judge(token, "claude-code-test") is None
    body = client.get("/mcp/info").json()
    assert body["last_use"]["client"] == "claude-code-test"
    assert "detail" not in body["last_use"]
    assert token not in str(body)

    assert body["clients"]["claude_desktop"]["client"] == "claude-code-test"

    client.post("/security/mcp-token")
    body = client.get("/mcp/info").json()
    assert body["last_refusal"] is None
    assert "claude_desktop" not in body["clients"]


# --- Claude Code connected from NovaCompte through its CLI (C-183) ----------------------

from pathlib import Path

from backend.routers import mcp_info as mcp_info_router
from backend.security import claude_cli


@pytest.fixture
def fake_cli(monkeypatch):
    """A Claude Code CLI that is found; add/remove are recorded and succeed unless told otherwise."""
    calls = {"add": [], "remove": 0, "add_result": (True, "Added")}
    monkeypatch.setattr(claude_cli, "find_claude", lambda: Path("C:/fake/claude.exe"))

    def add_server(cli, url, token):
        calls["add"].append((url, token))
        return calls["add_result"]

    def remove_server(cli):
        calls["remove"] += 1
        return True, "Removed"

    monkeypatch.setattr(claude_cli, "add_server", add_server)
    monkeypatch.setattr(claude_cli, "remove_server", remove_server)
    return calls


def test_info_tells_whether_the_cli_is_found(client, fake_cli):
    assert client.get("/mcp/info").json()["claude_cli"] is True


def test_connect_without_cli_is_409_and_creates_no_token(client, monkeypatch):
    monkeypatch.setattr(claude_cli, "find_claude", lambda: None)

    response = client.post("/mcp/claude-code/connect")

    assert response.status_code == 409
    assert client.get("/mcp/info").json()["tokens"]["claude_code"] is False


def test_connect_creates_code_token_and_keeps_desktop(client, fake_cli):
    client.post("/security/mcp-token", json={"client": "claude_desktop"})

    response = client.post("/mcp/claude-code/connect")

    body = response.json()
    assert response.status_code == 200
    assert body["connected"] is True
    assert fake_cli["add"] == [("http://127.0.0.1:8000/mcp", body["token"])]
    assert client.get("/mcp/info").json()["tokens"] == {
        "claude_code": True,
        "claude_desktop": True,
        "other_assistant": False,
    }


def test_connect_failure_still_returns_the_token(client, fake_cli):
    fake_cli["add_result"] = (False, "boom")

    body = client.post("/mcp/claude-code/connect").json()

    assert body["connected"] is False
    assert body["token"]
    assert "boom" in body["detail"]


def test_disconnect_removes_code_token(client, fake_cli):
    client.post("/mcp/claude-code/connect")

    response = client.post("/mcp/claude-code/disconnect")

    assert response.status_code == 200
    assert response.json()["removed"] is True
    assert fake_cli["remove"] == 1
    assert client.get("/mcp/info").json()["tokens"]["claude_code"] is False


@pytest.mark.parametrize("path", ["/mcp/claude-code/connect", "/mcp/claude-code/disconnect"])
def test_claude_code_routes_refuse_other_computers(client, fake_cli, monkeypatch, path):
    monkeypatch.setattr(mcp_info_router, "is_loopback_address", lambda host: False)

    assert client.post(path).status_code == 403
    assert fake_cli["add"] == [] and fake_cli["remove"] == 0


def test_deleting_the_other_assistant_token_stops_it_at_once(client):
    """DELETE /security/mcp-token/{client}: that token is refused, the Claude one still passes (I-242)."""
    desktop = client.post("/security/mcp-token", json={"client": "claude_desktop"}).json()["token"]
    other = client.post("/security/mcp-token", json={"client": "other_assistant"}).json()["token"]
    assert _judge(other, "LM Studio") is None
    assert client.get("/mcp/info").json()["clients"]["other_assistant"]["client"] == "LM Studio"

    assert client.delete("/security/mcp-token/other_assistant").status_code == 204

    assert _judge(other, "LM Studio").status == 401
    assert _judge(desktop, "Claude") is None
    body = client.get("/mcp/info").json()
    assert body["tokens"] == {"claude_code": False, "claude_desktop": True, "other_assistant": False}
    assert "other_assistant" not in body["clients"]
    # Deleting again is harmless, an unknown client is refused.
    assert client.delete("/security/mcp-token/other_assistant").status_code == 204
    assert client.delete("/security/mcp-token/chatgpt").status_code == 422


def test_a_refusal_just_after_an_accepted_call_is_later_than_it(monkeypatch):
    """The two times are compared by the Options page: a same-second refusal must still come after."""
    from datetime import datetime

    from backend.security import mcp_usage

    class Clock(datetime):
        moments = [datetime(2026, 12, 22, 10, 0, 0, 100_000), datetime(2026, 12, 22, 10, 0, 0, 400_000)]

        @classmethod
        def now(cls, tz=None):
            return cls.moments.pop(0)

    monkeypatch.setattr(mcp_usage, "datetime", Clock)
    mcp_usage.record_use("client", "claude_code")
    mcp_usage.record_refusal("client", "Jeton MCP invalide")
    seen = mcp_usage.snapshot()
    mcp_usage.reset()
    assert seen["last_refusal"]["at"] > seen["last_use"]["at"]
