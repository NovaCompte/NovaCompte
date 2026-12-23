"""Tests of the trusted reverse proxy middleware (server mode)."""

import asyncio

import pytest

from backend.security.proxy import PROXY_ONLY_MESSAGE, TrustedProxyMiddleware

PROXY = "192.168.1.10"


@pytest.fixture
def server_mode(monkeypatch):
    """Turn the server mode on with one trusted proxy."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", PROXY)


def _call(client, headers=None, path="/x", scope_type="http", scheme=None):
    """Run the middleware on a hand-built scope; return (seen scope or None, sent messages)."""
    seen = {}
    sent = []

    async def app(scope, receive, send):
        seen.update(scope)

    scope = {
        "type": scope_type,
        "path": path,
        "client": client,
        "scheme": scheme or ("ws" if scope_type == "websocket" else "http"),
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(TrustedProxyMiddleware(app)(scope, receive, send))
    return (seen or None), sent


def _status_and_body(sent):
    """Return the status and decoded JSON body of a recorded response."""
    import json

    return sent[0]["status"], json.loads(sent[1]["body"])


def test_untouched_outside_server_mode(monkeypatch):
    """Outside server mode the middleware passes everything through untouched."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    seen, _ = _call(("192.168.0.50", 4000), {"X-Forwarded-For": "1.2.3.4"})
    assert seen["client"] == ("192.168.0.50", 4000)


def test_untouched_when_no_trusted_proxy(monkeypatch):
    """With no trusted proxy declared the middleware passes everything through untouched."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.delenv("NEWMONEY_TRUSTED_PROXIES", raising=False)
    seen, _ = _call(("192.168.0.50", 4000))
    assert seen["client"] == ("192.168.0.50", 4000)


def test_direct_lan_client_is_refused(server_mode):
    """A LAN peer that is not the proxy gets 403 with the French message."""
    seen, sent = _call(("192.168.0.50", 4000))
    assert seen is None
    status, body = _status_and_body(sent)
    assert status == 403 and body["detail"] == PROXY_ONLY_MESSAGE


def test_proxy_request_takes_forwarded_client_and_scheme(server_mode):
    """A request from the proxy takes the forwarded client address and scheme."""
    seen, _ = _call((PROXY, 5000), {"X-Forwarded-For": "192.168.0.50", "X-Forwarded-Proto": "https"})
    assert seen["client"] == ("192.168.0.50", 0)
    assert seen["scheme"] == "https"


def test_rightmost_untrusted_address_wins(server_mode):
    """The rightmost X-Forwarded-For entry that is not a proxy is the client."""
    seen, _ = _call((PROXY, 5000), {"X-Forwarded-For": "1.2.3.4, 192.168.0.50"})
    assert seen["client"] == ("192.168.0.50", 0)


def test_trusted_entries_on_the_right_are_skipped(server_mode):
    """Trusted proxy entries on the right of X-Forwarded-For are skipped."""
    seen, _ = _call((PROXY, 5000), {"X-Forwarded-For": "192.168.0.50, 192.168.1.10"})
    assert seen["client"] == ("192.168.0.50", 0)


def test_all_trusted_entries_use_leftmost(server_mode):
    """When every entry is a trusted proxy, the leftmost one is the client."""
    seen, _ = _call((PROXY, 5000), {"X-Forwarded-For": "192.168.1.10, 192.168.1.10"})
    assert seen["client"] == ("192.168.1.10", 0)


def test_no_forwarded_header_keeps_the_peer(server_mode):
    """Without X-Forwarded-For the proxy's own address stays the client."""
    seen, _ = _call((PROXY, 5000))
    assert seen["client"] == (PROXY, 5000)


def test_forged_forwarded_for_from_lan_is_refused(server_mode):
    """A LAN peer forging X-Forwarded-For is still refused."""
    seen, sent = _call(("192.168.0.50", 4000), {"X-Forwarded-For": "127.0.0.1"})
    assert seen is None
    assert _status_and_body(sent)[0] == 403


def test_forwarded_loopback_is_never_trusted(server_mode):
    """A forwarded loopback address is refused: no device passes for the server."""
    seen, sent = _call((PROXY, 5000), {"X-Forwarded-For": "127.0.0.1"})
    assert seen is None
    assert _status_and_body(sent)[0] == 403


def test_unreadable_forwarded_address_is_refused(server_mode):
    """An unreadable forwarded address is refused."""
    seen, sent = _call((PROXY, 5000), {"X-Forwarded-For": "not-an-ip"})
    assert seen is None
    assert _status_and_body(sent)[0] == 403


def test_invalid_forwarded_proto_is_ignored(server_mode):
    """An unknown X-Forwarded-Proto keeps the original scheme."""
    seen, _ = _call((PROXY, 5000), {"X-Forwarded-For": "192.168.0.50", "X-Forwarded-Proto": "gopher"})
    assert seen["scheme"] == "http"


def test_websocket_scheme_follows_forwarded_proto(server_mode):
    """A websocket forwarded over https gets the wss scheme."""
    seen, _ = _call(
        (PROXY, 5000), {"X-Forwarded-For": "192.168.0.50", "X-Forwarded-Proto": "https"}, scope_type="websocket"
    )
    assert seen["scheme"] == "wss"


def test_websocket_direct_client_is_closed_1008(server_mode):
    """A direct websocket peer is closed with code 1008."""
    seen, sent = _call(("192.168.0.50", 4000), scope_type="websocket")
    assert seen is None
    assert sent == [{"type": "websocket.close", "code": 1008}]


def test_container_healthcheck_passes(server_mode):
    """The container's own loopback health check reaches /health."""
    seen, _ = _call(("127.0.0.1", 4000), path="/health")
    assert seen is not None


def test_loopback_other_path_is_refused(server_mode):
    """A loopback peer is refused on any path other than /health."""
    seen, sent = _call(("127.0.0.1", 4000), path="/security/status")
    assert seen is None
    assert _status_and_body(sent)[0] == 403


def test_unreadable_proxy_list_refuses_everything(monkeypatch):
    """An unreadable proxy list refuses every request (fail closed)."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "garbage")
    seen, sent = _call((PROXY, 5000))
    assert seen is None
    assert _status_and_body(sent)[0] == 403


def test_lifespan_scope_is_left_alone(server_mode):
    """Lifespan scopes go through untouched."""
    seen, _ = _call(None, scope_type="lifespan")
    assert seen is not None


def test_websocket_accepts_literal_ws_schemes(server_mode):
    """A websocket accepts ws and wss as forwarded schemes."""
    seen, _ = _call((PROXY, 5000), {"X-Forwarded-Proto": "wss"}, scope_type="websocket")
    assert seen["scheme"] == "wss"


def test_forwarded_proto_trailing_comma_is_ignored(server_mode):
    """A trailing comma in X-Forwarded-Proto does not hide the last value."""
    seen, _ = _call((PROXY, 5000), {"X-Forwarded-Proto": "https,"})
    assert seen["scheme"] == "https"


def test_middleware_is_outermost_of_the_app():
    """The proxy middleware is the outermost layer of the application."""
    from backend.main import app

    assert app.user_middleware[0].cls is TrustedProxyMiddleware
