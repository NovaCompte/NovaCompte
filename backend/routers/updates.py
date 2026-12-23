"""REST route of the update check (/updates): one GET, run when the user presses the button of Options > A propos.

A thin wrapper around update_check. GitHub being unreachable or refusing is a 503 with a
French detail, never 401 nor 423 (the interface would read those as a locked application).
"""

from fastapi import APIRouter, Depends

from backend import database
from backend.services import update_check
from backend.version import get_version

router = APIRouter(prefix="/updates", tags=["updates"], dependencies=[Depends(database.require_data_folder)])


@router.get("/check")
def check_for_update() -> dict:
    """Compare the installed version with the latest public release: {current, latest, newer, url}."""
    return update_check.check(get_version())
