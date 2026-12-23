"""ASGI guard in front of every data route.

A request is refused with 423 while the application is locked, and with 401 when it is
unlocked but the browser holds no valid session cookie. A short list of paths stays open:
the page, the static files, /health, the routes that open or inspect the lock itself and the
presence signals of the open pages (/app/heartbeat, /app/closing, which only the route itself
restricts to this computer), and /retour-banque, the page a bank sends the browser back to
(without the session cookie, which is SameSite=Strict): it holds no data and only hands its
address to the application page.
The MCP gateway (/mcp) cannot hold a cookie: it is judged by a bearer token instead (see
authorize). State-changing requests carrying an Origin that is not the server's own are refused (403),
so another website cannot drive the open routes from a visitor's browser. Outside /mcp (whose
SDK checks Host itself), a Host header that is neither localhost, an IP literal, this
computer's name nor (in server mode only) a name declared in NEWMONEY_ALLOWED_HOSTS is refused (400): a page served under another name that resolves to this
server (DNS rebinding) cannot reach it. The guard only decides; it never extends the idle
deadline (only the activity route and accepted MCP calls do). An accepted MCP call is also
noted for the "no page open" stop (backend.app_lifecycle).

Anything sent without a session is bounded before it is read: the two first-run upload routes
(UPLOAD_PATHS) are refused here when they could not succeed, when the file is above
MAX_UPLOAD_BYTES or when the disks cannot hold it, and every other open route takes
at most MAX_OPEN_BODY_BYTES (413 beyond). The idle deadline is enforced at each request, not
only by the periodic watcher.
"""

import hmac
import ipaddress
import shutil
import socket
import tempfile
from typing import NamedTuple
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend import app_lifecycle, database, server_mode
from backend.database import DatabaseLocked
from backend.mcp.folder_note import with_folder
from backend.security import mcp_usage, setup_token
from backend.security.mcp_token import accepted_hashes, hash_token
from backend.security.state import security_state
from backend.services.mny_rebuild import import_running

SESSION_COOKIE = "nm_session"
LOCKED_MESSAGE = "NovaCompte est verrouillé"
SESSION_EXPIRED_MESSAGE = "Session expirée : déverrouillez NovaCompte"
FOREIGN_ORIGIN_MESSAGE = "Requête refusée : elle ne vient pas de NovaCompte"
MCP_LOCKED_MESSAGE = "NovaCompte est verrouillé : déverrouillez l'application"
MCP_NO_TOKEN_MESSAGE = "Aucun jeton : créez-en un dans NovaCompte > Options > Assistants IA"
MCP_INVALID_TOKEN_MESSAGE = "Jeton MCP invalide"
BAD_HOST_MESSAGE = "Adresse non autorisée"
LOCAL_HOST_NAMES = frozenset({"localhost", socket.gethostname().lower()})
"""Names accepted in the Host header besides IP literals: localhost and this computer's name (lowercase)."""
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
WEBSOCKET_POLICY_VIOLATION = 1008
GUARDED_SCOPE_TYPES = ("http", "websocket")

