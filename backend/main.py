"""FastAPI application: lifespan (MCP gateway, idle-lock and lifecycle watchers), error handlers, routers and static frontend."""

import asyncio
import contextlib
import logging
import math
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend import app_lifecycle, database, platforms, runtime, server_mode
from backend.database import DatabaseLocked
from backend.mcp.server import gateway
from backend.routers import accounts, app_presence, bank_sync, categories, classifier, dashboard, imports, market, mcp_info, payees, loans, persons, portfolio, reports, rules, settings, subscriptions, suggestions, summary, system, transactions, transfers, updates
from backend.routers import folders as folders_router
from backend.routers import security as security_router
from backend.routers import help as help_router
from backend.security.guard import SecurityMiddleware
from backend.security.headers import SecurityHeadersMiddleware
from backend.security import setup_token
from backend.security.proxy import TrustedProxyMiddleware
from backend.security.state import security_state
from backend.services import data_folder, update_check
from backend.services.errors import ServiceError
from backend.version import get_version


logger = logging.getLogger(__name__)

IDLE_CHECK_SECONDS = 30
idle_watcher_task: asyncio.Task | None = None
"""The idle-lock watcher of the running lifespan (kept so tests can check it is cancelled)."""
LIFECYCLE_CHECK_SECONDS = 2
"""Cadence of the "no page open" check: short, because the server stops 10 s after a page closes."""
lifecycle_watcher_task: asyncio.Task | None = None
"""The lifecycle watcher of the running lifespan, or None outside launcher mode."""


async def _watch_idle_lock() -> None:
    """Every IDLE_CHECK_SECONDS, lock the application if it has been idle for too long.

    The check runs in a worker thread so waiting for the state lock never blocks the event loop.
    An error in one check is logged and the loop keeps going, so the watcher never dies silently.
    """
    while True:
        await asyncio.sleep(IDLE_CHECK_SECONDS)
        try:
            await asyncio.to_thread(security_state.lock_if_idle)
        except Exception:
            logger.exception("Idle lock check failed")


async def _watch_app_lifecycle() -> None:
    """Every LIFECYCLE_CHECK_SECONDS, ask the server to stop once no NovaCompte page is open.

    The verdict is a cheap in-memory check (see backend.app_lifecycle), so it runs on the event
    loop. After a stop request the watcher ends: the launcher takes over from there. An error in
    one check is logged and the loop keeps going.
    """
    while True:
        await asyncio.sleep(LIFECYCLE_CHECK_SECONDS)
        try:
            if app_lifecycle.should_stop():
                logger.info("No NovaCompte page is open any more: stopping the server")
                runtime.request_stop()
                return
        except Exception:
            logger.exception("App lifecycle check failed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the runtime folders, run the MCP gateway, the idle-lock watcher and (launcher only) the lifecycle watcher.

    No database is opened here: the engine only exists once the application is unlocked. Cached
    statement analyses of a previous run are deleted (they are in clear).
    The runtime folders are only created inside a data folder that exists (never in place of
    a missing one). A database left in the code folder while another data folder is used is
    reported in the log. In server mode, a fresh install (state setup) gets its one-time setup
    token here, written to the log.
    """
    database.ensure_runtime_dirs()
    security_state.purge_import_cache()  # statements left in clear by a process that was killed
    data_folder.warn_if_legacy_data_ignored(database.DATA_ROOT)
    if server_mode.enabled() and security_state.status() == "setup":
        setup_token.issue()  # logged, never stored: the operator reads it in the container log
    global idle_watcher_task, lifecycle_watcher_task
    watchers = [idle_watcher_task := asyncio.create_task(_watch_idle_lock())]
    lifecycle_watcher_task = None
    if runtime.launcher_mode():
        app_lifecycle.reset()
        watchers.append(lifecycle_watcher_task := asyncio.create_task(_watch_app_lifecycle()))
    try:
        async with gateway.running():
            yield
    finally:
        for watcher in watchers:
            watcher.cancel()
        for watcher in watchers:
            with contextlib.suppress(asyncio.CancelledError):
                await watcher


# The documentation page is served by our own route (serve_api_docs), and there is no ReDoc.
app = FastAPI(title="NovaCompte", version=get_version(), lifespan=lifespan, docs_url=None, redoc_url=None)


@app.exception_handler(ServiceError)
def handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
    """Turn a domain error of the services into its HTTP status, with its message as detail.

    detail_fr is added when the French sentence is another one: the page shows it to a French reader.
    """
    content = {"detail": exc.message}
    if exc.message_fr and exc.message_fr != exc.message:
        content["detail_fr"] = exc.message_fr
    return JSONResponse(content, status_code=exc.status_code)


@app.exception_handler(DatabaseLocked)
def handle_database_locked(request: Request, exc: DatabaseLocked) -> JSONResponse:
    """Answer 423 to any request that needs the database while the application is locked."""
    return JSONResponse({"detail": "NovaCompte est verrouillé"}, status_code=423)


def _has_non_finite(value) -> bool:
    """Tell whether a value, or anything nested in its dicts, lists and tuples, is NaN or inf."""
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, dict):
        return any(_has_non_finite(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_non_finite(item) for item in value)
    return False


@app.exception_handler(RequestValidationError)
def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Return FastAPI's usual 422 body, minus an `input` that holds a non-finite number (and minus `input` and `ctx` on /bank-sync/*).

    Echoing NaN or inf would make the JSON encoding of the 422 response itself fail
    (HTTP 500). A missing field reports the whole object as its input, so the number can
    be nested: the check walks dicts and lists.
    """
    if request.url.path.startswith("/bank-sync/"):
        # A missing field reports the whole body as `input`, and the body of PUT
        # /bank-sync/config holds the private key: keep only where and what went wrong.
        errors = [{key: error[key] for key in ("loc", "msg", "type") if key in error} for error in exc.errors()]
    else:
        errors = [
            {key: value for key, value in error.items() if key != "input"}
            if _has_non_finite(error.get("input"))
            else error
            for error in exc.errors()
        ]
    return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)


