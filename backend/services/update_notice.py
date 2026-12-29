"""Announcement of a new version at the foot of the menu, once the user agreed to it.

The answer to "tell me when a new version is out?" is the setting "update_notice" ("on", "off",
absent while the question is unanswered). GitHub is asked only with "on", at most once a day:
the last try is kept in the setting "update_last_check", so several tabs or a restart share it.
Reading what is known (read_notice) and asking (search) are apart, so the page never waits for
GitHub to show a version it already knows. Both settings live in the base rather than in the settings file of the computer, which a server loses at
each new container. The request itself is the one of update_check, which says what it carries.
"""

import json
import logging
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from backend import database
from backend.models import Setting
from backend.services import update_check

logger = logging.getLogger(__name__)

CHOICE_KEY = "update_notice"
LAST_CHECK_KEY = "update_last_check"
CHECK_INTERVAL = timedelta(hours=24)

# Held while a request decides to try and records it: two tabs opened together ask GitHub once.
_try_lock = threading.Lock()

_open_session = contextmanager(database.get_db_session)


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


def _wanted(session: Session) -> bool:
    """Tell whether the user agreed and there is a public repository to ask."""
    return _value(session, CHOICE_KEY) == "on" and update_check.PUBLIC_REPO is not None


def read_notice(session: Session, current: str, now: datetime | None = None) -> dict:
    """Return what the page shows about new versions, without any network call.

    {"choice", "latest", "newer", "url", "due"}: "choice" is "on", "off" or None while the user
    has not answered; "due" tells the page to call search() because the last try is a day old.
    The version is compared with `current` at each call, so the announcement ends as soon as the
    update is installed. `now` (aware) is given by the tests.
    """
    choice = _value(session, CHOICE_KEY)
    notice = {"choice": choice if choice in ("on", "off") else None, "latest": None, "newer": False, "url": None, "due": False}
    if not _wanted(session):
        return notice
    record = _last_check(session)
    notice["due"] = _is_due(record, now or datetime.now(timezone.utc))
    try:
        newer = update_check.is_newer(record.get("latest"), current)
    except update_check.UpdateCheckUnavailable:
        return notice
    return {**notice, "latest": record["latest"], "newer": newer, "url": update_check.safe_release_url(record.get("url"))}


def _claim_try(session: Session, now: datetime) -> bool:
    """Record a try and return True when one is wanted and due; return False otherwise.

    Recorded before the call, next to the version already known: a second tab does not ask again
    during the wait, and a failure counts as the try of the day.
    """
    with _try_lock:
        record = _last_check(session)
        if not _wanted(session) or not _is_due(record, now):
            return False
        _save(session, {**record, "checked_at": now.isoformat()})
        return True


def search(current: str, now: datetime | None = None) -> dict:
    """Ask GitHub for the latest version when a try is wanted and due, and return read_notice().

    Opens its own sessions, none during the call: GitHub can take longer than a restore or a
    folder move waits for the sessions in progress, and a session kept across a lock would write
    into the locked base. A base locked meanwhile raises DatabaseLocked, as any route does.
    A failure of GitHub is only logged: the version already known stays announced.
    """
    now = now or datetime.now(timezone.utc)
    with _open_session() as session:
        if not _claim_try(session, now):
            return read_notice(session, current, now)
    try:
        answer = update_check.check(current)
    except update_check.UpdateCheckUnavailable as error:
        logger.info("No news of a new version: %s", error)
        answer = None
    with _open_session() as session:
        # Read again: the user may have said no, or another folder may be open by now.
        if answer is not None and _wanted(session):
            _save(session, {**_last_check(session), "latest": answer["latest"], "url": answer["url"]})
        return read_notice(session, current, now)
