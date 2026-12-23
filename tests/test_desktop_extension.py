"""The Claude Desktop extension: the .mcpb download and its stdio bridge against a real server.

The bridge tests start the real application with uvicorn in a thread (real route guard, real
token check) and talk to bridge.js over stdio as Claude Desktop would. They are skipped when
Node.js is not installed.
"""

import io
import json
import shutil
import socket
import subprocess
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlmodel import Session

from backend import database
from backend.main import app
from backend.mcp.desktop_extension import BRIDGE_PATH, build_manifest, default_url_of, main, write_extension
from backend.mcp.server import mcp_server
from backend.models import Setting
from backend.security.mcp_token import create_token

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


def test_download_is_a_zip_with_manifest_and_bridge():
    """GET /mcp/extension.mcpb sends a zip whose manifest points at the page's own address, without any token."""
    with TestClient(app, base_url="http://127.0.0.1:8123") as client:
        response = client.get("/mcp/extension.mcpb")

    assert response.status_code == 200
    assert 'filename="newmoney.mcpb"' in response.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert sorted(archive.namelist()) == ["manifest.json", "server/bridge.js"]
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["user_config"]["url"]["default"] == "http://127.0.0.1:8123/mcp"
    assert archive.read("server/bridge.js") == BRIDGE_PATH.read_bytes()


def test_bridge_supports_https():
    """The bridge talks to the server with fetch (no node:http module), so an https URL works as is."""
    source = BRIDGE_PATH.read_text(encoding="utf-8")
    assert "fetch(URL_" in source
    assert 'require("node:http")' not in source and 'require("http")' not in source


def test_manifest_follows_the_mcpb_format():
    """Required fields of manifest_version 0.3, a node server on the bridge, the token as a sensitive field."""
    manifest = build_manifest("http://127.0.0.1:8000/mcp")

    for field in ("manifest_version", "name", "version", "description", "author", "server"):
        assert field in manifest, field
    assert manifest["manifest_version"] == "0.3"
    assert manifest["author"]["name"]
    server = manifest["server"]
    assert server["type"] == "node"
    assert server["entry_point"] == "server/bridge.js"
    assert server["mcp_config"]["args"] == ["${__dirname}/server/bridge.js"]
    assert server["mcp_config"]["env"]["NEWMONEY_MCP_TOKEN"] == "${user_config.token}"
    assert server["mcp_config"]["env"]["NEWMONEY_MCP_URL"] == "${user_config.url}"
    token = manifest["user_config"]["token"]
    assert token["type"] == "string" and token["sensitive"] is True and token["required"] is True


def test_manifest_version_falls_back_when_version_is_not_semver(monkeypatch):
    monkeypatch.setattr("backend.mcp.desktop_extension.get_version", lambda: "inconnue")
    assert build_manifest("http://x/mcp")["version"] == "0.0.0"


def test_build_command_writes_an_extension_for_port_8000(tmp_path, capsys):
    """python -m backend.mcp.desktop_extension <folder> (used by build.ps1) writes the file shipped by the installer."""
    assert main([str(tmp_path / "Claude Desktop")]) == 0
    path = tmp_path / "Claude Desktop" / "newmoney.mcpb"
    assert default_url_of(path) == "http://127.0.0.1:8000/mcp"
    assert main([]) == 2


@pytest.fixture
def explorer(monkeypatch):
    """Replace the file explorer: record the paths it would show."""
    shown: list = []
    monkeypatch.setattr("backend.routers.mcp_info.show_in_file_explorer", lambda path: shown.append(path) or True)
    return shown


def test_show_uses_the_shipped_file_when_its_address_matches(tmp_path, monkeypatch, explorer):
    shipped = write_extension(tmp_path / "app" / "Claude Desktop", "http://127.0.0.1:8000/mcp")
    monkeypatch.setattr("backend.routers.mcp_info.bundled_extension_path", lambda: shipped)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/mcp/extension/show")

    assert response.status_code == 200, response.text
    assert response.json() == {"path": str(shipped), "opened": True, "bundled": True}
    assert explorer == [shipped]


