"""When to stop the server because no NovaCompte page is open (launcher mode only).

Each open page has its own random id and sends it with a presence signal (POST /app/heartbeat)
every 20 s, and with a closing signal (POST /app/closing, from pagehide) when it goes away.
The server keeps the live pages (id and last signal time), so closing one of two windows never
stops it. The decision lives here, with an injectable clock:

- 10 s after the last known page was removed by its closing signal and no page showed up since
  (a reload sends the old page's closing and the new page's heartbeat within that time), unless
  the launcher asks the user instead (enable_close_prompt, see below);
- when every page has been silent for 3 min (browser killed, tab asleep: browsers slow
  background timers down to once a minute, hence not less); a page silent that long is dropped;
- never while an HTTP request is in progress (an import, a conversion, a backup: the stop
  waits for it, then follows at the next check);
- never within 5 min of an accepted MCP call (Claude Code may work with no window open).

With the close prompt enabled (the launcher shows a notification area icon), the last window
closed is not a stop: 3 s after it (CLOSE_PROMPT_SECONDS, enough for a reload to send its
heartbeat), take_close_prompt answers true once and the launcher asks the user whether to quit
NovaCompte or keep it in the background. Nothing stops while the question is open. The answer
(close_prompt_answered) either quits, or keeps the server up with no page, without the 3 minute
rule, until a page comes back (the icon's "Ouvrir NovaCompte"); the idle lock still applies.

The Mac application calls stay_open instead: its window is hidden rather than closed, and nothing
stops the server before the user quits.

Outside the launcher (NEWMONEY_LAUNCHER unset, as under start.bat) should_stop is always
false: the console window is what the developer closes.
"""

import logging
import threading
import time
from typing import Callable

from starlette.types import ASGIApp, Receive, Scope, Send

from backend import runtime

logger = logging.getLogger(__name__)

CLOSING_GRACE_SECONDS = 10.0
"""Delay after the last page closed before the server stops, unless a page shows up again."""
CLOSE_PROMPT_SECONDS = 3.0
"""Delay after the last page closed before the launcher asks whether to quit (close prompt enabled)."""
NO_SIGNAL_SECONDS = 180.0
"""A page silent for this long is dropped; with no page left and no closing, the server stops."""
MCP_GRACE_SECONDS = 300.0
"""An accepted MCP call this recent keeps the server running."""
MAX_PAGES = 50
"""Most pages tracked at once: past it the oldest is dropped, so a buggy client cannot grow memory."""

PRESENCE_PATHS = frozenset({"/app/heartbeat", "/app/closing"})
"""The presence routes themselves: never counted as requests in progress."""
MCP_PATH = "/mcp"


