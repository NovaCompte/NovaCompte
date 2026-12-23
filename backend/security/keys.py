"""Database key generation, recovery key encoding and the password-protected key file.

The database key is 32 random bytes. It is stored on disk only wrapped (AES-256-GCM)
under a key derived from the user password with Argon2id. A human-readable recovery key
encodes the raw database key so the data survives a forgotten password.
"""

import base64
import binascii
import contextlib
import hashlib
import json
import os
import secrets
import threading
from pathlib import Path

from argon2.exceptions import Argon2Error
from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_LENGTH = 32
CHECKSUM_LENGTH = 3
RECOVERY_GROUP_SIZE = 4
KEYFILE_NAME = "newmoney.keys.json"
KEYFILE_VERSION = 1
MIN_PASSWORD_LENGTH = 12
SALT_LENGTH = 16
NONCE_LENGTH = 12
ASSOCIATED_DATA = b"newmoney-keyfile-v1"
DEFAULT_KDF_PARAMS = {"time_cost": 3, "memory_cost": 65536, "parallelism": 4}
HAND_COPY_FIXES = str.maketrans({"0": "O", "8": "B"})
"""Digits outside the Base32 alphabet, read as the letter they are mistaken for when copied by hand."""


MAX_KDF_PARAMS = {"time_cost": 16, "memory_cost": 1024 * 1024, "parallelism": 16}
"""Highest Argon2id costs a key file may ask for (memory_cost in KiB): far above what NovaCompte writes."""
MAX_PARALLEL_DERIVATIONS = 4
"""Derivations running at once: each takes 64 MiB, and many addresses can guess together."""
_derivation_slots = threading.BoundedSemaphore(MAX_PARALLEL_DERIVATIONS)


class InvalidRecoveryKey(ValueError):
    """Raised when a recovery key is malformed or fails its checksum."""


class WrongPasswordError(ValueError):
    """Raised when the password cannot unwrap the key file."""


class KeyFileError(ValueError):
    """Raised when the key file is missing, unreadable or of an unknown version."""


def generate_db_key() -> bytes:
    """Return a fresh random 32-byte database key."""
    return secrets.token_bytes(KEY_LENGTH)


def _checksum(key: bytes) -> bytes:
    """Return the first CHECKSUM_LENGTH bytes of sha256(key)."""
    return hashlib.sha256(key).digest()[:CHECKSUM_LENGTH]


def format_recovery_key(key: bytes) -> str:
    """Encode key as the user-facing recovery key.

    The payload is key + sha256(key)[:3], i.e. 35 bytes, which is exactly 56 Base32
    characters with no padding, displayed as 14 dash-separated groups of 4 in uppercase.
    """
    if len(key) != KEY_LENGTH:
        raise ValueError(f"The database key must be {KEY_LENGTH} bytes long")
    encoded = base64.b32encode(key + _checksum(key)).decode("ascii")
    size = RECOVERY_GROUP_SIZE
    return "-".join(encoded[i : i + size] for i in range(0, len(encoded), size))


def parse_recovery_key(text: str) -> bytes:
    """Decode a recovery key and return the database key.

    Case, whitespace and dashes are ignored. The digits 0 and 8, outside the Base32
    alphabet, are read as the letters O and B they are easily mistaken for when copying by
    hand (1 is not mapped: it could stand for I or L). Raises InvalidRecoveryKey when the
    length, the alphabet or the checksum does not match.
    """
    cleaned = "".join(ch for ch in text if not ch.isspace() and ch != "-").upper().translate(HAND_COPY_FIXES)
    if len(cleaned) != (KEY_LENGTH + CHECKSUM_LENGTH) * 8 // 5:
        raise InvalidRecoveryKey("Clé de secours invalide : longueur incorrecte")
    try:
        payload = base64.b32decode(cleaned)
    except (binascii.Error, ValueError) as exc:
        raise InvalidRecoveryKey("Clé de secours invalide : caractères non reconnus") from exc
    key, checksum = payload[:KEY_LENGTH], payload[KEY_LENGTH:]
    if not secrets.compare_digest(checksum, _checksum(key)):
        raise InvalidRecoveryKey("Clé de secours invalide : vérifiez la saisie")
    return key


