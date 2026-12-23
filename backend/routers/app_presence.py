"""Presence signals of the open NovaCompte pages (/app/heartbeat, /app/closing).

Each carries the random id of its page, as a small JSON body {"id": "..."}: a missing or
malformed id is a 422. They only feed backend.app_lifecycle, which stops the server under the
launcher once no page is open. In server mode (Docker) the server never stops when pages close: both
routes then answer 204 without any loopback check and note nothing. Both routes are free (no session: the lock screen sends them too), answered only to
this computer, and never touch the idle-lock deadline: a page left open does not stay unlocked.
"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend import app_lifecycle, server_mode
from backend.security.guard import is_loopback_address

router = APIRouter(prefix="/app", tags=["app"])

LOCAL_ONLY_MESSAGE = "Cette action n'est possible que depuis l'ordinateur qui fait tourner NovaCompte"


class PresenceSignal(BaseModel):
    """Body of a presence signal: the id the page drew at load (1 to 64 letters, digits and hyphens)."""

    id: str = Field(pattern=r"^[A-Za-z0-9-]{1,64}$")


def _require_local_client(request: Request) -> None:
    """Raise HTTPException(403) unless the request comes from this computer (a loopback address)."""
    if not is_loopback_address(request.client.host if request.client else None):
        raise HTTPException(status_code=403, detail=LOCAL_ONLY_MESSAGE)


@router.post("/heartbeat", status_code=204)
def heartbeat(signal: PresenceSignal, request: Request) -> None:
    """A page is open (locked or not): record it and cancel a pending stop (a no-op in server mode)."""
    if server_mode.enabled():
        return
    _require_local_client(request)
    app_lifecycle.note_heartbeat(signal.id)


@router.post("/closing", status_code=204)
def closing(signal: PresenceSignal, request: Request) -> None:
    """A page is closing: if it was the last one, the server stops in 10 s unless a page sends a heartbeat first (a no-op in server mode)."""
    if server_mode.enabled():
        return
    _require_local_client(request)
    app_lifecycle.note_closing(signal.id)
