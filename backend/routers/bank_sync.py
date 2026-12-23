"""REST routes of the bank connection (/bank-sync): the Banques tab, its bank logos and the fetch of a linked account.

Thin wrappers around services.bank_sync. Nothing here reaches Enable Banking by itself: only
the routes that name an action (banks, sessions, config, fetch) do, on a user click. Enable
Banking failures surface as 502 (it refused) or 503 (unreachable), never as 401 or 423, which
the frontend reads as "locked" (see services.bank_api). No answer carries the private key.
Routes are plain `def`: FastAPI runs them in its thread pool, so a slow bank does not block
the event loop.
"""

from fastapi import APIRouter, Depends, Response
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import BankConfigWrite, BankFetch, BankLinkWrite, BankSessionComplete, BankSessionStart
from backend.services import bank_sync

router = APIRouter(prefix="/bank-sync", tags=["bank-sync"])


@router.get("/status")
def get_status(session: Session = Depends(get_db_session)) -> dict:
    """Configuration and authorized connections with their accounts, from the database only."""
    return bank_sync.status(session)


@router.put("/config")
def put_config(payload: BankConfigWrite, session: Session = Depends(get_db_session)) -> dict:
    """Verify the application with Enable Banking, then store it; return what to check about it."""
    return bank_sync.save_config(session, payload.application_id, payload.private_key_pem)


@router.delete("/config", status_code=204)
def delete_config(session: Session = Depends(get_db_session)) -> Response:
    """Forget the application, every connection and every link."""
    bank_sync.delete_config(session)
    return Response(status_code=204)


@router.get("/banks")
def get_banks(country: str = "FR", session: Session = Depends(get_db_session)) -> dict:
    """Banks of a country offering account information, and the registered return addresses."""
    return bank_sync.list_banks(session, country)


@router.post("/sessions")
def start_session(payload: BankSessionStart, session: Session = Depends(get_db_session)) -> dict:
    """Ask the bank for a read consent; return the page to open and the return address used."""
    return bank_sync.start_connection(session, payload.bank, payload.country, payload.redirect_url)


@router.post("/sessions/complete")
def complete_session(payload: BankSessionComplete, session: Session = Depends(get_db_session)) -> dict:
    """Finish a connection from the pasted return address; return the full status."""
    return bank_sync.complete_connection(session, payload.returned_url)


@router.delete("/sessions/{connection_id}", status_code=204)
def delete_session(connection_id: int, session: Session = Depends(get_db_session)) -> Response:
    """Disconnect a bank (the closing at Enable Banking is best effort)."""
    bank_sync.delete_connection(session, connection_id)
    return Response(status_code=204)


@router.put("/links/{link_id}")
def put_link(link_id: int, payload: BankLinkWrite, session: Session = Depends(get_db_session)) -> dict:
    """Make a bank account feed a NovaCompte account, or none (account_id null)."""
    return bank_sync.set_link(session, link_id, payload.account_id)


@router.post("/links/{link_id}/fetch")
def fetch_link(link_id: int, payload: BankFetch, session: Session = Depends(get_db_session)) -> dict:
    """Read a linked account at the bank and return the regular import preview (commit with /imports/commit)."""
    return bank_sync.fetch_preview(session, link_id, payload.date_from)


# A logo changes at most when the bank is connected again: a day in the browser's private
# cache spares a read of the database at each showing of the Banques tab.
LOGO_HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"}


@router.get("/logos/{logo_id}")
def get_logo(logo_id: int, session: Session = Depends(get_db_session)) -> Response:
    """Stored logo of a bank (PNG, JPEG or WebP, checked at download), 404 when there is none.

    Served from the database, never fetched here. `nosniff` keeps the browser to the media
    type checked from the image's first bytes when it was downloaded (bank_api.fetch_logo).
    """
    data, media_type = bank_sync.logo(session, logo_id)
    return Response(content=data, media_type=media_type, headers=LOGO_HEADERS)
