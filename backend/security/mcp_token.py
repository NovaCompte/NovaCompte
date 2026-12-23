"""The MCP access tokens, one per client: only their SHA-256 is stored, never the token.

Claude Code and Claude Desktop each get their own token (C-183): a token is shown once and
cannot be read again, so getting a working command means creating a new one, and with a single
token shared by both clients that silently broke the other one. Every assistant that is not
Claude (LM Studio, VS Code, Cursor...) shares a third token, other_assistant (I-242): one is
enough for the few people who connect several, and the page stays simple. In each folder's encrypted
database the hashes live in one setting, a JSON object {"claude_code": "<sha256>",
"claude_desktop": "<sha256>", "other_assistant": "<sha256>"} with optional keys.

Versions before C-183 kept one hash under security.mcp_token_hash. It is read as the Claude
Desktop token (the extension is the default way to connect, and its token is the one that
works after an update) and the old row is removed at the first write of the new setting.

The token follows the computer (I-243): one Claude connection works on every account folder.
The hashes are also kept in the settings file of the computer (app_settings, "mcp_tokens"),
and each client is under one of two regimes, set by the "source" of its entry there:
- "copied", or no entry (inheritance): the guard accepts the hash of the computer and the one
  of the open folder's database. Nothing that worked before the update stops working. A hash
  found in the database of a folder known before the update (an entry of the version 1
  migration of the settings) is copied to the computer at its unlock (adopt_database_tokens);
  the database of a folder added later never feeds the computer's entry, its hash staying
  valid in that folder only.
- "created": the token was created or deleted from Options after the update. Only the entry
  of the computer counts, in every folder; a null hash means no token of that client at all.
  The database hashes of that client are ignored, because a replaced or deleted token must
  not survive in the databases of the other folders, which the user cannot all open at once.
In server mode (one folder per container) the settings file is neither read nor written:
everything stays in the database, as before.

The token is created by POST /security/mcp-token and shown once; the gateway guard compares
the hash of the presented token with accepted_hashes(). The database must be unlocked to read
or write the hashes (DatabaseLocked otherwise).
"""
import hashlib
import json
import logging
import secrets
import threading

from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from backend import app_settings, database, server_mode
from backend.models import Setting
from backend.security import mcp_usage

MCP_TOKENS_SETTING = "security.mcp_tokens"
LEGACY_TOKEN_HASH_SETTING = "security.mcp_token_hash"
CLAUDE_CODE = "claude_code"
CLAUDE_DESKTOP = "claude_desktop"
OTHER_ASSISTANT = "other_assistant"
MCP_CLIENTS: tuple[str, ...] = (CLAUDE_CODE, CLAUDE_DESKTOP, OTHER_ASSISTANT)
DEFAULT_CLIENT = CLAUDE_DESKTOP
CREATED = "created"