class AppLifecycle:
    """The pages open, the other signals received so far, and the verdict they give (thread-safe)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Start as if a signal had just arrived: a window that never opens still ends in 3 min."""
        self.clock = clock
        self._lock = threading.Lock()
        self._pages: dict[str, float] = {}
        """Page id to the time of its last heartbeat, oldest signal first."""
        self._last_signal = clock()
        """The time of the last heartbeat of any page, or of the start."""
        self._empty_since: float | None = None
        """When the last page was removed by its closing signal; None while a page is known or none ever closed."""
        self._last_mcp: float | None = None
        self._in_flight = 0
        self._prompt_on_close = False
        """Set by the launcher (enable_close_prompt): the last window closed asks instead of stopping."""
        self._prompting = False
        """The question is on screen: no stop until it is answered."""
        self._background = False
        """The user kept NovaCompte running with no window: no automatic stop until a page comes back."""
        self._stay_open = False
        """Mac application (stay_open): only the user ends NovaCompte."""

    def enable_close_prompt(self) -> None:
        """Ask the user (take_close_prompt) instead of stopping when the last window closes.

        The launcher calls it once its server answers, hence after the reset of the server start.
        """
        with self._lock:
            self._prompt_on_close = True

    def stay_open(self) -> None:
        """Never stop by itself, with or without a page: the window belongs to the launcher, which ends NovaCompte.

        As for enable_close_prompt, to call once the server answers.
        """
        with self._lock:
            self._stay_open = True

    def reset(self) -> None:
        """Forget every signal, request and answer (close prompt disabled), and start the 3 minute wait from now (server start)."""
        with self._lock:
            self._pages.clear()
            self._last_signal = self.clock()
            self._empty_since = None
            self._last_mcp = None
            self._in_flight = 0
            self._prompt_on_close = False
            self._prompting = False
            self._background = False
            self._stay_open = False

    def note_heartbeat(self, page_id: str) -> None:
        """Page page_id is open: record it (the oldest page is dropped past MAX_PAGES) and cancel a pending stop."""
        with self._lock:
            now = self.clock()
            self._pages.pop(page_id, None)
            self._pages[page_id] = now
            while len(self._pages) > MAX_PAGES:
                del self._pages[next(iter(self._pages))]
            self._last_signal = now
            self._empty_since = None
            self._background = False

    def note_closing(self, page_id: str) -> None:
        """Page page_id is going away: forget it. When no page is left, the server stops in 10 s unless one shows up."""
        with self._lock:
            now = self.clock()
            self._drop_silent_pages(now)
            self._pages.pop(page_id, None)
            if not self._pages and self._empty_since is None:
                self._empty_since = now

    def _drop_silent_pages(self, now: float) -> None:
        """Forget the pages silent for NO_SIGNAL_SECONDS (the caller holds the lock)."""
        for page_id in [page for page, seen in self._pages.items() if now - seen >= NO_SIGNAL_SECONDS]:
            del self._pages[page_id]

    def note_mcp_call(self) -> None:
        """An MCP call was accepted: no stop for the next 5 minutes."""
        with self._lock:
            self._last_mcp = self.clock()

    def request_started(self) -> None:
        """An HTTP request (other than a presence signal) begins."""
        with self._lock:
            self._in_flight += 1

    def request_finished(self) -> None:
        """An HTTP request ends; an end without a start is logged and the count stays at zero."""
        with self._lock:
            if self._in_flight == 0:
                logger.warning("A request ended without a matching start: the in-progress count stays at 0")
                return
            self._in_flight -= 1

    def has_open_page(self) -> bool:
        """Tell whether a page is open: it sent a heartbeat, no closing since, and was not silent for 3 min."""
        with self._lock:
            self._drop_silent_pages(self.clock())
            return bool(self._pages)

    def take_close_prompt(self, now: float | None = None) -> bool:
        """Tell, once, that the last window closed 3 s ago and the user must be asked whether to quit.

        True only under the launcher with the close prompt enabled, no page open, and no
        question already on screen; the question then counts as open until close_prompt_answered.
        """
        if not runtime.launcher_mode():
            return False
        now = self.clock() if now is None else now
        with self._lock:
            if not self._prompt_on_close or self._prompting or self._background:
                return False
            self._drop_silent_pages(now)
            if self._pages or self._empty_since is None or now - self._empty_since < CLOSE_PROMPT_SECONDS:
                return False
            self._prompting = True
            return True

    def close_prompt_answered(self, keep_running: bool) -> None:
        """The question is closed: keep_running leaves the server up with no page until one comes back."""
        with self._lock:
            self._prompting = False
            self._empty_since = None
            self._last_signal = self.clock()
            self._background = keep_running

    def should_stop(self, now: float | None = None) -> bool:
        """Tell whether the server must stop now (always false outside launcher mode)."""
        if not runtime.launcher_mode():
            return False
        now = self.clock() if now is None else now
        with self._lock:
            if self._stay_open or self._prompting or self._background:
                return False
            if self._in_flight > 0:
                return False
            if self._last_mcp is not None and now - self._last_mcp < MCP_GRACE_SECONDS:
                return False
            self._drop_silent_pages(now)
            if self._pages:
                return False
            if self._empty_since is not None:
                # With the close prompt, the last window closed is the user's call (take_close_prompt).
                return not self._prompt_on_close and now - self._empty_since >= CLOSING_GRACE_SECONDS
            return now - self._last_signal >= NO_SIGNAL_SECONDS


lifecycle = AppLifecycle()
"""The process-wide instance the routes, the guard, the middleware and the watcher share."""


def note_heartbeat(page_id: str) -> None:
    """See AppLifecycle.note_heartbeat."""
    lifecycle.note_heartbeat(page_id)


def note_closing(page_id: str) -> None:
    """See AppLifecycle.note_closing."""
    lifecycle.note_closing(page_id)


def note_mcp_call() -> None:
    """See AppLifecycle.note_mcp_call."""
    lifecycle.note_mcp_call()


def request_started() -> None:
    """See AppLifecycle.request_started."""
    lifecycle.request_started()


def request_finished() -> None:
    """See AppLifecycle.request_finished."""
    lifecycle.request_finished()


def has_open_page() -> bool:
    """See AppLifecycle.has_open_page."""
    return lifecycle.has_open_page()


def should_stop(now: float | None = None) -> bool:
    """See AppLifecycle.should_stop."""
    return lifecycle.should_stop(now)


def reset() -> None:
    """See AppLifecycle.reset."""
    lifecycle.reset()


def stay_open() -> None:
    """See AppLifecycle.stay_open."""
    lifecycle.stay_open()


def enable_close_prompt() -> None:
    """See AppLifecycle.enable_close_prompt."""
    lifecycle.enable_close_prompt()


def take_close_prompt(now: float | None = None) -> bool:
    """See AppLifecycle.take_close_prompt."""
    return lifecycle.take_close_prompt(now)


def close_prompt_answered(keep_running: bool) -> None:
    """See AppLifecycle.close_prompt_answered."""
    lifecycle.close_prompt_answered(keep_running)


def _is_counted(scope: Scope) -> bool:
    """Tell whether an http request counts as "in progress": not a presence signal, not an MCP stream.

    A GET or DELETE on /mcp is the SDK's long-lived event stream, which can stay open for as
    long as a client is connected; it would keep the server up forever. MCP activity is
    covered by note_mcp_call instead. A POST on /mcp (a tool call) is counted.
    """
    if scope["path"] in PRESENCE_PATHS:
        return False
    return not (scope["path"] == MCP_PATH and scope.get("method") != "POST")


class RequestCounterMiddleware:
    """Pure ASGI middleware that counts the HTTP requests in progress (see should_stop)."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap app."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Count the request from its start to the end of its response, even when it fails."""
        if scope["type"] != "http" or not _is_counted(scope):
            await self.app(scope, receive, send)
            return
        request_started()
        try:
            await self.app(scope, receive, send)
        finally:
            request_finished()
