"""Tests of the update check: version order, GitHub answers and failures, with GitHub replaced by recorded answers."""

import httpx
import pytest

from backend.services import update_check


class FakeGithub:
    """Recorded GitHub: one canned answer (or failure) for every request, remembering the last one."""

    def __init__(self) -> None:
        self.status = 200
        self.content = b"{}"
        self.error: Exception | None = None
        self.last_url: str | None = None
        self.last_headers: dict[str, str] = {}

    def answer(self, status: int, body: dict) -> None:
        """Answer with this status and JSON body."""
        self.status, self.content, self.error = status, httpx.Response(status, json=body).content, None

    def answer_text(self, status: int, text: str) -> None:
        """Answer with this status and a body that is not JSON."""
        self.status, self.content, self.error = status, text.encode(), None

    def fail(self, error: Exception) -> None:
        """Raise this network error instead of answering."""
        self.error = error

    def __call__(self, request: httpx.Request) -> httpx.Response:
        """MockTransport handler."""
        self.last_url = str(request.url)
        self.last_headers = dict(request.headers)
        if self.error is not None:
            raise self.error
        return httpx.Response(self.status, content=self.content)


@pytest.fixture
def github(monkeypatch):
    """GitHub replaced by a MockTransport, and the public repository set to the invented projet/projet."""
    fake = FakeGithub()
    monkeypatch.setattr(update_check, "_TRANSPORT", httpx.MockTransport(fake))
    monkeypatch.setattr(update_check, "PUBLIC_REPO", "projet/projet")
    return fake


@pytest.mark.parametrize("latest, current, expected", [
    ("3.2.0", "3.1.0", True),
    ("3.1.0", "3.1.0", False),
    ("3.0.0", "3.1.0-dev", False),
    ("3.1.0", "3.1.0-dev", True),
    ("3.1.0", "3.1.0-beta.2", True),
    ("v3.10.0", "3.9.0", True),
    ("3.1.0", "3.2.0", False),
])
def test_is_newer(latest, current, expected):
    assert update_check.is_newer(latest, current) is expected


@pytest.mark.parametrize("bad", ["nightly", "", "inconnue", "3.x"])
def test_unreadable_version_is_unavailable(bad):
    with pytest.raises(update_check.UpdateCheckUnavailable):
        update_check.is_newer(bad, "3.1.0")


def test_check_reads_the_latest_release(github):
    github.answer(200, {"tag_name": "v3.2.0", "html_url": "https://github.com/projet/projet/releases/tag/v3.2.0"})
    assert update_check.check("3.1.0") == {"current": "3.1.0", "latest": "3.2.0", "newer": True,
                                           "url": "https://github.com/projet/projet/releases/tag/v3.2.0"}
    assert github.last_url == "https://api.github.com/repos/projet/projet/releases/latest"
    assert github.last_headers["user-agent"] == "NovaCompte"


def test_no_release_yet_is_not_an_error(github):
    github.answer(404, {"message": "Not Found"})
    assert update_check.check("3.1.0") == {"current": "3.1.0", "latest": None, "newer": False,
                                           "url": "https://github.com/projet/projet/releases"}


def test_foreign_link_in_the_answer_is_not_passed_on(github):
    github.answer(200, {"tag_name": "v3.2.0", "html_url": "https://ailleurs.test/piege"})
    assert update_check.check("3.1.0")["url"] == "https://github.com/projet/projet/releases"


@pytest.mark.parametrize("status", [403, 429, 500, 502])
def test_refusal_is_unavailable(github, status):
    github.answer(status, {"message": "API rate limit exceeded"})
    with pytest.raises(update_check.UpdateCheckUnavailable):
        update_check.check("3.1.0")


@pytest.mark.parametrize("error", [httpx.ConnectError("x"), httpx.ReadTimeout("x")])
def test_network_failure_is_unavailable(github, error):
    github.fail(error)
    with pytest.raises(update_check.UpdateCheckUnavailable):
        update_check.check("3.1.0")


def test_answer_that_is_not_json_is_unavailable(github):
    github.answer_text(200, "<html>")
    with pytest.raises(update_check.UpdateCheckUnavailable):
        update_check.check("3.1.0")


def test_not_configured_is_unavailable(monkeypatch):
    monkeypatch.setattr(update_check, "PUBLIC_REPO", None)
    with pytest.raises(update_check.UpdateCheckUnavailable):
        update_check.check("3.1.0")


RENAMED = "https://api.github.com/repositories/1/releases/latest"


def _redirecting(monkeypatch, routes: dict[str, httpx.Response]) -> list[str]:
    """Answer each URL with its canned response (500 for any other) and return the list of called URLs."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return routes.get(str(request.url), httpx.Response(500))

    monkeypatch.setattr(update_check, "_TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(update_check, "PUBLIC_REPO", "projet/projet")
    return calls


def test_a_renamed_repository_is_followed(monkeypatch):
    _redirecting(monkeypatch, {
        "https://api.github.com/repos/projet/projet/releases/latest": httpx.Response(301, headers={"location": RENAMED}),
        RENAMED: httpx.Response(200, json={"tag_name": "v3.2.0", "html_url": "https://github.com/nouveau/nom/releases/tag/v3.2.0"}),
    })
    result = update_check.check("3.1.0")
    assert (result["latest"], result["newer"]) == ("3.2.0", True)
    assert result["url"] == "https://github.com/projet/projet/releases"


@pytest.mark.parametrize("target", [
    "https://ailleurs.example/latest",
    "http://api.github.com/repositories/1/releases/latest",
    "https://api.github.com.ailleurs.example/latest",
])
def test_a_redirection_outside_github_is_never_called(monkeypatch, target):
    calls = _redirecting(monkeypatch, {
        "https://api.github.com/repos/projet/projet/releases/latest": httpx.Response(302, headers={"location": target}),
    })
    with pytest.raises(update_check.UpdateCheckUnavailable):
        update_check.check("3.1.0")
    assert len(calls) == 1


def test_a_redirection_loop_stops(monkeypatch):
    calls = _redirecting(monkeypatch, {
        "https://api.github.com/repos/projet/projet/releases/latest": httpx.Response(301, headers={"location": RENAMED}),
        RENAMED: httpx.Response(301, headers={"location": RENAMED}),
    })
    with pytest.raises(update_check.UpdateCheckUnavailable):
        update_check.check("3.1.0")
    assert len(calls) == 1 + update_check.MAX_REDIRECTS
