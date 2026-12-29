"""REST routes of the updates (/updates): the check of the button in Options > A propos, the announcement in the menu.

Thin wrappers around update_check and update_notice. On the check, GitHub being unreachable or refusing is a 503 with a
French detail, never 401 nor 423 (the interface would read those as a locked application).
"""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend import database
from backend.services import update_check, update_notice
from backend.version import get_version

router = APIRouter(prefix="/updates", tags=["updates"], dependencies=[Depends(database.require_data_folder)])


@router.get("/check")
def check_for_update() -> dict:
    """Compare the installed version with the latest public release: {current, latest, newer, url}."""
    return update_check.check(get_version())


@router.get("/notice")
def read_update_notice(session: Session = Depends(database.get_db_session)) -> dict:
    """What the menu announces: {choice, latest, newer, url, due}, from the base alone (GitHub is not asked)."""
    return update_notice.read_notice(session, get_version())


@router.post("/notice/search")
def search_new_version() -> dict:
    """Ask GitHub, once a day at most and only after a yes, then answer as GET /updates/notice.

    GitHub being unreachable is not an error here: the last known version stays announced.
    No session of the request: the database must be free while GitHub is slow (see search).
    """
    return update_notice.search(get_version())
