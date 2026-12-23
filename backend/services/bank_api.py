"""Read-only client for the Enable Banking API (PSD2 account information).

This is the only module of the application that knows the Enable Banking API: URLs, token
format, request bodies and pagination. A change of provider, or of the API, touches one file.
Callers get plain dicts and two errors (BankApiUnavailable, BankApiRefused), never raw HTTP.

Only account information endpoints are used; the payment endpoints are never called. The
private key and the tokens built from it are never written to a log nor put in an error.
fetch_logo() downloads a bank's logo (public, no token) from the address the bank list gives,
for the tiles of the Banques tab.
"""

import base64
import json
import threading
import time
import weakref
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse, urlsplit

import httpx
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from backend.services.errors import ServiceError, ValidationError

API_ORIGIN = "https://api.enablebanking.com"
# The API refuses tokens that live longer than 24 hours; one hour is what the official sample uses.
JWT_TTL_SECONDS = 3600
# Longest wait for one call.
TIMEOUT_SECONDS = 20
# With less time than this left before the deadline, a call is not even sent.
MIN_CALL_SECONDS = 1.0
# Guards against a bank that would keep returning continuation keys: page cap and total time.
MAX_PAGES = 500
# Whole reading of an account (balances and every page of transactions), see read_account():
# kept under 50 s so that the answer comes before the 60 s a reverse proxy (nginx by default)
# waits in server mode; otherwise the user would get the proxy's 504 page instead of a message.
FETCH_DEADLINE_SECONDS = 45
DEADLINE_TEXT = "réponse trop longue à venir"
# Longest part of an API error text kept in a message.
MAX_ERROR_TEXT = 300
# Bank logos (fetch_logo): only from this host or its subdomains, in https, small and quick.
LOGO_HOST = "enablebanking.com"
LOGO_TIMEOUT_SECONDS = 5
LOGO_MAX_BYTES = 256 * 1024

# Replaced by an httpx.MockTransport in the tests, so that no test reaches the network.
_TRANSPORT: httpx.BaseTransport | None = None
# The clock of the deadlines, replaced by a hand-moved clock in the tests.
_clock = time.monotonic


class BankApiUnavailable(ServiceError):
    """The bank API could not be reached, or its answer is unusable (HTTP 503)."""

    status_code = 503

    def __init__(self, detail: str = "") -> None:
        text = f"Enable Banking est injoignable{' : ' + detail if detail else '.'}"
        super().__init__(text, text)


class BankApiReadStopped(BankApiUnavailable):
    """A reading given up (too long, or pages without end): the API answered, so not "injoignable"."""

    def __init__(self, detail: str) -> None:
        text = f"Lecture arrêtée chez la banque : {detail}."
        ServiceError.__init__(self, text, text)


def _network_failure(error: httpx.HTTPError) -> str:
    """French words for a network failure (the exception's English name says nothing to the user)."""
    if isinstance(error, httpx.TimeoutException):
        return "délai de réponse dépassé"
    if isinstance(error, httpx.ConnectError):
        return "connexion impossible, vérifiez l'accès à internet"
    return "échange interrompu"


class BankApiRefused(ServiceError):
    """The bank API answered with an error status (HTTP 502 for NovaCompte's own caller)."""

    status_code = 502

    def __init__(self, http_status: int, detail: str) -> None:
        text = f"Enable Banking a refusé la demande ({http_status}) : {detail}"
        super().__init__(text, text)
        self.http_status = http_status


