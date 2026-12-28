"""REST routes for key/value settings (/settings/{key}), such as the theme or the MCP switch."""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from backend import app_settings
from backend.database import get_db_session
from backend.models import Setting
from backend.schemas import SettingRead, SettingUpdate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])

RESERVED_PREFIX = "security."
RESERVED_MESSAGE = "Ce réglage est réservé à la sécurité et n'est pas accessible par cette route"


def _refuse_reserved_key(key: str) -> None:
    """Raise 403 for the security.* keys (token hash, idle delay), which have their own routes.

    Read through the generic route they would leak the MCP token hash; written through it,
    the idle delay would skip its validation.
    """
    if key.startswith(RESERVED_PREFIX):
        raise HTTPException(status_code=403, detail=RESERVED_MESSAGE)


@router.get("/{key}", response_model=SettingRead)
def get_setting(key: str, session: Session = Depends(get_db_session)) -> Setting | dict:
    """Value of a setting; value is null when it was never set.

    A missing setting is a normal state (the interface then uses its default), so it answers
    200 rather than 404: a 404 left red errors in the browser console on every page load.
    The security.* keys are refused with 403.
    """
    _refuse_reserved_key(key)
    setting = session.get(Setting, key)
    if setting is None:
        return {"key": key, "value": None}
    return setting


@router.put("/{key}", response_model=SettingRead)
def set_setting(key: str, payload: SettingUpdate, session: Session = Depends(get_db_session)) -> Setting:
    """Create or replace a setting value (403 for the security.* keys).

    The language is also kept outside the base, for the launcher and the lock screen.
    """
    _refuse_reserved_key(key)
    setting = session.get(Setting, key)
    if setting is None:
        setting = Setting(key=key, value=payload.value)
    else:
        setting.value = payload.value
    session.add(setting)
    session.commit()
    session.refresh(setting)
    if key == "language":
        try:
            app_settings.write_language(setting.value)
        except (OSError, ValueError):
            logger.exception("The language could not be kept for the next start")
    return setting
