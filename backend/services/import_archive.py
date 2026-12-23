"""Encryption of the copies of imported statements kept in the imports folder (C-270).

A copy is MAGIC, a random 12-byte nonce, then the AES-256-GCM ciphertext of the file, under a
key derived (HKDF-SHA256) from the database key: it opens with the same password or recovery
key as the base, and a full export carries it together with the key file. The application reads
a copy back only when the user gives it one (POST /imports/decrypt); scripts/decrypt_import.py
does the same when the base no longer opens. Copies made
before this format stay in clear: they are listed in Options for the user to delete.
"""

import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"NovaCompte-import-v1\n"
"""First bytes of an encrypted copy; also authenticated, so the version cannot be swapped."""
SUFFIX = ".enc"
"""Added to the name of an encrypted copy, so that nobody opens it expecting a statement."""
_NONCE_LENGTH = 12
_KEY_INFO = b"novacompte-import-archive-v1"
OVERHEAD = len(MAGIC) + _NONCE_LENGTH + 16
"""Bytes a copy has more than its file: header, nonce and authentication tag."""


def _key(db_key: bytes) -> bytes:
    """Key of the copies: derived from the database key, never the database key itself."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_KEY_INFO).derive(db_key)


def encrypt(data: bytes, db_key: bytes) -> bytes:
    """Return the content of the encrypted copy of data."""
    nonce = secrets.token_bytes(_NONCE_LENGTH)
    return MAGIC + nonce + AESGCM(_key(db_key)).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, db_key: bytes) -> bytes:
    """Return the original file of an encrypted copy.

    Raises ValueError (French message) when blob is not a copy, is damaged, or belongs to a
    base with another key.
    """
    if not blob.startswith(MAGIC):
        raise ValueError("Ce fichier n'est pas une copie chiffrée de NovaCompte")
    nonce = blob[len(MAGIC) : len(MAGIC) + _NONCE_LENGTH]
    try:
        return AESGCM(_key(db_key)).decrypt(nonce, blob[len(MAGIC) + _NONCE_LENGTH :], MAGIC)
    except (InvalidTag, ValueError) as exc:
        raise ValueError("Copie abîmée, ou chiffrée avec la clé d'une autre base") from exc


def is_encrypted(path: Path) -> bool:
    """Tell whether the file at path is an encrypted copy (False when it cannot be read)."""
    try:
        with open(path, "rb") as handle:
            return handle.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def list_clear_files(imports_dir: Path | None) -> list[Path]:
    """Files of the imports folder that are not encrypted, sorted by path; none without a folder."""
    if imports_dir is None or not imports_dir.is_dir():
        return []
    return sorted(path for path in imports_dir.rglob("*") if path.is_file() and not is_encrypted(path))