def _b64url(raw: bytes) -> str:
    """Encode bytes as unpadded URL-safe base64, as JWT requires."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def make_jwt(app_id: str, key_pem: bytes, now: float | None = None) -> str:
    """Build the RS256 token Enable Banking expects on every call.

    Signed by hand with `cryptography` (already a project dependency) rather than adding PyJWT
    for one function. `now` is a Unix timestamp, only passed by the tests.
    """
    issued = int(time.time() if now is None else now)
    header = {"typ": "JWT", "alg": "RS256", "kid": app_id}
    payload = {"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": issued, "exp": issued + JWT_TTL_SECONDS}
    signing_input = ".".join(_b64url(json.dumps(part, separators=(",", ":")).encode()) for part in (header, payload))
    try:
        key = serialization.load_pem_private_key(key_pem, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm) as error:
        message = "Clé privée illisible : enregistrez de nouveau la configuration dans l'onglet Banques."
        raise ValidationError(message, message) from error
    signature = key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64url(signature)}"


def normalize_key(pem_text: str) -> bytes:
    """Clean a pasted or uploaded private key and check that it is an RSA key.

    Strips the spaces around, unifies the line endings (a key saved on Windows has CRLF) and
    returns the PEM bytes. The refusal never echoes the text: it may be a secret of another kind.
    """
    message = "Clé privée illisible : attendu le fichier .pem téléchargé depuis Enable Banking."
    cleaned = pem_text.strip().replace("\r\n", "\n").replace("\r", "\n")
    try:
        key = serialization.load_pem_private_key(cleaned.encode("utf-8"), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm) as error:
        raise ValidationError(message, message) from error
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValidationError(message, message)
    return (cleaned + "\n").encode("utf-8")


def parse_return_url(url: str) -> tuple[str, str]:
    """Extract `(code, state)` from the address the bank redirected the user to.

    Raises ValidationError (in French) when the bank reported an error, for example a refused
    consent, or when `code` or `state` is missing.
    """
    query = parse_qs(urlparse(url.strip()).query)
    if "error" in query:
        detail = (query.get("error_description") or [""])[0]
        text = f"La banque a refusé l'autorisation : {query['error'][0]} {detail}".rstrip()
        raise ValidationError(text, text)
    code = (query.get("code") or [""])[0]
    state = (query.get("state") or [""])[0]
    if not code or not state:
        text = "L'adresse de retour de la banque est incomplète : il manque le « code » ou le « state »."
        raise ValidationError(text, text)
    return code, state


def _logo_address_allowed(url: object) -> bool:
    """True for an https address on LOGO_HOST or one of its subdomains, default port, no credentials.

    The address comes from Enable Banking's bank list: checking it keeps NovaCompte from being
    sent to any other site by a changed list, and a look-alike host (enablebanking.com.evil,
    evilenablebanking.com) or a user@host trick does not pass.
    """
    if not isinstance(url, str) or not url:
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return (
        parts.scheme == "https"
        and parts.username is None
        and port in (None, 443)
        and (host == LOGO_HOST or host.endswith("." + LOGO_HOST))
    )


def _image_type(data: bytes) -> str | None:
    """Media type of a PNG, JPEG or WebP image read from its first bytes, None for anything else.

    The type the server announces is not trusted: NovaCompte serves the bytes again from its own
    origin, where an SVG (which may carry script) or an HTML page must never pass for a logo.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def fetch_logo(url: str | None) -> tuple[bytes, str] | None:
    """Download a bank's logo from the address of Enable Banking's bank list: `(bytes, media type)`.

    Returns None, silently, on every failure: address refused (see _logo_address_allowed),
    network error, status other than 200 (redirects are not followed), more than LOGO_MAX_BYTES,
    more than LOGO_TIMEOUT_SECONDS in all, or bytes that are not a PNG, JPEG or WebP image
    (_image_type). A missing logo only means the tile shows the bank's name, so no error ever
    reaches the user, and nothing is logged. No token is sent: the logos are public.

    The LOGO_TIMEOUT_SECONDS bound is one deadline for the whole download: httpx's timeouts
    apply per step (connection, each read) and none covers the name resolution, so the
    download runs in a daemon thread that the caller waits for LOGO_TIMEOUT_SECONDS at most.
    A thread given up on still ends by itself (httpx's own timeouts, the byte cap), its
    result unused; it holds no database session.
    """
    if not _logo_address_allowed(url):
        return None
    result: list[tuple[bytes, str] | None] = [None]

    def download() -> None:
        """Run _download_logo and keep its result for the waiting caller."""
        result[0] = _download_logo(url)

    worker = threading.Thread(target=download, name="logo-download", daemon=True)
    worker.start()
    worker.join(LOGO_TIMEOUT_SECONDS)
    return None if worker.is_alive() else result[0]


