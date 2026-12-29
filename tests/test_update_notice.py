"""Tests of the announcement of a new version: consent, one try a day, silent failures (service and GET /updates/notice)."""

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


def _set(session: Session, key: str, value: str) -> None:
    session.merge(Setting(key=key, value=value))
    session.commit()


@pytest.mark.parametrize("choice, told", [(None, None), ("off", "off"), ("peut-être", None)])
def test_github_is_never_reached_without_a_yes(session, calls, choice, told):
    if choice is not None:
        _set(session, "update_notice", choice)
    assert update_notice.read_notice(session, "3.3.0", NOW) == {"choice": told, "latest": None, "newer": False, "url": None}
    assert calls == []


def test_a_refusal_hides_the_version_already_known(session, calls):
    _set(session, "update_notice", "on")
    assert update_notice.read_notice(session, "3.3.0", NOW)["newer"] is True
    _set(session, "update_notice", "off")
    assert update_notice.read_notice(session, "3.3.0", NOW)["newer"] is False


def test_one_try_a_day(session, calls):
    _set(session, "update_notice", "on")
    expected = {"choice": "on", "latest": "4.0.0", "newer": True, "url": f"{RELEASES}/tag/v4.0.0"}
    assert update_notice.read_notice(session, "3.3.0", NOW) == expected
    assert update_notice.read_notice(session, "3.3.0", NOW + timedelta(hours=23, minutes=59)) == expected
    assert len(calls) == 1
    assert update_notice.read_notice(session, "3.3.0", NOW + timedelta(hours=24)) == expected
    assert len(calls) == 2


def test_a_failure_is_silent_counts_as_a_try_and_keeps_the_known_version(session, calls, github):  # noqa: F811
    _set(session, "update_notice", "on")
    update_notice.read_notice(session, "3.3.0", NOW)
    github.fail(httpx.ConnectError("x"))
    later = NOW + timedelta(days=2)
    assert update_notice.read_notice(session, "3.3.0", later)["latest"] == "4.0.0"
    assert update_notice.read_notice(session, "3.3.0", later + timedelta(hours=1))["newer"] is True
    assert len(calls) == 2


def test_a_first_failure_announces_nothing(session, calls, github):  # noqa: F811
    _set(session, "update_notice", "on")
    github.fail(httpx.ConnectError("x"))
    assert update_notice.read_notice(session, "3.3.0", NOW) == {"choice": "on", "latest": None, "newer": False, "url": None}


def test_the_announcement_ends_once_the_version_is_installed(session, calls):
    _set(session, "update_notice", "on")
    update_notice.read_notice(session, "3.3.0", NOW)
    assert update_notice.read_notice(session, "4.0.0", NOW + timedelta(minutes=5))["newer"] is False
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
    assert update_notice.read_notice(session, "3.3.0", NOW)["latest"] == "4.0.0"
    assert len(calls) == 1


@pytest.mark.parametrize("latest", ["bientôt", 5, None])
def test_an_unreadable_stored_version_announces_nothing(session, calls, latest):
    _set(session, "update_notice", "on")
    _set(session, "update_last_check", json.dumps({"checked_at": NOW.isoformat(), "latest": latest, "url": None}))
    assert update_notice.read_notice(session, "3.3.0", NOW) == {"choice": "on", "latest": None, "newer": False, "url": None}


@pytest.mark.parametrize("url", ["https://exemple.fr/piege", "javascript:alert(1)", None, 5])
def test_a_stored_link_out_of_the_repository_is_replaced(session, calls, url):
    _set(session, "update_notice", "on")
    _set(session, "update_last_check", json.dumps({"checked_at": NOW.isoformat(), "latest": "4.0.0", "url": url}))
    assert update_notice.read_notice(session, "3.3.0", NOW)["url"] == RELEASES


def test_the_try_is_recorded_before_github_answers(session, github, monkeypatch):  # noqa: F811
    """A second tab opened during the wait does not ask again."""
    _set(session, "update_notice", "on")
    asked = []

    def slow(request: httpx.Request) -> httpx.Response:
        asked.append(1)
        with Session(database.engine) as other:
            assert update_notice.read_notice(other, "3.3.0", NOW)["newer"] is False
        return httpx.Response(200, json=RELEASE_4)

    monkeypatch.setattr(update_check, "_TRANSPORT", httpx.MockTransport(slow))
    assert update_notice.read_notice(session, "3.3.0", NOW)["newer"] is True
    assert len(asked) == 1


def test_without_a_public_repository_nothing_is_announced(session, calls, monkeypatch):
    _set(session, "update_notice", "on")
    monkeypatch.setattr(update_check, "PUBLIC_REPO", None)
    assert update_notice.read_notice(session, "3.3.0", NOW) == {"choice": "on", "latest": None, "newer": False, "url": None}
    assert calls == []


def test_route_answers_and_never_fails_with_github(calls, github):  # noqa: F811
    client = TestClient(app)
    assert client.get("/updates/notice").json()["choice"] is None
    client.put("/settings/update_notice", json={"value": "on"})
    github.fail(httpx.ConnectError("x"))
    response = client.get("/updates/notice")
    assert response.status_code == 200 and response.json()["newer"] is False
    assert len(calls) == 1


@pytest.mark.real_security
def test_route_needs_the_application_unlocked(locked_client):  # noqa: F811
    assert locked_client.get("/updates/notice").status_code == 423
