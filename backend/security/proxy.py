"""ASGI middleware that lets only the trusted reverse proxy talk to the server (server mode).

In the Docker server mode, uvicorn runs with proxy_headers disabled, so scope["client"] is the
real TCP peer. This middleware is the only place that believes X-Forwarded-For and
X-Forwarded-Proto, and only when the peer is a trusted proxy (backend.server_mode). Every other
peer is refused with 403, except the container's own health check (loopback peer, path
/health). It is added last in backend.main, hence outermost: the route guard behind it sees
the rewritten client address and scheme.

Outside the server mode, or with no trusted proxy configured, it does nothing.
"""

import ipaddress

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend import server_mode
from backend.security.guard import GUARDED_SCOPE_TYPES, WEBSOCKET_POLICY_VIOLATION, is_loopback_address

PROXY_ONLY_MESSAGE = "Accès direct refusé : passez par l'adresse du serveur"
HEALTH_PATH = "/health"
_SCHEMES = {
    "http": {"http": "http", "https": "https"},
    "websocket": {"http": "ws", "https": "wss", "ws": "ws", "wss": "wss"},
}
"""X-Forwarded-Proto value to the ASGI scheme, per scope type (a websocket also accepts ws and wss as is)."""


def _header_values(scope: Scope, name: bytes) -> list[str]:
    """Return every value of the request header name (lowercase bytes), in order of appearance."""
    return [value.decode("latin-1") for key, value in scope["headers"] if key == name]


def _forwarded_client(scope: Scope) -> str | None:
    """Return the client address named by X-Forwarded-For, or None when the header is absent.

    The rightmost entry that is not itself a trusted proxy wins: entries to its right were
    added by our own proxies, entries to its left are whatever the client chose to claim. When
    every entry is a trusted proxy, the leftmost one is used. Raises ValueError when an entry
    is not an IP literal, or is a loopback address: a device must never be able to pass for the
    server itself.
    """
    entries = [
        part.strip() for value in _header_values(scope, b"x-forwarded-for") for part in value.split(",") if part.strip()
    ]
    if not entries:
        return None
    chosen = next((entry for entry in reversed(entries) if not server_mode.is_trusted_proxy(entry)), entries[0])
    ipaddress.ip_address(chosen)  # ValueError on anything that is not an IP literal
    if is_loopback_address(chosen):
        raise ValueError("loopback forwarded address")
    return chosen


def _forwarded_scheme(scope: Scope) -> str | None:
    """Return the ASGI scheme from X-Forwarded-Proto (its last entry), or None when absent or unknown."""
    values = [
        part.strip().lower()
        for value in _header_values(scope, b"x-forwarded-proto")
        for part in value.split(",")
        if part.strip()
    ]
    return _SCHEMES[scope["type"]].get(values[-1]) if values else None


class TrustedProxyMiddleware:
    """Pure ASGI middleware: only the trusted reverse proxy reaches the application."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap app."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Rewrite client and scheme for a trusted proxy, let the health check through, refuse the rest.

        An unreadable proxy list refuses everything (fail closed) instead of raising.
        """
        if scope["type"] not in GUARDED_SCOPE_TYPES or not server_mode.enabled():
            await self.app(scope, receive, send)
            return
        try:
            proxies = server_mode.trusted_proxies()
        except ValueError:
            await self._refuse(scope, receive, send)
            return
        if not proxies:
            await self.app(scope, receive, send)
            return
        peer = (scope.get("client") or (None, 0))[0]
        if server_mode.is_trusted_proxy(peer):
            try:
                client = _forwarded_client(scope)
            except ValueError:
                await self._refuse(scope, receive, send)
                return
            scope = dict(scope)  # never mutate the server's own scope in place
            if client is not None:
                scope["client"] = (client, 0)
            scheme = _forwarded_scheme(scope)
            if scheme is not None:
                scope["scheme"] = scheme
            await self.app(scope, receive, send)
            return
        if is_loopback_address(peer) and scope["path"] == HEALTH_PATH:
            await self.app(scope, receive, send)
            return
        await self._refuse(scope, receive, send)

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send) -> None:
        """Answer 403 with the French message (close 1008 for a websocket)."""
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": WEBSOCKET_POLICY_VIOLATION})
            return
        await JSONResponse({"detail": PROXY_ONLY_MESSAGE}, status_code=403)(scope, receive, send)