def _download_logo(url: str) -> tuple[bytes, str] | None:
    """Body of fetch_logo, without its overall deadline: one GET, streamed and checked as it comes.

    Stops at LOGO_MAX_BYTES, and when LOGO_TIMEOUT_SECONDS have passed between two blocks
    received (a server trickling bytes), so that an abandoned thread does not linger.
    """
    deadline = _clock() + LOGO_TIMEOUT_SECONDS
    data = bytearray()
    try:
        with httpx.Client(timeout=LOGO_TIMEOUT_SECONDS, transport=_TRANSPORT, follow_redirects=False) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    return None
                declared = response.headers.get("Content-Length", "")
                if declared.isdigit() and int(declared) > LOGO_MAX_BYTES:
                    return None
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > LOGO_MAX_BYTES or _clock() > deadline:
                        return None
    except Exception:  # best effort by design: any failure leaves the tile with the bank's name
        return None
    media_type = _image_type(bytes(data))
    return (bytes(data), media_type) if media_type else None


def _error_detail(response: httpx.Response, token: str) -> str:
    """Short description of an error answer: the JSON `message` when there is one, else the text.

    An API that echoes the request's token in its error would put it in a message shown to
    the user: the token, and its signature alone, are masked before the text is shortened.
    """
    detail = ""
    try:
        body = response.json()
        if isinstance(body, dict) and body.get("message"):
            detail = str(body["message"])
    except ValueError:
        pass
    text = detail or response.text
    for secret in (token, token.rsplit(".", 1)[-1]):
        text = text.replace(secret, "[jeton masqué]")
    return text[:MAX_ERROR_TEXT]


