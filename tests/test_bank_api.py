"""Offline tests of the Enable Banking client (backend/services/bank_api.py).

No request leaves the machine: the module transport is replaced by an httpx.MockTransport
that plays the bank.
"""

import base64
import json
import traceback
from datetime import date

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from backend.services import bank_api
from backend.services.errors import ValidationError

APP_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


@pytest.fixture(scope="module")
def private_key():
    """A throwaway RSA key, generated once for the module (key generation is the slow part)."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def key_pem(private_key) -> bytes:
    """The throwaway key in the PEM form the control panel downloads."""
    return private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def decode_part(part: str) -> dict:
    """Decode one unpadded base64url JWT part to a dict."""
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def make_api(monkeypatch, key_pem, handler) -> bank_api.BankApi:
    """A BankApi whose requests are answered by `handler` instead of the network."""
    monkeypatch.setattr(bank_api, "_TRANSPORT", httpx.MockTransport(handler))
    return bank_api.BankApi(APP_ID, key_pem)


@pytest.fixture
def seen() -> dict:
    """Request bodies (by path) and query strings (by path) captured by the fake bank."""
    return {"queries": []}


@pytest.fixture
def api(monkeypatch, key_pem, seen):
    """A client talking to a fake bank that answers every documented endpoint."""

    def bank(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"].startswith("Bearer ")
        path = request.url.path
        seen["queries"].append((request.method, path, dict(request.url.params)))
        if request.content:
            seen[path] = json.loads(request.content)
        if path == "/application":
            return httpx.Response(401, json={"message": "Unauthorized"}) if seen.get("refuse") else httpx.Response(200, json={"name": "Essai"})
        if path == "/aspsps":
            return httpx.Response(200, json={"aspsps": [{"name": "Boursorama Banque", "country": "FR"}]})
        if path == "/auth":
            return httpx.Response(200, json={"url": "https://banque.test/login"})
        if path == "/sessions":
            return httpx.Response(200, json={"session_id": "s-1", "accounts": []})
        if path == "/sessions/s-1":
            return httpx.Response(200, json={"status": "AUTHORIZED"}) if request.method == "GET" else httpx.Response(204)
        if path.endswith("/balances"):
            return httpx.Response(200, json={"balances": [{"balance_type": "CLBD"}]})
        if path.endswith("/transactions"):
            if "continuation_key" not in request.url.params:
                return httpx.Response(200, json={"transactions": [{"entry_reference": "1"}], "continuation_key": "suite"})
            return httpx.Response(200, json={"transactions": [{"entry_reference": "2"}], "continuation_key": None})
        return httpx.Response(404, json={"message": "unknown"})

    return make_api(monkeypatch, key_pem, bank)


@pytest.fixture
def api_down(monkeypatch, key_pem):
    """A client whose network is down."""

    def bank(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network")

    return make_api(monkeypatch, key_pem, bank)


@pytest.fixture
def api_paging_forever(monkeypatch, key_pem):
    """A client whose bank returns a new continuation key on every page."""
    counter = iter(range(10_000))

    def bank(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"transactions": [], "continuation_key": f"k{next(counter)}"})

    return make_api(monkeypatch, key_pem, bank)


def test_jwt_has_the_documented_fields_and_a_valid_signature(private_key, key_pem):
    token = bank_api.make_jwt(APP_ID, key_pem, now=1_800_000_000)
    header, payload, signature = token.split(".")
    assert decode_part(header) == {"typ": "JWT", "alg": "RS256", "kid": APP_ID}
    assert decode_part(payload) == {
        "iss": "enablebanking.com",
        "aud": "api.enablebanking.com",
        "iat": 1_800_000_000,
        "exp": 1_800_000_000 + 3600,
    }
    raw_signature = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    # verify() raises InvalidSignature when the token was not signed by this key.
    private_key.public_key().verify(raw_signature, f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())


def test_transactions_follow_continuation_keys(api, seen):
    transactions = api.transactions("uid-1", date(2026, 9, 1))
    assert [tx["entry_reference"] for tx in transactions] == ["1", "2"]
    assert [query for _, _, query in seen["queries"]] == [
        {"date_from": "2026-09-01"},
        {"date_from": "2026-09-01", "continuation_key": "suite"},
    ]


def test_transactions_without_date_ask_for_the_longest_period(api, seen):
    api.transactions("uid-1", None)
    assert seen["queries"][0][2] == {"strategy": "longest"}


def test_transactions_stop_on_a_repeated_key(monkeypatch, key_pem):
    api = make_api(monkeypatch, key_pem, lambda request: httpx.Response(200, json={"transactions": [], "continuation_key": "k"}))
    with pytest.raises(bank_api.BankApiUnavailable) as error:
        api.transactions("uid-1", None)
    assert error.value.status_code == 503


def test_transactions_stop_at_the_page_cap(monkeypatch, api_paging_forever):
    monkeypatch.setattr(bank_api, "MAX_PAGES", 3)
    with pytest.raises(bank_api.BankApiUnavailable):
        api_paging_forever.transactions("uid-1", None)


def test_refused_answer_is_502_with_the_api_message(api, seen):
    seen["refuse"] = True
    with pytest.raises(bank_api.BankApiRefused) as error:
        api.application()
    assert error.value.status_code == 502 and "401" in error.value.message and "Unauthorized" in error.value.message
    assert error.value.message_fr == error.value.message


def test_refused_answer_without_json_uses_the_shortened_text(monkeypatch, key_pem):
    api = make_api(monkeypatch, key_pem, lambda request: httpx.Response(500, text="x" * 1000))
    with pytest.raises(bank_api.BankApiRefused) as error:
        api.application()
    assert "500" in error.value.message and len(error.value.message) < 400


def test_network_failure_is_503(api_down):
    with pytest.raises(bank_api.BankApiUnavailable) as error:
        api_down.application()
    assert error.value.status_code == 503


def test_transactions_stop_at_the_total_deadline(monkeypatch, api_paging_forever):
    monkeypatch.setattr(bank_api, "FETCH_DEADLINE_SECONDS", 0)
    with pytest.raises(bank_api.BankApiUnavailable):
        api_paging_forever.transactions("uid-1", None)


def test_normalize_key_accepts_windows_line_endings_and_spaces(key_pem):
    text = "  " + key_pem.decode().replace("\n", "\r\n") + "\r\n  "
    assert bank_api.make_jwt("app", bank_api.normalize_key(text))


def test_normalize_key_refuses_other_text_without_echoing_it():
    with pytest.raises(ValidationError) as error:
        bank_api.normalize_key("secret-qui-n-est-pas-une-cle")
    assert error.value.status_code == 422 and "secret" not in error.value.message


def test_normalize_key_refuses_a_non_rsa_key():
    from cryptography.hazmat.primitives.asymmetric import ec

    pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    with pytest.raises(ValidationError):
        bank_api.normalize_key(pem.decode())


def test_start_authorization_sends_the_documented_body(api, seen):
    url = api.start_authorization("Boursorama Banque", "FR", "https://localhost:8000/retour-banque", "s1", 90 * 86400)
    body = seen["/auth"]
    assert url == "https://banque.test/login" and body["psu_type"] == "personal" and body["state"] == "s1"
    assert body["aspsp"] == {"name": "Boursorama Banque", "country": "FR"} and "valid_until" in body["access"]
    assert body["redirect_url"] == "https://localhost:8000/retour-banque"


def test_other_calls_use_the_documented_endpoints(api, seen):
    assert api.banks("FR")[0]["name"] == "Boursorama Banque"
    assert api.create_session("c1")["session_id"] == "s-1" and seen["/sessions"] == {"code": "c1"}
    assert api.session("s-1")["status"] == "AUTHORIZED"
    assert api.balances("uid-1") == [{"balance_type": "CLBD"}]
    api.close_session("s-1")
    calls = seen["queries"]
    assert ("GET", "/aspsps", {"country": "FR", "service": "AIS"}) in calls
    assert ("DELETE", "/sessions/s-1", {}) in calls


def test_errors_never_carry_the_token_or_the_key(monkeypatch, key_pem):
    tokens: list[str] = []

    def echoing_bank(request: httpx.Request) -> httpx.Response:
        token = request.headers["Authorization"].removeprefix("Bearer ")
        tokens.append(token)
        return httpx.Response(401, json={"message": f"Invalid token {token}"})

    def bank_down(request: httpx.Request) -> httpx.Response:
        tokens.append(request.headers["Authorization"].removeprefix("Bearer "))
        raise httpx.ConnectError("no network")

    errors = []
    for handler, kind in ((echoing_bank, bank_api.BankApiRefused), (bank_down, bank_api.BankApiUnavailable)):
        with pytest.raises(kind) as error:
            make_api(monkeypatch, key_pem, handler).application()
        errors.append(error.value)
    body = key_pem.decode().strip().splitlines()[1:-1]
    for error, token in zip(errors, tokens):
        shown = error.message + (error.message_fr or "") + "".join(traceback.format_exception(error))
        secrets = [token, token.rsplit(".", 1)[1][:20], "PRIVATE KEY", body[0][:30], body[-1][-20:]]
        assert not [secret for secret in secrets if secret in shown]


class FakeClock:
    """A monotonic clock moved by hand, in place of bank_api._clock."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_constants_keep_a_fetch_under_the_proxy_timeout():
    assert bank_api.TIMEOUT_SECONDS == 20 and bank_api.FETCH_DEADLINE_SECONDS == 45


