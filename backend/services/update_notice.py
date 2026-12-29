"""Announcement of a new version at the foot of the menu, once the user agreed to it.

The answer to "tell me when a new version is out?" is the setting "update_notice" ("on", "off",
absent while the question is unanswered). GitHub is asked only with "on", at most once a day:
the last try is kept in the setting "update_last_check", so several tabs or a restart share it.
Both live in the base rather than in the settings file of the computer, which a server loses at
each new container. The request itself is the one of update_check, which says what it carries.
"""

import json
import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from backend.models import Setting
from backend.services import update_check

logger = logging.getLogger(__name__)

CHOICE_KEY = "update_notice"
LAST_CHECK_KEY = "update_last_check"
CHECK_INTERVAL = timedelta(hours=24)

# Held while a request decides to try and records it: two tabs opened together ask GitHub once.
_try_lock = threading.Lock()


def _value(session: Session, key: str) -> str | None:
    """Return the text of a setting, None when it was never set."""
    setting = session.get(Setting, key, populate_existing=True)
    return None if setting is None else setting.value


def _last_check(session: Session) -> dict:
    """Return the record of the last try, {} when there is none or it is not readable."""
    try:
        record = json.loads(_value(session, LAST_CHECK_KEY) or "{}")
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


def _is_due(record: dict, now: datetime) -> bool:
    """Tell whether the last try is a day old or more.

    A missing or unreadable date is due, and so is one in the future: after a clock set back,
    waiting for it could silence the announcement for months.
    """
    try:
        age = now - datetime.fromisoformat(record["checked_at"])
    except (KeyError, TypeError, ValueError):
        return True
    return not timedelta(0) <= age < CHECK_INTERVAL


def _save(session: Session, record: dict) -> None:
    """Keep the record of the last try."""
    session.merge(Setting(key=LAST_CHECK_KEY, value=json.dumps(record)))
    session.commit()


def _refresh(session: Session, current: str, now: datetime) -> dict:
    """Ask GitHub when the last try is a day old, and return the record to announce.

    The try is recorded before the call, with the version already known: a second tab does not
    ask again during the wait, and a failure (only logged) counts as the try of the day.
    """
    with _try_lock:
        record = _last_check(session)
        if not _is_due(record, now):
            return record
        record = {**record, "checked_at": now.isoformat()}
        _save(session, record)
    try:
        answer = update_check.check(current)
    except update_check.UpdateCheckUnavailable as error:
        logger.info("No news of a new version: %s", error)
        return record
    record = {**record, "latest": answer["latest"], "url": answer["url"]}
    _save(session, record)
    return record


def read_notice(session: Session, current: str, now: datetime | None = None) -> dict:
    """Return what the page shows about new versions: {"choice", "latest", "newer", "url"}.

    "choice" is "on", "off" or None while the user has not answered. The version is compared with
    `current` at each call, so the announcement ends as soon as the update is installed. Without
    a yes, or without a public repository, GitHub is not reached and nothing is announced.
    Never raises for GitHub's sake. `now` (aware) is given by the tests.
    """
    choice = _value(session, CHOICE_KEY)
    nothing = {"choice": choice if choice in ("on", "off") else None, "latest": None, "newer": False, "url": None}
    if choice != "on" or update_check.PUBLIC_REPO is None:
        return nothing
    record = _refresh(session, current, now or datetime.now(timezone.utc))
    latest = record.get("latest")
    try:
        newer = update_check.is_newer(latest, current)
    except update_check.UpdateCheckUnavailable:
        return nothing
    return {**nothing, "latest": latest, "newer": newer, "url": update_check.safe_release_url(record.get("url"))}
