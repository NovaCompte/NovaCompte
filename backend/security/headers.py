"""ASGI middleware adding the protective response headers, in both modes.

No page of NovaCompte is meant to be framed, guessed as another content type, or named to
another site in a Referer (the bank return address carries a one-time code). The referrer
policy is same-origin, not no-referrer: with the latter the Fetch standard makes a browser send
"Origin: null" with a beacon, which the guard refuses, and the closing of the last window would
go unnoticed. Scripts may only come from the application's own files (no inline script, no
eval, no CDN); the one exception is the API documentation page of the desktop application,
which FastAPI builds from a CDN and which does not exist in server mode. HSTS is sent only in
server mode, for a request the trusted reverse proxy reports as HTTPS.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend import server_mode

DOCS_PATH = "/docs"
SCRIPT_POLICY = "script-src 'self'"
HSTS_VALUE = "max-age=31536000"
"""One year, this host name only (no includeSubDomains: other services may share the domain)."""

SECURITY_HEADERS = {
    "Content-Security-Policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


def _headers_for(scope: Scope) -> dict[str, str]:
    """Return the headers of the answer to this request (see the module docstring)."""
    headers = dict(SECURITY_HEADERS)
    if scope["path"] != DOCS_PATH or server_mode.enabled():
        headers["Content-Security-Policy"] += f"; {SCRIPT_POLICY}"
    if scope.get("scheme") == "https" and _behind_proxy():
        headers["Strict-Transport-Security"] = HSTS_VALUE
    return headers


def _behind_proxy() -> bool:
    """Tell whether the server mode has a trusted proxy, the only one whose word on HTTPS counts."""
    try:
        return bool(server_mode.trusted_proxies())  # empty outside server mode
    except ValueError:
        return False


class SecurityHeadersMiddleware:
    """Pure ASGI middleware that sets the protective headers on every http answer, refusals included."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap app."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Add the headers when the response starts."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            """Forward message, adding the headers to the start of the response."""
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(_headers_for(scope))
            await send(message)

        await self.app(scope, receive, send_with_headers)