logger = logging.getLogger(__name__)
_write_lock = threading.Lock()
"""One read-modify-write of the hashes at a time: all the clients share one JSON value."""


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest of token, the only form that is stored."""
    return hashlib.sha256(token.encode()).hexdigest()


def _hashes_in(session: Session) -> dict[str, str]:
    """Read the client -> hash mapping in session: the JSON setting, else the legacy single hash.

    An unreadable JSON value counts as no token: the user then creates new ones, which is
    safer than guessing.
    """
    setting = session.get(Setting, MCP_TOKENS_SETTING)
    if setting is not None:
        try:
            stored = json.loads(setting.value or "{}")
        except ValueError:
            return {}
        if not isinstance(stored, dict):
            return {}
        return {name: value for name, value in stored.items() if name in MCP_CLIENTS and isinstance(value, str) and value}
    legacy = session.get(Setting, LEGACY_TOKEN_HASH_SETTING)
    return {DEFAULT_CLIENT: legacy.value} if legacy is not None and legacy.value else {}


def read_token_hashes() -> dict[str, str]:
    """Return the stored hash of each client that has a token ({} when none was ever created).

    Raises DatabaseLocked when the application is locked, or when the settings table cannot
    be read (OperationalError, like is_mcp_enabled: the caller then answers "locked"). The
    engine is read once so a lock happening meanwhile cannot swap it under the session.
    """
    active_engine = database.engine
    if active_engine is None:
        raise database.DatabaseLocked()
    try:
        with Session(active_engine) as session:
            return _hashes_in(session)
    except OperationalError:
        raise database.DatabaseLocked()


def _write_hashes(session: Session, hashes: dict[str, str]) -> None:
    """Store hashes as the JSON setting, drop the legacy row and commit."""
    setting = session.get(Setting, MCP_TOKENS_SETTING)
    value = json.dumps(hashes, sort_keys=True)
    if setting is None:
        setting = Setting(key=MCP_TOKENS_SETTING, value=value)
    else:
        setting.value = value
    session.add(setting)
    legacy = session.get(Setting, LEGACY_TOKEN_HASH_SETTING)
    if legacy is not None:
        session.delete(legacy)
    session.commit()


def _check_client(client: str) -> None:
    """Raise ValueError for a client name outside MCP_CLIENTS."""
    if client not in MCP_CLIENTS:
        raise ValueError(f"Client MCP inconnu : {client}")


def accepted_hashes() -> list[tuple[str, str]]:
    """Return the (client, hash) pairs the MCP guard accepts, in MCP_CLIENTS order, without duplicates.

    Server mode: the database hashes only. Otherwise, per client: an entry "created" on the
    computer gives its hash alone (nothing when null), the database being ignored; an entry
    "copied" or no entry gives the computer's hash and the database's (see the module
    docstring). The settings file is read tolerantly: unusable, it counts as no entry, so the
    database hashes still work. Raises DatabaseLocked like read_token_hashes (read first).
    """
    database_hashes = read_token_hashes()
    if server_mode.enabled():
        return [(client, database_hashes[client]) for client in MCP_CLIENTS if client in database_hashes]
    machine = app_settings.read_mcp_tokens()
    pairs: list[tuple[str, str]] = []
    for client in MCP_CLIENTS:
        entry = machine.get(client)
        if entry is not None and entry["source"] == CREATED:
            if entry["hash"] is not None:
                pairs.append((client, entry["hash"]))
            continue
        hashes = [entry["hash"]] if entry is not None else []
        if client in database_hashes and database_hashes[client] not in hashes:
            hashes.append(database_hashes[client])
        pairs.extend((client, token_hash) for token_hash in hashes)
    return pairs


def tokens_configured() -> dict[str, bool]:
    """Tell, for each client, whether the guard accepts a token of it (never the hash); DatabaseLocked when locked.

    Read from accepted_hashes, so that a new folder whose database has no token does not show
    "no token" while Claude works there with the hash of the computer.
    """
    accepted = {client for client, _ in accepted_hashes()}
    return {client: client in accepted for client in MCP_CLIENTS}


def adopt_database_tokens() -> None:
    """Copy to the computer, as "copied", each database hash of a client that has no entry there.

    Called at each unlock, so that the Claude connected before the update works on every
    folder. Only a folder that came from the version 1 migration of the settings (known before
    the update) hands its hashes over: the folder of the running process (database.DATA_ROOT)
    is passed to app_settings.adopt_mcp_tokens, which decides. A folder added later keeps its
    own old token valid for itself only (accepted_hashes). An entry already present is never
    overwritten, even one written meanwhile: the check and the write are one load and save in
    app_settings.adopt_mcp_tokens, which also leaves a damaged settings file untouched. Nothing
    in server mode nor without a data folder. OSError (settings file) and DatabaseLocked are
    logged and swallowed: the unlock itself succeeded.
    """
    if server_mode.enabled() or database.DATA_ROOT is None:
        return
    try:
        database_hashes = read_token_hashes()
        app_settings.adopt_mcp_tokens(
            {c: database_hashes[c] for c in MCP_CLIENTS if c in database_hashes}, database.DATA_ROOT
        )
    except (OSError, database.DatabaseLocked):
        logger.warning("Copying the Claude token hashes of the folder to the computer failed", exc_info=True)


def create_token(session: Session, client: str = DEFAULT_CLIENT) -> str:
    """Create a new token for client, store its hash (its previous token stops working) and return it.

    The tokens of the other clients are kept. The returned token is the only copy: it is never
    stored in clear and cannot be read again. The usage records of that client are forgotten,
    they described its previous token. Outside server mode the hash is written first to the
    computer as "created" (so the previous token stops working in every folder), then to the
    database; a settings file that cannot be written raises OSError before the database changes.
    """
    _check_client(client)
    token = secrets.token_urlsafe(32)
    token_hash = hash_token(token)
    with _write_lock:
        if not server_mode.enabled():
            app_settings.write_mcp_token(client, token_hash, CREATED)
        hashes = _hashes_in(session)
        hashes[client] = token_hash
        _write_hashes(session, hashes)
    mcp_usage.reset_client(client)
    return token


def delete_token(session: Session, client: str) -> None:
    """Remove the token of client (it stops working at once); the other clients' are kept.

    Outside server mode a null "created" entry is written to the computer first, so the token
    stops working in every folder, then the hash leaves the database of the open folder.
    """
    _check_client(client)
    with _write_lock:
        if not server_mode.enabled():
            app_settings.write_mcp_token(client, None, CREATED)
        hashes = _hashes_in(session)
        hashes.pop(client, None)
        _write_hashes(session, hashes)
    mcp_usage.reset_client(client)
