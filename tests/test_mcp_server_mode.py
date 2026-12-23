"""MCP over the declared host names in server mode, and the file-path import refusal."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.mcp.server import _transport_security, mcp_server
from backend.mcp.tools import IMPORT_PATH_SERVER_MESSAGE

HOST = "money.exemple.fr"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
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
def server_env(tmp_path, monkeypatch):
    """Server mode with one declared host name and no trusted proxy."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "isolated"))
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")


@pytest.fixture
def unlocked_with_token(server_env):
    """A client started in server mode (the SDK app is built at startup) with MCP switched on."""
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.put("/settings/mcp_enabled", json={"value": "true"}).status_code == 200
        yield client


def initialize(client: TestClient, headers: dict[str, str]):
    """POST an MCP initialize request with the given extra headers."""
    return client.post("/mcp", json=INITIALIZE_REQUEST, headers={**MCP_HEADERS, **headers}, follow_redirects=False)


def test_transport_security_is_default_outside_server_mode():
    """Outside server mode the SDK keeps its own localhost protection."""
    assert _transport_security() is None


def test_mcp_accepts_declared_host_in_server_mode(server_env, unlocked_with_token):
    """The declared host passes the SDK checks, with or without a port, with its https origin."""
    for host in (HOST, f"{HOST}:443"):
        response = initialize(unlocked_with_token, {"Host": host, "Origin": f"https://{HOST}"})
        assert response.status_code == 200, response.text


def test_mcp_still_accepts_localhost_in_server_mode(server_env, unlocked_with_token):
    """The local addresses stay accepted (health checks, bridge on the same machine)."""
    assert initialize(unlocked_with_token, {"Host": "localhost:8000"}).status_code == 200


def test_mcp_still_refuses_unknown_host(server_env, unlocked_with_token):
    """A host that is not declared is still refused by the SDK (421), as is a foreign origin (403)."""
    assert initialize(unlocked_with_token, {"Host": "evil.example"}).status_code == 421
    assert initialize(unlocked_with_token, {"Host": HOST, "Origin": "https://evil.example"}).status_code == 403


def test_import_analyze_refused_in_server_mode(server_env):
    """The tool refuses before any path handling, whatever the arguments."""
    from mcp import Client

    async def run():
        async with Client(mcp_server) as client:
            return await client.call_tool("import_analyze", {"file_path": "C:/x.qif", "account_id": 1})

    result = asyncio.run(run())
    assert result.is_error
    assert IMPORT_PATH_SERVER_MESSAGE in " ".join(getattr(b, "text", "") for b in result.content)