def test_each_call_of_a_fetch_waits_no_longer_than_the_time_left(monkeypatch, key_pem):
    clock = FakeClock()
    monkeypatch.setattr(bank_api, "_clock", clock)
    calls: list[tuple[str, float, float]] = []
    pages = iter(range(10_000))

    def slow_bank(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.extensions["timeout"]["read"], clock.now))
        clock.now += 12                                                   # every answer takes 12 s
        if request.url.path.endswith("/balances"):
            return httpx.Response(200, json={"balances": []})
        return httpx.Response(200, json={"transactions": [], "continuation_key": f"k{next(pages)}"})

    api = make_api(monkeypatch, key_pem, slow_bank)
    with pytest.raises(bank_api.BankApiUnavailable, match="trop longue"):
        api.read_account("uid-1", None)
    started = calls[0][2]
    assert calls[0][0].endswith("/balances") and len(calls) > 2
    for _, timeout, at in calls:
        assert 0 < timeout <= min(bank_api.TIMEOUT_SECONDS, bank_api.FETCH_DEADLINE_SECONDS - (at - started))
    assert calls[-1][1] < bank_api.TIMEOUT_SECONDS                       # the last one was cut short
    assert clock.now - started < 50


def test_the_deadline_counts_the_balances_call(monkeypatch, key_pem):
    clock = FakeClock()
    monkeypatch.setattr(bank_api, "_clock", clock)
    paths: list[str] = []

    def bank(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/balances"):
            clock.now += bank_api.FETCH_DEADLINE_SECONDS + 1                # slow balances, nothing left
            return httpx.Response(200, json={"balances": []})
        return httpx.Response(200, json={"transactions": []})

    with pytest.raises(bank_api.BankApiUnavailable, match="trop longue"):
        make_api(monkeypatch, key_pem, bank).read_account("uid-1", None)
    assert paths == ["/accounts/uid-1/balances"]


def test_a_timeout_cut_short_by_the_deadline_says_the_fetch_was_too_long(monkeypatch, key_pem):
    clock = FakeClock()
    monkeypatch.setattr(bank_api, "_clock", clock)

    def bank(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/balances"):
            clock.now += bank_api.FETCH_DEADLINE_SECONDS - 5
            return httpx.Response(200, json={"balances": []})
        assert request.extensions["timeout"]["read"] == pytest.approx(5)
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(bank_api.BankApiUnavailable, match="trop longue"):
        make_api(monkeypatch, key_pem, bank).read_account("uid-1", None)


def test_parse_return_url():
    assert bank_api.parse_return_url("https://localhost:8000/retour-banque?state=s1&code=c1") == ("c1", "s1")
    for bad in (
        "n'importe quoi",
        "https://x.test/?state=s1",
        "https://x.test/?code=c1",
        "https://x.test/?error=access_denied&error_description=Cancelled+by+user",
    ):
        with pytest.raises(ValidationError):
            bank_api.parse_return_url(bad)
