"""Check for a newer release of NovaCompte, on the user's click or with the user's agreement.

This module asks the GitHub API for the latest release of the public repository. It has two
callers: GET /updates/check, run when the user presses the button of Options > A propos, and
update_notice, once a day at most and only after the user agreed to be told. The request carries
nothing about the installation: the User-Agent is the bare name "NovaCompte", without a
version number, and no identifier, setting or data is sent.

Failures of the outside service surface as UpdateCheckUnavailable (HTTP 503, never 401
nor 423, which the interface would read as a locked application).
"""

import re

import httpx

from backend.app_name import APP_NAME
from backend.services.errors import ServiceError

# "owner/name" of the public repository; None until it exists (the button then stays hidden).
PUBLIC_REPO: str | None = "NovaCompte/NovaCompte"
TIMEOUT_SECONDS = 8
API_ROOT = "https://api.github.com"
MAX_REDIRECTS = 3
HEADERS = {"User-Agent": APP_NAME, "Accept": "application/vnd.github+json"}

# Replaced by an httpx.MockTransport in the tests, so that no test reaches the network.
_TRANSPORT: httpx.BaseTransport | None = None

_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.]+)?$")


class UpdateCheckUnavailable(ServiceError):
    """The check cannot be done: GitHub unreachable or refusing, unreadable answer, no repository (HTTP 503).

    The message is French: it is the `detail` the page shows as is.
    """

    status_code = 503


def _parse(version: str) -> tuple[tuple[int, int, int], bool]:
    """Split a version into its (major, minor, patch) triplet and whether it has a suffix.

    A leading "v" is accepted. Raises UpdateCheckUnavailable when the text is not readable.
    """
    match = _VERSION.match(version.strip()) if isinstance(version, str) else None
    if not match:
        raise UpdateCheckUnavailable("Numéro de version illisible.")
    major, minor, patch, suffix = match.groups()
    return (int(major), int(minor), int(patch)), suffix is not None


def is_newer(latest: str, current: str) -> bool:
    """Tell whether `latest` is a more recent version than `current`.

    The triplet is compared as numbers. With an equal triplet, a version without suffix
    (-dev, -beta.N, -rcN) is more recent than one with a suffix; two suffixed versions of
    the same triplet are not ordered. Raises UpdateCheckUnavailable on an unreadable number.
    """
    latest_triplet, latest_suffixed = _parse(latest)
    current_triplet, current_suffixed = _parse(current)
    if latest_triplet != current_triplet:
        return latest_triplet > current_triplet
    return current_suffixed and not latest_suffixed


def source_url() -> str | None:
    """Return the page of the source code, or None while there is no public repository.

    Shown in the interface: section 13 of the AGPL wants the users of a server to be offered the source.
    """
    return None if PUBLIC_REPO is None else f"https://github.com/{PUBLIC_REPO}"


def safe_release_url(link: object) -> str:
    """Return the link when it is a release page of the public repository, else the list of its releases.

    Neither GitHub's answer nor a link kept in the base is passed on blindly. Needs a public repository.
    """
    releases_url = f"https://github.com/{PUBLIC_REPO}/releases"
    return link if isinstance(link, str) and link.startswith(releases_url + "/") else releases_url


def _get_from_github(client: httpx.Client, url: str) -> httpx.Response:
    """GET url and follow the redirections GitHub answers for a renamed repository, on its own API only.

    Followed by hand: follow_redirects=True would call whatever host the answer names. A redirection
    elsewhere, without a usable address, or past MAX_REDIRECTS is returned as it is, and check()
    refuses it like any answer other than 200.
    """
    response = client.get(url)
    for _ in range(MAX_REDIRECTS):
        target = response.headers.get("location", "")
        if not response.is_redirect or not target.startswith(API_ROOT + "/"):
            break
        response = client.get(target)
    return response


def check(current: str) -> dict:
    """Ask GitHub for the latest release and compare it with `current`.

    Returns {"current", "latest" (without "v", None when no release is published yet),
    "newer", "url"}. The url is the release page when it lies on the repository, else the
    releases list: a link given by the answer is never passed on blindly.
    Raises UpdateCheckUnavailable when no repository is set, on a network error or timeout,
    on any answer other than 200 and 404, and on an answer that is not the expected JSON.
    """
    if PUBLIC_REPO is None:
        raise UpdateCheckUnavailable("La vérification des mises à jour n'est pas disponible dans cette version.")
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, headers=HEADERS, transport=_TRANSPORT) as client:
            response = _get_from_github(client, f"{API_ROOT}/repos/{PUBLIC_REPO}/releases/latest")
    except httpx.HTTPError as error:
        raise UpdateCheckUnavailable("Impossible de joindre GitHub. Vérifiez votre connexion et réessayez.") from error
    if response.status_code == 404:
        return {"current": current, "latest": None, "newer": False, "url": safe_release_url(None)}
    if response.status_code != 200:
        raise UpdateCheckUnavailable(f"GitHub a refusé la demande ({response.status_code}). Réessayez dans une heure.")
    try:
        body = response.json()
    except ValueError:
        body = None
    tag = body.get("tag_name") if isinstance(body, dict) else None
    if not isinstance(tag, str):
        raise UpdateCheckUnavailable("Numéro de version illisible.")
    newer = is_newer(tag, current)
    return {"current": current, "latest": tag.strip().removeprefix("v"), "newer": newer,
            "url": safe_release_url(body.get("html_url"))}
