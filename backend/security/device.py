"""Proof that a browser already unlocked NovaCompte: a signed cookie, nothing kept on the server.

It only lifts the cap on password attempts that all unknown browsers share
(SecurityState.begin_attempt), so that an attacker who spends that cap cannot keep the owner
out. It opens nothing: the password is still asked, with its delay per address. The signature
key is derived from the key file, which an attacker cannot read without the data folder; a
password change rewrites that file and so forgets every browser.
"""

import hashlib
import hmac
import secrets

from backend import database
from backend.security import keys

DEVICE_COOKIE = "nm_device"
DEVICE_MAX_AGE_SECONDS = 365 * 24 * 3600


def _signing_key() -> bytes | None:
    """Return the key that signs the cookies of the current data folder, or None without a readable key file."""
    if database.DATA_DIR is None:
        return None
    try:
        content = keys.keyfile_path(database.DATA_DIR).read_bytes()
    except OSError:
        return None
    return hashlib.sha256(b"newmoney-device-v1" + content).digest()


def _signature(key: bytes, nonce: str) -> str:
    """Sign nonce with key."""
    return hmac.new(key, nonce.encode(), hashlib.sha256).hexdigest()


def issue() -> str | None:
    """Return a new cookie value, or None when it cannot be signed."""
    key = _signing_key()
    if key is None:
        return None
    nonce = secrets.token_urlsafe(16)
    return f"{nonce}.{_signature(key, nonce)}"


def is_known(value: str | None) -> bool:
    """Tell whether value is a cookie this data folder signed."""
    if not value:
        return False
    nonce, _, signature = value.partition(".")
    key = _signing_key()
    if key is None or not nonce.isascii() or not signature.isascii():
        return False
    return hmac.compare_digest(signature, _signature(key, nonce))