def test_show_writes_a_matching_file_in_the_data_folder_for_another_port(tmp_path, monkeypatch, explorer):
    """NovaCompte on port 8003 (or a source checkout without the shipped file): never the install folder."""
    shipped = write_extension(tmp_path / "app" / "Claude Desktop", "http://127.0.0.1:8000/mcp")
    monkeypatch.setattr("backend.routers.mcp_info.bundled_extension_path", lambda: shipped)
    with TestClient(app, base_url="http://127.0.0.1:8003") as client:
        response = client.post("/mcp/extension/show")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bundled"] is False
    written = explorer[0]
    assert written == database.DATA_ROOT / "Claude Desktop" / "newmoney.mcpb"
    assert body["path"] == str(written)
    assert default_url_of(written) == "http://127.0.0.1:8003/mcp"
    assert default_url_of(shipped) == "http://127.0.0.1:8000/mcp"


def test_show_is_refused_from_another_computer(monkeypatch, explorer):
    monkeypatch.setattr("backend.routers.mcp_info.is_loopback_address", lambda host: False)
    with TestClient(app) as client:
        response = client.post("/mcp/extension/show")
    assert response.status_code == 403
    assert "Télécharger l'extension" in response.json()["detail"]
    assert explorer == []


def _free_port() -> int:
    """Return a TCP port free on 127.0.0.1 right now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def live_server():
    """Run the application on a free port with MCP enabled; yield (url, token)."""
    with Session(database.engine) as session:
        session.merge(Setting(key="mcp_enabled", value="true"))
        session.commit()
        token = create_token(session)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp", token
    server.should_exit = True
    thread.join(timeout=10)


class Bridge:
    """bridge.js started as Claude Desktop does, with helpers to exchange JSON-RPC lines."""

    def __init__(self, url: str, token: str) -> None:
        """Start node on bridge.js with the two environment variables of the manifest."""
        self.process = subprocess.Popen(
            [NODE, str(BRIDGE_PATH)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"NEWMONEY_MCP_URL": url, "NEWMONEY_MCP_TOKEN": token, "SYSTEMROOT": "C:\\Windows"},
            text=True,
            encoding="utf-8",
        )

    def send(self, message: dict) -> None:
        """Write one message on the bridge's stdin."""
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def receive(self, timeout: float = 15) -> dict:
        """Read the next message from the bridge's stdout (fails after timeout seconds)."""
        result: list = []
        reader = threading.Thread(target=lambda: result.append(self.process.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout)
        assert result and result[0], "no answer from the bridge"
        return json.loads(result[0])

    def request(self, message_id: int, method: str, params: dict | None = None) -> dict:
        """Send a request and return its answer."""
        self.send({"jsonrpc": "2.0", "id": message_id, "method": method, "params": params or {}})
        return self.receive()

    def handshake(self) -> dict:
        """Initialize like Claude Desktop (initialize, then the initialized notification); return the answer."""
        answer = self.request(
            1,
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test-desktop", "version": "1"}},
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return answer

    def close(self) -> str:
        """Close stdin like Claude Desktop does, wait for the exit, return stderr."""
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
        return self.process.stderr.read()


@needs_node
@pytest.mark.real_security
def test_bridge_lists_and_calls_tools(live_server):
    """Through the bridge: initialize, list the tools, call a read tool."""
    url, token = live_server
    bridge = Bridge(url, token)
    try:
        answer = bridge.handshake()
        assert answer["id"] == 1 and answer["result"]["serverInfo"]["name"] == "NovaCompte"
        tools = bridge.request(2, "tools/list")["result"]["tools"]
        assert "list_accounts" in {tool["name"] for tool in tools}
        call = bridge.request(3, "tools/call", {"name": "list_accounts", "arguments": {}})
        assert "result" in call and not call["result"].get("isError")
    finally:
        bridge.close()


@needs_node
@pytest.mark.real_security
def test_bridge_opens_a_fresh_session_on_a_second_initialize(live_server):
    """Claude Desktop may initialize the same bridge again (shared pool for Cowork and Code
    sessions), possibly after the first session was lost: the new initialize must never carry
    the old session id, which the server would answer with 404."""
    url, token = live_server
    bridge = Bridge(url, token)
    try:
        bridge.handshake()
        for session_id in list(mcp_server.session_manager._server_instances):
            httpx.delete(url, headers={"Authorization": f"Bearer {token}", "mcp-session-id": session_id})

        answer = bridge.handshake()
        assert "result" in answer, answer
        assert "result" in bridge.request(2, "tools/list")
    finally:
        bridge.close()


@needs_node
@pytest.mark.real_security
def test_bridge_turns_a_wrong_token_into_a_french_error(live_server):
    url, _ = live_server
    bridge = Bridge(url, "old-token")
    try:
        answer = bridge.request(
            1,
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
        )
        assert answer["id"] == 1
        assert "Jeton MCP invalide" in answer["error"]["message"]
        assert "réglages de l'extension NovaCompte" in answer["error"]["message"]
    finally:
        bridge.close()


@needs_node
@pytest.mark.real_security
def test_bridge_rebuilds_a_lost_session(live_server):
    """When the server forgets the session (404), the bridge replays the handshake and retries once."""
    url, token = live_server
    bridge = Bridge(url, token)
    try:
        bridge.handshake()
        assert "result" in bridge.request(2, "tools/list")
        # End every session the server knows of, as a restart of NovaCompte would (private SDK
        # attribute: the bridge's own session id is not visible from here).
        sessions = list(mcp_server.session_manager._server_instances)
        assert sessions
        for session_id in sessions:
            httpx.delete(url, headers={"Authorization": f"Bearer {token}", "mcp-session-id": session_id})

        again = bridge.request(3, "tools/list")
        assert "result" in again, again
    finally:
        log = bridge.close()
    assert "session lost" in log


class FakeNovaCompte:
    """A minimal server that forgets its session on demand and can be slow or refuse to reopen one."""

    def __init__(self) -> None:
        """Listen on a free port; reopen_delay and refuse_initialize drive the reconnection."""
        self.session = None
        self.ready = False
        self.opened = 0
        self.reopen_delay = 0.0
        self.refuse_initialize = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                """Keep the test output quiet."""

            def answer(self, status: int, body: dict | None = None, headers: dict | None = None) -> None:
                data = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                for name, value in {"content-type": "application/json", "content-length": str(len(data)), **(headers or {})}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def do_DELETE(self) -> None:
                self.answer(200)

            def do_POST(self) -> None:
                message = json.loads(self.rfile.read(int(self.headers["content-length"])))
                sent = self.headers.get("mcp-session-id")
                method = message["method"]
                if method == "initialize":
                    if fake.opened and fake.refuse_initialize:
                        fake.refuse_initialize -= 1
                        return self.answer(423, {"detail": "NovaCompte est verrouillé"})
                    if fake.opened:
                        time.sleep(fake.reopen_delay)
                    fake.opened += 1
                    fake.session, fake.ready = f"s{fake.opened}", False
                    result = {"protocolVersion": "2025-11-25"}
                    return self.answer(200, {"jsonrpc": "2.0", "id": message["id"], "result": result}, {"mcp-session-id": fake.session})
                if not sent:
                    return self.answer(400, {})
                if sent != fake.session:
                    return self.answer(404, {})
                if method == "notifications/initialized":
                    time.sleep(fake.reopen_delay if fake.opened > 1 else 0)
                    fake.ready = True
                    return self.answer(202)
                if not fake.ready:
                    return self.answer(400, {"detail": "not initialized"})
                return self.answer(200, {"jsonrpc": "2.0", "id": message["id"], "result": {}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/mcp"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def fake_server():
    """A FakeNovaCompte and a bridge already past the handshake."""
    fake = FakeNovaCompte()
    bridge = Bridge(fake.url, "t")
    try:
        bridge.handshake()
        assert "result" in bridge.request(2, "tools/list")
        yield fake, bridge
    finally:
        bridge.close()
        fake.server.shutdown()


@needs_node
def test_bridge_holds_the_requests_sent_while_it_reopens_a_session(fake_server):
    """A tool call sent during the reconnection must wait for it, not go out without a session."""
    fake, bridge = fake_server
    fake.reopen_delay = 0.6
    fake.session = None

    bridge.send({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    time.sleep(0.2)
    bridge.send({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
    time.sleep(0.6)
    bridge.send({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
    answers = [bridge.receive() for _ in range(3)]

    assert sorted(answer["id"] for answer in answers) == [3, 4, 5]
    assert all("result" in answer for answer in answers), answers
    assert fake.opened == 2


@needs_node
def test_bridge_tries_again_after_a_refused_reconnection(fake_server):
    """NovaCompte locked at the wrong moment: once unlocked, no restart of Claude Desktop is needed."""
    fake, bridge = fake_server
    fake.session = None
    fake.refuse_initialize = 1

    assert "error" in bridge.request(3, "tools/list")
    answer = bridge.request(4, "tools/list")

    assert "result" in answer, answer
