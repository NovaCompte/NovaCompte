"""One-time setup token of the server mode.

In server mode the first-run routes (setup, import-existing, restore-export) cannot rely on the
"loopback client only" rule: behind the reverse proxy every request looks local or comes from
the proxy. The operator proves they own the server instead, by presenting a token that only
the server log shows (docker compose logs).

The token lives in memory only and is written nowhere but the log: no file to leak, and a
restart in the "setup" state simply issues a new one. It is cleared once the first run succeeds.
"""

import hmac
import logging
import secrets
import threading

logger = logging.getLogger(__name__)

HEADER = "X-Setup-Token"
"""Request header carrying the token."""

_lock = threading.Lock()
_token: str | None = None


def issue() -> str:
    """Draw a new token, keep it in memory, log it as a WARNING (the only place it appears) and return it.

    A previous token, if any, is replaced.
    """
    global _token
    token = secrets.token_urlsafe(18)
    with _lock:
        _token = token
    logger.warning("Jeton d'installation NovaCompte : %s", token)
    return token


def is_valid(presented: str | None) -> bool:
    """Tell whether presented is the issued token (constant-time comparison); False when none was issued or none is given."""
    with _lock:
        token = _token
    if not token or not presented:
        return False
    return hmac.compare_digest(token.encode(), presented.encode())


def clear() -> None:
    """Forget the token (the first run is done, or a test resets the state)."""
    global _token
    with _lock:
        _token = None