class BankApi:
    """Enable Banking client: signs each request and turns failures into the two service errors."""

    def __init__(self, app_id: str, key_pem: bytes) -> None:
        """`app_id` is the application id (the `kid` of the token), `key_pem` its private key."""
        self.app_id = app_id
        self._key_pem = key_pem
        self._http = httpx.Client(base_url=API_ORIGIN, timeout=TIMEOUT_SECONDS, transport=_TRANSPORT)
        # A client is built per request of the application: its connections are closed with it.
        weakref.finalize(self, self._http.close)

    def _call(self, method: str, path: str, deadline: float | None = None, **kwargs) -> dict:
        """Send one signed request and return the decoded JSON body ({} when the answer is empty).

        Raises BankApiUnavailable on a network failure (BankApiReadStopped when the deadline cut it short) or a success answer that is not a JSON
        object (a maintenance page), and BankApiRefused on an error status.
        The messages never contain the request headers, hence never the token (an API error
        text that echoes it is masked, see _error_detail).

        `deadline` (a _clock() value) bounds a call that is part of a longer reading: the call
        is not sent once the deadline has passed, and waits min(TIMEOUT_SECONDS, time left).
        httpx applies that timeout to each phase (connect, send, each read), so a bank that
        trickles its answer byte by byte could still overrun it slightly; any timeout cut
        short by the deadline is reported with DEADLINE_TEXT.
        """
        timeout = TIMEOUT_SECONDS
        if deadline is not None:
            remaining = deadline - _clock()
            if remaining < MIN_CALL_SECONDS:
                raise BankApiReadStopped(DEADLINE_TEXT)
            timeout = min(TIMEOUT_SECONDS, remaining)
        token = make_jwt(self.app_id, self._key_pem)
        headers = {"Authorization": f"Bearer {token}"}
        try:
            response = self._http.request(method, path, headers=headers, timeout=timeout, **kwargs)
        except httpx.HTTPError as error:
            if isinstance(error, httpx.TimeoutException) and timeout < TIMEOUT_SECONDS:
                raise BankApiReadStopped(DEADLINE_TEXT) from error
            raise BankApiUnavailable(_network_failure(error)) from error
        if not response.is_success:
            raise BankApiRefused(response.status_code, _error_detail(response, token))
        if not response.content:
            return {}
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise BankApiUnavailable("réponse illisible")
        return body

    def application(self) -> dict:
        """Describe the application: name, environment, active flag and registered return addresses."""
        return self._call("GET", "/application")

    def banks(self, country: str) -> list[dict]:
        """List the banks of `country` (ISO code) that offer account information."""
        return self._call("GET", "/aspsps", params={"country": country, "service": "AIS"}).get("aspsps") or []

    def start_authorization(self, bank: str, country: str, redirect_url: str, state: str, valid_seconds: int) -> str:
        """Ask for a read consent valid `valid_seconds` and return the bank page the user must open.

        `state` comes back unchanged in the redirect address, so the caller can match it.
        """
        body = {
            "access": {"valid_until": (datetime.now(timezone.utc) + timedelta(seconds=valid_seconds)).isoformat()},
            "aspsp": {"name": bank, "country": country},
            "state": state,
            "redirect_url": redirect_url,
            "psu_type": "personal",
        }
        url = self._call("POST", "/auth", json=body).get("url")
        if not url:
            raise BankApiUnavailable("la réponse ne donne pas l'adresse de la page de la banque")
        # The page is opened in the browser as given: nothing but https.
        if not isinstance(url, str) or not url.startswith("https://"):
            raise BankApiUnavailable("l'adresse donnée pour la page de la banque n'est pas en https")
        return url

    def create_session(self, code: str) -> dict:
        """Exchange the authorization `code` from the redirect for a session (id, accounts, validity)."""
        return self._call("POST", "/sessions", json={"code": code})

    def session(self, session_id: str) -> dict:
        """Read a session, in particular its `status` (AUTHORIZED while the consent lives)."""
        return self._call("GET", f"/sessions/{session_id}")

    def close_session(self, session_id: str) -> None:
        """End a session at the bank, which withdraws the consent."""
        self._call("DELETE", f"/sessions/{session_id}")

    def balances(self, uid: str, deadline: float | None = None) -> list[dict]:
        """Read the balances of the account identified by `uid` (`deadline`: see _call)."""
        return self._call("GET", f"/accounts/{uid}/balances", deadline=deadline).get("balances") or []

    def transactions(self, uid: str, date_from: date | None, deadline: float | None = None) -> list[dict]:
        """Read every page of an account's transactions, from `date_from`.

        With `date_from` at None the API looks for the longest period the bank allows
        (`strategy=longest`). Reading stops with BankApiUnavailable when the bank repeats a
        continuation key, sends more than MAX_PAGES pages, or passes `deadline` (a _clock()
        value; FETCH_DEADLINE_SECONDS from now when None): a slow bank must not hold the
        request forever. Each page waits at most the time left (see _call).
        """
        if deadline is None:
            deadline = _clock() + FETCH_DEADLINE_SECONDS
        params: dict[str, str] = {"strategy": "longest"} if date_from is None else {"date_from": date_from.isoformat()}
        transactions: list[dict] = []
        seen_keys: set[str] = set()
        for _ in range(MAX_PAGES):
            page = self._call("GET", f"/accounts/{uid}/transactions", deadline=deadline, params=params)
            transactions.extend(page.get("transactions") or [])
            key = page.get("continuation_key")
            if not key:
                return transactions
            if key in seen_keys:
                raise BankApiReadStopped("la banque renvoie deux fois la même clé de suite")
            seen_keys.add(key)
            params["continuation_key"] = key
        raise BankApiReadStopped(f"plus de {MAX_PAGES} pages de transactions")

    def read_account(self, uid: str, date_from: date | None) -> tuple[list[dict], list[dict]]:
        """Read an account's balances, then its transactions from `date_from`: `(balances, transactions)`.

        The single place where a fetch's deadline is set: FETCH_DEADLINE_SECONDS, counted
        from before the balances call, covers the whole reading, so that the answer (or the
        French DEADLINE_TEXT) comes back before a reverse proxy gives up (see the constant).
        """
        deadline = _clock() + FETCH_DEADLINE_SECONDS
        balances = self.balances(uid, deadline=deadline)
        return balances, self.transactions(uid, date_from, deadline=deadline)