FREE_PATHS = frozenset(
    {
        "/",
        "/health",
        "/security/status",
        "/security/data-dir",
        "/security/data-dir/reset",
        "/security/folders",
        "/security/folders/open",
        "/security/pick-folder",
        "/security/setup",
        "/security/unlock",
        "/security/recover",
        "/security/import-existing",
        "/security/restore-export",
        "/security/lock",
        "/app/heartbeat",
        "/app/closing",
        "/retour-banque",
    }
)
"""Paths answered without a session, whatever the lock state."""
FREE_PREFIXES = ("/static/",)
MONEY_IMPORT_STATE_PATH = "/imports/money/available"
"""The one data route answered while a Money import has the database out (see open_during_money_import)."""
MCP_PATH = "/mcp"
"""The MCP gateway: no session cookie, a bearer token instead."""
UPLOAD_PATHS = frozenset({"/security/import-existing", "/security/restore-export"})
"""The open routes that receive a file (first run only), judged before the file is read."""
MAX_OPEN_BODY_BYTES = 64 * 1024
"""Largest body an open route (other than UPLOAD_PATHS) accepts: they take a few short fields."""
BODY_TOO_LARGE_MESSAGE = "Requête trop volumineuse"
MAX_UPLOAD_BYTES = 2 * 1024**3
"""Largest first-run upload: far above a real export (a base of 30 000 operations weighs a few MB)."""
UPLOAD_SPACE_MARGIN_BYTES = 64 * 1024**2
"""Free space left on top of what an upload needs."""
UPLOAD_TOO_LARGE_MESSAGE = "Fichier trop volumineux : NovaCompte accepte au plus 2 Go"
UPLOAD_LENGTH_REQUIRED_MESSAGE = "La taille du fichier envoyé n'est pas annoncée : envoi refusé"
UPLOAD_NO_SPACE_MESSAGE = "Espace disque insuffisant pour recevoir ce fichier : libérez de la place puis réessayez"
SETUP_TOKEN_MESSAGE = (
    "Jeton d'installation absent ou faux : il est affiché dans le journal du serveur (docker compose logs)"
)
ALREADY_CONFIGURED_MESSAGE = "NovaCompte est déjà configuré"


class Refusal(NamedTuple):
    """Why a request is refused: the HTTP status and the French message sent as the JSON detail."""

    status: int
    detail: str


FOREIGN_ORIGIN = Refusal(403, FOREIGN_ORIGIN_MESSAGE)
BAD_HOST = Refusal(400, BAD_HOST_MESSAGE)
LOCKED = Refusal(423, LOCKED_MESSAGE)
SESSION_EXPIRED = Refusal(401, SESSION_EXPIRED_MESSAGE)


def _is_free(path: str) -> bool:
    """Tell whether path needs neither a session nor a token (see the module docstring)."""
    return path in FREE_PATHS or path.startswith(FREE_PREFIXES)


def open_during_money_import(token: str | None) -> bool:
    """Tell whether this browser stays unlocked although a Money import has taken the database out.

    The import's swap takes the engine away for the whole rebuild (seconds to minutes) but keeps
    the key and the sessions: the application is not locked. A browser holding a live session
    (token, the session cookie) may then read the import's state (MONEY_IMPORT_STATE_PATH) and
    /security/status says unlocked to it, so a page whose answer was lost waits for the end
    instead of showing the lock screen. Without a live session nothing changes (a lock during the
    import ends the sessions, so the answer is then 423 again). Reads no database.
    """
    return import_running() and security_state.is_session_valid(token)


def _header(scope: Scope, name: bytes) -> str | None:
    """Return the value of the request header name (lowercase bytes), or None when absent."""
    for key, value in scope["headers"]:
        if key == name:
            return value.decode("latin-1")
    return None


def is_loopback_address(host: str | None) -> bool:
    """Tell whether host is a loopback IP literal (127.0.0.0/8, ::1, or 127.x mapped in IPv6).

    Names are never loopback here, not even "localhost": the value is the client address of
    the connection, which the server always reports as an IP literal.
    """
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


def _host_name(host_header: str) -> str | None:
    """Return the lowercase host part of a Host header ("[::1]:8000" gives "::1"), or None when malformed.

    The optional port must be all ASCII digits: anything else after the host part makes the
    header malformed. The name itself is judged by the caller.
    """
    value = host_header.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        if end < 0:
            return None
        name, rest = value[1:end], value[end + 1:]
    else:
        name, separator, port = value.partition(":")
        rest = separator + port
    if rest and not (rest.startswith(":") and rest[1:].isascii() and rest[1:].isdigit()):
        return None
    return name or None


