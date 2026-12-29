"""Tests of the announcement of a new version: consent, one try a day, silent failures (service and routes)."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from backend import database
from backend.main import app
from backend.models import Setting
from backend.services import update_check, update_notice
from tests.test_update_check import github  # noqa: F401  (fixture)
from tests.test_updates_api import locked_client  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
RELEASES = "https://github.com/projet/projet/releases"
RELEASE_4 = {"tag_name": "v4.0.0", "html_url": f"{RELEASES}/tag/v4.0.0"}


@pytest.fixture
def session():
    """A session on the test base."""
    with Session(database.engine) as current:
        yield current


@pytest.fixture
def calls(github, monkeypatch):  # noqa: F811
    """GitHub answering version 4.0.0; the list grows by one at each request it gets."""
    github.answer(200, RELEASE_4)
    seen: list[str] = []

    def count(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return github(request)

    monkeypatch.setattr(update_check, "_TRANSPORT", httpx.MockTransport(count))
    return seen


def _search(session: Session, current: str, now: datetime) -> dict:
    """What a page load does: read, and search when the read says it is due. Returns the state without "due"."""
    notice = update_notice.read_notice(session, current, now)
    if notice["due"]:
        notice = update_notice.search(current, now)
    assert notice.pop("due") is False
    session.expire_all()
    return notice


def _set(session: Session, key: str, value: str) -> None:
    session.merge(Setting(key=key, value=value))
    session.commit()


@pytest.mark.parametrize("choice, told", [(None, None), ("off", "off"), ("peut-être", None)])
def test_github_is_never_reached_without_a_yes(session, calls, choice, told):
    if choice is not None:
        _set(session, "update_notice", choice)
    assert _search(session, "3.3.0", NOW) == {"choice": told, "latest": None, "newer": False, "url": None}
    assert calls == []


def test_a_refusal_hides_the_version_already_known(session, calls):
    _set(session, "update_notice", "on")
    assert _search(session, "3.3.0", NOW)["newer"] is True
    _set(session, "update_notice", "off")
    assert _search(session, "3.3.0", NOW)["newer"] is False


def test_one_try_a_day(session, calls):
    _set(session, "update_notice", "on")
    expected = {"choice": "on", "latest": "4.0.0", "newer": True, "url": f"{RELEASES}/tag/v4.0.0"}
    assert _search(session, "3.3.0", NOW) == expected
    assert _search(session, "3.3.0", NOW + timedelta(hours=23, minutes=59)) == expected
    assert len(calls) == 1
    assert _search(session, "3.3.0", NOW + timedelta(hours=24)) == expected
    assert len(calls) == 2


def test_a_failure_is_silent_counts_as_a_try_and_keeps_the_known_version(session, calls, github):  # noqa: F811
    _set(session, "update_notice", "on")
    _search(session, "3.3.0", NOW)
    github.fail(httpx.ConnectError("x"))
    later = NOW + timedelta(days=2)
    assert _search(session, "3.3.0", later)["latest"] == "4.0.0"
    assert _search(session, "3.3.0", later + timedelta(hours=1))["newer"] is True
    assert len(calls) == 2


def test_a_first_failure_announces_nothing(session, calls, github):  # noqa: F811
    _set(session, "update_notice", "on")
    github.fail(httpx.ConnectError("x"))
    assert _search(session, "3.3.0", NOW) == {"choice": "on", "latest": None, "newer": False, "url": None}


def test_the_announcement_ends_once_the_version_is_installed(session, calls):
    _set(session, "update_notice", "on")
    _search(session, "3.3.0", NOW)
    assert _search(session, "4.0.0", NOW + timedelta(minutes=5))["newer"] is False
    assert len(calls) == 1


@pytest.mark.parametrize("stored", [
    "pas du JSON",
    "[]",
    json.dumps({"checked_at": "hier"}),
    json.dumps({"checked_at": 12}),
    json.dumps({"checked_at": "2026-12-29T11:00:00"}),
    json.dumps({"checked_at": (NOW + timedelta(days=300)).isoformat(), "latest": "3.5.0"}),
], ids=["not json", "list", "bad date", "number", "no timezone", "future"])
def test_an_unusable_record_means_a_new_try(session, calls, stored):
    _set(session, "update_notice", "on")
    _set(session, "update_last_check", stored)
    assert _search(session, "3.3.0", NOW)["latest"] == "4.0.0"
    assert len(calls) == 1


@pytest.mark.parametrize("latest", ["bientôt", 5, None])
def test_an_unreadable_stored_version_announces_nothing(session, calls, latest):
    _set(session, "update_notice", "on")
    _set(session, "update_last_check", json.dumps({"checked_at": NOW.isoformat(), "latest": latest, "url": None}))
    assert _search(session, "3.3.0", NOW) == {"choice": "on", "latest": None, "newer": False, "url": None}


@pytest.mark.parametrize("url", ["https://exemple.fr/piege", "javascript:alert(1)", None, 5])
def test_a_stored_link_out_of_the_repository_is_replaced(session, calls, url):
    _set(session, "update_notice", "on")
    _set(session, "update_last_check", json.dumps({"checked_at": NOW.isoformat(), "latest": "4.0.0", "url": url}))
    assert _search(session, "3.3.0", NOW)["url"] == RELEASES


def _github_doing(monkeypatch, action):
    """Make GitHub answer version 4.0.0 after running action; return the list that counts the requests."""
    asked = []

    def slow(request: httpx.Request) -> httpx.Response:
        asked.append(1)
        action()
        return httpx.Response(200, json=RELEASE_4)

    monkeypatch.setattr(update_check, "_TRANSPORT", httpx.MockTransport(slow))
    return asked


def test_a_second_tab_does_not_ask_again_during_the_wait(session, github, monkeypatch):  # noqa: F811
    _set(session, "update_notice", "on")
    asked = _github_doing(monkeypatch, lambda: update_notice.search("3.3.0", NOW))
    assert update_notice.search("3.3.0", NOW)["newer"] is True
    assert len(asked) == 1


def test_reading_never_asks_github_and_gives_the_known_version_at_once(session, calls):
    _set(session, "update_notice", "on")
    _set(session, "update_last_check", json.dumps({"checked_at": "2026-12-01T00:00:00+00:00", "latest": "3.9.0", "url": None}))
    notice = update_notice.read_notice(session, "3.3.0", NOW)
    assert notice["due"] is True and notice["newer"] is True and notice["latest"] == "3.9.0"
    assert calls == []


@pytest.mark.parametrize("choice", [None, "off"])
def test_a_search_asked_without_a_yes_reaches_nobody(session, calls, choice):
    """The page never does it; the server refuses by itself all the same."""
    if choice:
        _set(session, "update_notice", choice)
    assert update_notice.search("3.3.0", NOW)["newer"] is False
    assert calls == []


def test_no_session_is_open_while_github_answers(github, monkeypatch):  # noqa: F811
    """A restore or a folder move waits for the sessions in progress, and must not wait for GitHub."""
    with Session(database.engine) as current:
        _set(current, "update_notice", "on")
    idle = []
    _github_doing(monkeypatch, lambda: idle.append(database.wait_for_idle_sessions(0)))
    assert TestClient(app).post("/updates/notice/search").json()["newer"] is True
    assert idle == [True]


def test_a_base_locked_during_the_call_is_not_written(session, github, monkeypatch):  # noqa: F811
    _set(session, "update_notice", "on")
    opened = database.engine
    _github_doing(monkeypatch, lambda: monkeypatch.setattr(database, "engine", None))
    with pytest.raises(database.DatabaseLocked):
        update_notice.search("3.3.0", NOW)
    with Session(opened) as after:
        assert "latest" not in json.loads(after.get(Setting, "update_last_check").value)


def test_a_no_said_during_the_call_is_respected(session, github, monkeypatch):  # noqa: F811
    _set(session, "update_notice", "on")

    def refuse() -> None:
        with Session(database.engine) as other:
            _set(other, "update_notice", "off")

    _github_doing(monkeypatch, refuse)
    assert update_notice.search("3.3.0", NOW)["choice"] == "off"


def test_without_a_public_repository_nothing_is_announced(session, calls, monkeypatch):
    _set(session, "update_notice", "on")
    monkeypatch.setattr(update_check, "PUBLIC_REPO", None)
    assert _search(session, "3.3.0", NOW) == {"choice": "on", "latest": None, "newer": False, "url": None}
    assert calls == []


def test_route_answers_and_never_fails_with_github(calls, github):  # noqa: F811
    client = TestClient(app)
    assert client.get("/updates/notice").json()["choice"] is None
    client.put("/settings/update_notice", json={"value": "on"})
    github.fail(httpx.ConnectError("x"))
    assert client.get("/updates/notice").json()["due"] is True
    response = client.post("/updates/notice/search")
    assert response.status_code == 200 and response.json()["newer"] is False and response.json()["due"] is False
    assert len(calls) == 1


@pytest.mark.real_security
def test_route_needs_the_application_unlocked(locked_client):  # noqa: F811
    assert locked_client.get("/updates/notice").status_code == 423
    assert locked_client.post("/updates/notice/search").status_code == 423
