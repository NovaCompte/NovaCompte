"""MCP server exposed at /mcp by the web server, behind an on/off switch.

The switch is the mcp_enabled setting, read on every request, so it applies without a restart.
The route guard (backend.security.guard) has already checked the lock state and the bearer
token when a request reaches the gateway.
"""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.exc import OperationalError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from backend import server_mode
from backend.mcp import folder_note
from backend.mcp.argument_check import UnknownArgumentsMiddleware
from backend.mcp.session import tool_session
from backend.mcp.tools import register_tools
from backend.models import Setting

MCP_ENABLED_KEY = "mcp_enabled"
DISABLED_MESSAGE = "Accès MCP désactivé : activez-le dans NovaCompte > Options > Assistants IA"
NOT_RUNNING_MESSAGE = "Serveur MCP non démarré : redémarrez NovaCompte"

argument_check = UnknownArgumentsMiddleware()
mcp_server = MCPServer(
    name="NovaCompte",
    instructions=folder_note.server_instructions(),
    # The folder note first: it wraps the refusal of the argument check too.
    middleware=[folder_note.FolderNoteMiddleware(), argument_check],
)
argument_check.bind(mcp_server)
register_tools(mcp_server)


def is_mcp_enabled() -> bool:
    """Read settings.mcp_enabled on every call; missing row or table means disabled."""
    try:
        with tool_session() as session:
            setting = session.get(Setting, MCP_ENABLED_KEY)
    except OperationalError:
        return False
    return setting is not None and setting.value == "true"


_LOCAL_HOSTS = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
_LOCAL_ORIGINS = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]


def _transport_security() -> TransportSecuritySettings | None:
    """Return the SDK DNS-rebinding settings for the current mode.

    Outside server mode: None, so the SDK keeps its own localhost-only protection. In server
    mode the declared host names (NEWMONEY_ALLOWED_HOSTS, with or without a port) and their
    https origins are accepted in addition to the local addresses, because the reverse proxy
    forwards the public Host header. Any other host or origin is still refused by the SDK.
    """
    if not server_mode.enabled():
        return None
    hosts = sorted(server_mode.allowed_hosts())
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_LOCAL_HOSTS + [value for h in hosts for value in (h, f"{h}:*")],
        allowed_origins=_LOCAL_ORIGINS + [f"https://{h}" for h in hosts],
    )


class McpGateway:
    """ASGI app in front of the SDK streamable HTTP app, honoring the on/off switch."""

    def __init__(self) -> None:
        self._app: Starlette | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer 503 with a French message when MCP is off or not started, else forward to the SDK app."""
        if scope["type"] != "http":
            return
        if not await run_in_threadpool(is_mcp_enabled):
            await JSONResponse({"detail": folder_note.with_folder(DISABLED_MESSAGE)}, status_code=503)(scope, receive, send)
            return
        if self._app is None:
            await JSONResponse({"detail": NOT_RUNNING_MESSAGE}, status_code=503)(scope, receive, send)
            return
        await self._app(scope, receive, send)

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        # A session manager can run only once, so build a fresh app per lifespan.
        """Run the SDK session manager for the lifetime of the web server."""
        app = mcp_server.streamable_http_app(
            streamable_http_path="/mcp", host="127.0.0.1", transport_security=_transport_security()
        )
        async with mcp_server.session_manager.run():
            self._app = app
            try:
                yield
            finally:
                if self._app is app:
                    self._app = None


gateway = McpGateway()
