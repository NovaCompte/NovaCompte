"""REST tests of GET /updates/check and of the update_check field of GET /health, GitHub replaced by recorded answers."""

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.security.state import security_state
from backend.services import update_check
from tests.test_security_api import provision_password
from tests.test_update_check import github  # noqa: F401  (fixture)


@pytest.fixture
def client():
    """A client of the unlocked application (the route guard is bypassed by the test setup)."""
    return TestClient(app)


@pytest.fixture
def locked_client():
    """A client of the application locked, with the real route guard (tests using it carry the real_security marker)."""
    provision_password()
    security_state.lock()
    return TestClient(app)


def test_check_route(client, github):  # noqa: F811
    github.answer(200, {"tag_name": "v99.0.0", "html_url": "https://github.com/projet/projet/releases/tag/v99.0.0"})
    body = client.get("/updates/check").json()
    assert body["newer"] is True and body["latest"] == "99.0.0"


def test_github_down_is_503_never_a_lock_code(client, github):  # noqa: F811
    github.fail(httpx.ConnectError("x"))
    response = client.get("/updates/check")
    assert response.status_code == 503 and "GitHub" in response.json()["detail"]


@pytest.mark.real_security
def test_route_needs_the_application_unlocked(locked_client):
    assert locked_client.get("/updates/check").status_code == 423


def test_health_tells_whether_the_check_exists(client, monkeypatch):
    monkeypatch.setattr(update_check, "PUBLIC_REPO", None)
    assert client.get("/health").json()["update_check"] is False
    assert client.get("/health").json()["source_url"] is None
    monkeypatch.setattr(update_check, "PUBLIC_REPO", "projet/projet")
    assert client.get("/health").json()["update_check"] is True
    assert client.get("/health").json()["source_url"] == "https://github.com/projet/projet"