app.include_router(accounts.router)
app.include_router(persons.router)
app.include_router(transactions.router)
app.include_router(categories.router)
app.include_router(imports.router)
app.include_router(transfers.router)
app.include_router(rules.router)
app.include_router(payees.router)
app.include_router(classifier.router)
app.include_router(reports.router)
app.include_router(summary.router)
app.include_router(dashboard.router)
app.include_router(settings.router)
app.include_router(system.router)
app.include_router(suggestions.router)
app.include_router(mcp_info.router)
app.include_router(security_router.router)
app.include_router(folders_router.router)
app.include_router(help_router.router)
app.include_router(app_presence.router)
app.include_router(market.router)
app.include_router(portfolio.router)
app.include_router(loans.router)
app.include_router(subscriptions.router)
app.include_router(bank_sync.router)
app.include_router(updates.router)

# Exact route, no Mount: a Mount would redirect /mcp to /mcp/ and break POSTs.
app.add_route("/mcp", gateway)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

# Browsers otherwise reuse cached scripts heuristically after an update, which can run new
# HTML with old JavaScript. "no-cache" keeps the cache but makes the browser revalidate each
# file (an ETag check answered 304 when unchanged), which costs little on a local network.
NO_CACHE_HEADERS = {"Cache-Control": "no-cache"}


@app.middleware("http")
async def revalidate_frontend_files(request: Request, call_next):
    """Mark the page and the static files as "revalidate before reuse" (see NO_CACHE_HEADERS)."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers.update(NO_CACHE_HEADERS)
    return response


app.add_middleware(app_lifecycle.RequestCounterMiddleware)
# Added last, so it is the outermost layer: a refused request never reaches a route.
app.add_middleware(SecurityMiddleware)
# Around the guard, so that its refusals carry the protective headers too.
app.add_middleware(SecurityHeadersMiddleware)
# Added after the guard: outermost of all. In server mode only the reverse proxy gets through,
# and the guard behind it sees the client address and scheme the proxy forwarded.
app.add_middleware(TrustedProxyMiddleware)


@app.get("/")
def serve_index() -> FileResponse:
    """Single page of the interface."""
    return FileResponse(FRONTEND_DIR / "index.html")


def serve_api_docs(request: Request) -> HTMLResponse:
    """Interactive API documentation, on the desktop only.

    Its page loads Swagger UI from a CDN: a server reachable from the internet must not run
    outside scripts next to the user's data, so it does not exist in server mode.
    """
    if server_mode.enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    return get_swagger_ui_html(openapi_url=app.openapi_url, title=app.title)


# A plain route, like FastAPI's own documentation pages: it is not part of the API.
app.add_route("/docs", serve_api_docs, include_in_schema=False)


@app.get("/retour-banque")
def serve_bank_return() -> FileResponse:
    """Page the bank sends the browser back to after the login (I-222).

    Free of the guard: a redirect from the bank's site arrives without the session cookie
    (SameSite=Strict). The page holds no data; its script keeps the address (with the
    one-time code) in the tab and opens the application, which finishes the connection
    once unlocked. Never cached, so the code does not linger in the browser cache.
    """
    return FileResponse(FRONTEND_DIR / "retour-banque.html", headers={"Cache-Control": "no-store"})


@app.get("/health")
def health_check() -> dict:
    """Liveness probe; gives the version shown in the interface and the "app" id the launcher looks for.

    "server_mode" (bool) lets the page hide what only makes sense on the Windows PC (explorer,
    local data folder, Claude Code CLI). "update_check" (bool) tells whether the "check for
    updates" button has a public repository to ask: the page shows the button only then.
    "source_url" is the page of the source code, or null while there is no public repository.
    "platform" ("windows", "mac" or "linux") lets the page name the right windows and buttons.
    """
    return {
        "status": "ok",
        "version": get_version(),
        "app": "new-money",
        "server_mode": server_mode.enabled(),
        "update_check": update_check.PUBLIC_REPO is not None,
        "source_url": update_check.source_url(),
        "platform": platforms.name(),
    }