def _is_allowed_host(scope: Scope) -> bool:
    """Tell whether the Host header names this server: localhost, an IP literal, this computer's name or a declared server name.

    The declared names (server_mode.allowed_hosts) are empty outside server mode.

    The comparison ignores case and port. A request without Host header (HTTP/1.0, test
    scopes) passes: a browser, the only way to a rebinding attack, always sends one.
    """
    host = _header(scope, b"host")
    if host is None:
        return True
    name = _host_name(host)
    if name is None or "%" in name:  # no browser sends an IPv6 zone, and it is free text (C-188)
        return False
    if name in LOCAL_HOST_NAMES or name in server_mode.allowed_hosts():
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def _is_foreign_origin(scope: Scope) -> bool:
    """Tell whether an unsafe request carries an Origin header that does not match its Host header.

    Hosts are compared as host:port, scheme left out. No Origin header (command line, MCP
    clients) is not foreign; "null" and an absent Host with an Origin are.
    """
    if scope["type"] != "http" or scope.get("method") not in UNSAFE_METHODS:
        return False
    origin = _header(scope, b"origin")
    if origin is None:
        return False
    host = _header(scope, b"host")
    return host is None or urlsplit(origin).netloc.lower() != host.lower()


def _bearer_token(scope: Scope) -> str | None:
    """Return the token of an "Authorization: Bearer <token>" header (scheme case-insensitive), or None."""
    value = _header(scope, b"authorization")
    if value is None:
        return None
    scheme, _, token = value.partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


def _authorize_mcp(scope: Scope) -> Refusal | None:
    """Judge a request to the MCP gateway: unlocked, a token created, and the right token presented.

    The refusal is 423 when locked (checked first: the token hashes are read with the
    database), 401 when no token is accepted (accepted_hashes empty), and 401 for a missing or
    wrong token. Each client (Claude Code, Claude Desktop, the other assistants) has its own token; the presented one
    is compared in constant time with every accepted hash (computer and folder, see mcp_token). Only an accepted call pushes the idle deadline back.
    Accepted calls (with the client whose token matched) and token refusals are noted with the
    User-Agent (mcp_usage), so the Options tab can show which client still holds an old token.
    """
    if security_state.status() != "unlocked":
        return Refusal(423, with_folder(MCP_LOCKED_MESSAGE))
    try:
        stored_hashes = accepted_hashes()
    except DatabaseLocked:  # locked between the status check and the read
        return Refusal(423, with_folder(MCP_LOCKED_MESSAGE))
    client = _header(scope, b"user-agent")
    if not stored_hashes:
        mcp_usage.record_refusal(client, MCP_NO_TOKEN_MESSAGE)
        return Refusal(401, with_folder(MCP_NO_TOKEN_MESSAGE))
    token = _bearer_token(scope)
    presented_hash = (hash_token(token) if token else "").encode()
    matched = None
    # Every stored hash is compared, without stopping at the first match, to keep the time constant.
    for name, stored_hash in stored_hashes:
        if hmac.compare_digest(presented_hash, stored_hash.encode()) and token:
            matched = name
    if matched is None:
        mcp_usage.record_refusal(client, MCP_INVALID_TOKEN_MESSAGE)
        return Refusal(401, with_folder(MCP_INVALID_TOKEN_MESSAGE))
    mcp_usage.record_use(client, matched)
    security_state.touch()
    app_lifecycle.note_mcp_call()
    return None


def _authorize_upload(scope: Scope) -> Refusal | None:
    """Judge a first-run upload before its body is read.

    The framework reads (and writes to disk) a whole multipart body before the route runs, so
    the route's own checks come too late: anyone reaching the server could fill its disk. The
    one-time setup token is required in server mode, then the setup state in every mode. The
    route checks both again. The announced size is then bounded and compared with the free
    space: the file is first spooled to the temporary folder, then copied (and unpacked) into
    the data folder. A body without announced size cannot be judged and is refused; browsers
    always send it.
    """
    if server_mode.enabled() and not setup_token.is_valid(_header(scope, setup_token.HEADER.lower().encode())):
        return Refusal(403, SETUP_TOKEN_MESSAGE)
    if security_state.status() != "setup":
        return Refusal(409, ALREADY_CONFIGURED_MESSAGE)
    declared = _header(scope, b"content-length")
    if declared is None or not declared.isdigit():
        return Refusal(411, UPLOAD_LENGTH_REQUIRED_MESSAGE)
    size = int(declared)
    if size > MAX_UPLOAD_BYTES:
        return Refusal(413, UPLOAD_TOO_LARGE_MESSAGE)
    if not _has_room(tempfile.gettempdir(), size) or not _has_room(database.DATA_ROOT, 2 * size):
        return Refusal(507, UPLOAD_NO_SPACE_MESSAGE)
    return None