def validate_password(password: str) -> None:
    """Raise ValueError when password is shorter than 12 characters."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError("Le mot de passe doit contenir au moins 12 caractères")


def keyfile_path(data_dir: Path) -> Path:
    """Return the key file location inside data_dir."""
    return data_dir / KEYFILE_NAME


def _derive(password: str, salt: bytes, time_cost: int, memory_cost: int, parallelism: int) -> bytes:
    """Derive the 32-byte wrapping key from password with Argon2id, MAX_PARALLEL_DERIVATIONS at a time."""
    with _derivation_slots:
        return hash_secret_raw(
            secret=password.encode("utf-8"),
            salt=salt,
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
            hash_len=32,
            type=Type.ID,
        )


def _b64(data: bytes) -> str:
    """Return data as an ASCII Base64 string."""
    return base64.b64encode(data).decode("ascii")


def write_keyfile(path: Path, db_key: bytes, password: str, kdf_params: dict | None = None) -> None:
    """Wrap db_key under password and write the key file atomically.

    A fresh salt and nonce are drawn on every call. kdf_params (time_cost, memory_cost,
    parallelism) defaults to the production Argon2id costs; tests lower them for speed.
    The content goes to "<path>.tmp" first and is flushed to disk (fsync), then replaces
    path with os.replace. On any failure the .tmp file is removed and path is left as it was.
    """
    if len(db_key) != KEY_LENGTH:
        raise ValueError(f"The database key must be {KEY_LENGTH} bytes long")
    params = {**DEFAULT_KDF_PARAMS, **(kdf_params or {})}
    salt = secrets.token_bytes(SALT_LENGTH)
    nonce = secrets.token_bytes(NONCE_LENGTH)
    wrapping_key = _derive(password, salt, **params)
    ciphertext = AESGCM(wrapping_key).encrypt(nonce, db_key, ASSOCIATED_DATA)
    document = {
        "version": KEYFILE_VERSION,
        "kdf": {"name": "argon2id", **params, "salt": _b64(salt)},
        "wrapped_key": {"alg": "AES-256-GCM", "nonce": _b64(nonce), "ciphertext": _b64(ciphertext)},
    }
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(document, indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):  # never hide the original error
            tmp_path.unlink(missing_ok=True)
        raise


def _load_keyfile(path: Path) -> tuple[bytes, bytes, bytes, dict]:
    """Read and parse the key file at path; return (salt, nonce, ciphertext, kdf params).

    Raises KeyFileError when the file is missing, not valid JSON, malformed or of an unknown
    version. Shared by read_db_key and keyfile_is_readable so that both judge a key file alike.
    """
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if document["version"] != KEYFILE_VERSION:
            raise KeyFileError(f"Version de fichier de clés inconnue : {document['version']}")
        kdf = document["kdf"]
        wrapped = document["wrapped_key"]
        salt = base64.b64decode(kdf["salt"])
        nonce = base64.b64decode(wrapped["nonce"])
        ciphertext = base64.b64decode(wrapped["ciphertext"])
        params = {name: int(kdf[name]) for name in DEFAULT_KDF_PARAMS}
        if any(params[name] > limit for name, limit in MAX_KDF_PARAMS.items()):
            raise KeyFileError("Fichier de clés illisible : paramètres de dérivation invalides")
    except KeyFileError:
        raise
    except (OSError, ValueError, KeyError, TypeError, IndexError, binascii.Error) as exc:
        raise KeyFileError("Fichier de clés illisible") from exc
    return salt, nonce, ciphertext, params


def keyfile_is_readable(path: Path) -> bool:
    """Tell whether the key file at path can be parsed, without any password and without deriving a key.

    The deletion dialog of a folder that is not open needs to know, before a password is typed,
    whether that folder's password can be checked at all. Invalid Argon2 parameters only show at
    derivation: such a file passes here and read_db_key still refuses it (KeyFileError).
    """
    try:
        _load_keyfile(path)
    except KeyFileError:
        return False
    return True


def read_db_key(path: Path, password: str) -> bytes:
    """Unwrap and return the database key stored in the key file at path.

    Raises KeyFileError when the file is missing, not valid JSON, malformed or of an
    unknown version, and WrongPasswordError when GCM authentication fails.
    """
    salt, nonce, ciphertext, params = _load_keyfile(path)
    try:
        wrapping_key = _derive(password, salt, **params)
    except Argon2Error as exc:
        raise KeyFileError("Fichier de clés illisible : paramètres de dérivation invalides") from exc
    try:
        return AESGCM(wrapping_key).decrypt(nonce, ciphertext, ASSOCIATED_DATA)
    except InvalidTag as exc:
        raise WrongPasswordError("Mot de passe incorrect") from exc
