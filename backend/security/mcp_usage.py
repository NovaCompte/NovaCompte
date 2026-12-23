"""In-memory record of the last accepted and the last refused call to the MCP gateway.

The Options tab shows it so that a client still holding an old token (regenerating the token
silently breaks every configured client) can be spotted: "last refusal: invalid token, from
<client>". It lives in memory only, on purpose: writing to the encrypted database on every MCP
call would be costly, and the record only needs to cover the current run of the application.
"""

import threading
from datetime import datetime

MAX_CLIENT_LENGTH = 120
"""User-Agent values are cut to this length: they are only shown as a hint."""

_lock = threading.Lock()
_last_use: dict | None = None
_last_refusal: dict | None = None
_client_uses: dict[str, dict] = {}
"""Last accepted call of each token client (mcp_token.MCP_CLIENTS), for its own card."""


def _event(client: str | None, detail: str | None = None) -> dict:
    """Build one record: local ISO timestamp (milliseconds), the client's User-Agent (cut) and an optional detail.

    Milliseconds, because the Options page compares the times of the last use and the last
    refusal, and a client with an old token is often refused within the same second.
    """
    record = {
        "at": datetime.now().isoformat(timespec="milliseconds"),
        "client": (client or "")[:MAX_CLIENT_LENGTH] or None,
    }
    if detail is not None:
        record["detail"] = detail
    return record


def record_use(client: str | None, token_client: str | None = None) -> None:
    """Note an accepted MCP call from client (its User-Agent, or None).

    token_client is the name of the token that matched (one of mcp_token.MCP_CLIENTS): the
    call is then also noted as that client's last use.
    """
    global _last_use
    with _lock:
        _last_use = _event(client)
        if token_client is not None:
            _client_uses[token_client] = dict(_last_use)


def record_refusal(client: str | None, detail: str) -> None:
    """Note a refused MCP call (missing or wrong token) from client, with the French refusal message."""
    global _last_refusal
    with _lock:
        _last_refusal = _event(client, detail)


def snapshot() -> dict:
    """Return {"last_use", "last_refusal", "clients": {name: record}} (copies, safe to serialize)."""
    with _lock:
        return {
            "last_use": dict(_last_use) if _last_use else None,
            "last_refusal": dict(_last_refusal) if _last_refusal else None,
            "clients": {name: dict(record) for name, record in _client_uses.items()},
        }


def reset_client(token_client: str) -> None:
    """Forget the last use of token_client and the last refusal: its token was just replaced.

    The refusal goes too because it most likely came from that client's old token; the other
    clients' last uses are kept, their tokens did not change.
    """
    global _last_refusal
    with _lock:
        _client_uses.pop(token_client, None)
        _last_refusal = None


def reset() -> None:
    """Forget every record (tests)."""
    global _last_use, _last_refusal
    with _lock:
        _last_use = None
        _last_refusal = None
        _client_uses.clear()