def _has_room(folder, size: int) -> bool:
    """Tell whether the disk of folder has size bytes free, plus a margin; True when it cannot be asked."""
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return True  # the write itself will tell
    return free >= size + UPLOAD_SPACE_MARGIN_BYTES


def authorize(scope: Scope) -> Refusal | None:
    """Return the Refusal (status and French message) for this request, or None when it may proceed.

    http and websocket scopes are judged; other scope types (lifespan) are left alone. Outside
    /mcp, a Host header that does not name this server is 400 whatever the path. A foreign
    Origin on an unsafe method is 403 whatever the path. /mcp needs a bearer token, every
    other non-free path an unlocked state and a valid session cookie; the Money import's state
    route also passes while an import has the database out (open_during_money_import).
    """
    if scope["type"] not in GUARDED_SCOPE_TYPES:
        return None
    # The watcher only looks every few seconds, and not at all while the computer sleeps.
    security_state.lock_if_idle()
    if scope["path"] != MCP_PATH and not _is_allowed_host(scope):
        return BAD_HOST
    if _is_foreign_origin(scope):
        return FOREIGN_ORIGIN
    if scope["path"] == MCP_PATH:
        return _authorize_mcp(scope)
    if scope["path"] in UPLOAD_PATHS:
        return _authorize_upload(scope)
    if _is_free(scope["path"]):
        return None
    if security_state.status() != "unlocked":
        token = HTTPConnection(scope).cookies.get(SESSION_COOKIE)
        if scope["path"] != MONEY_IMPORT_STATE_PATH or not open_during_money_import(token):
            return LOCKED
    if not security_state.is_session_valid(HTTPConnection(scope).cookies.get(SESSION_COOKIE)):
        return SESSION_EXPIRED
    return None


def _takes_bounded_body(scope: Scope) -> bool:
    """Tell whether this request sends a body to a route open without session that expects a few fields."""
    return (
        scope["type"] == "http"
        and scope.get("method") in UNSAFE_METHODS
        and _is_free(scope["path"])
        and scope["path"] not in UPLOAD_PATHS
    )


async def _read_bounded(scope: Scope, receive: Receive) -> Receive | None:
    """Read the body up to MAX_OPEN_BODY_BYTES and return a receive that replays it; None when it is larger.

    The announced length is refused at once; a body without one (chunked) is counted as it arrives.
    """
    declared = _header(scope, b"content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_OPEN_BODY_BYTES:
        return None
    body = bytearray()
    message = await receive()
    while message["type"] == "http.request":
        body += message.get("body", b"")
        if len(body) > MAX_OPEN_BODY_BYTES:
            return None
        if not message.get("more_body", False):
            break
        message = await receive()
    replay = [message if message["type"] != "http.request" else {"type": "http.request", "body": bytes(body)}]

    async def replayed() -> dict:
        """Give the buffered body once, then whatever the connection sends next."""
        return replay.pop() if replay else await receive()

    return replayed


async def _no_body() -> dict:
    """Receive of an answer sent without reading the rest of the request."""
    return {"type": "http.disconnect"}


class SecurityMiddleware:
    """Pure ASGI middleware that applies authorize() to each request."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap app."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer the refusal with a French JSON body (close a websocket), or pass the request on.

        An open route's body is bounded first (413), see _read_bounded.

        authorize runs in a worker thread because the state lock may be held for a while
        by an unlock in progress, which must not stall the event loop.
        """
        refusal = await run_in_threadpool(authorize, scope) if scope["type"] in GUARDED_SCOPE_TYPES else None
        if refusal is None:
            if _takes_bounded_body(scope):
                receive = await _read_bounded(scope, receive)
                if receive is None:
                    await JSONResponse({"detail": BODY_TOO_LARGE_MESSAGE}, status_code=413)(scope, _no_body, send)
                    return
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": WEBSOCKET_POLICY_VIOLATION})
            return
        await JSONResponse({"detail": refusal.detail}, status_code=refusal.status)(scope, receive, send)
