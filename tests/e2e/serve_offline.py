"""Run the NovaCompte server for the end-to-end tests, cut off from the internet.

market_data, bank_api and update_check are the only modules that reach the internet (Yahoo,
Euronext, Enable Banking, GitHub). Here their transports are httpx.MockTransport: market_data gets the answers recorded
in tests/fixtures/market, so the Bourse tab, the online prices and the security lookup work the
same on every run, offline; bank_api gets fake_enable_banking, an invented application with
invented banks, accounts and operations, so the bank connection screens can be played for real
(the guide screenshots, tests/e2e/test_e2e_bank_sync_captures.py). Its bank list gives a logo to
"Banque Azur" only, served as an invented PNG (logo_png), so the Banques tab shows both kinds of tile.

Usage (by tests/e2e/conftest.py): python -m tests.e2e.serve_offline <port> [--stoppable | --launcher]
Without option a route that asks the server to stop or restart is not obeyed (one server for the
whole run). The first-launch tests own their server: --stoppable stops it as start.bat does,
--launcher as the installed application does, with exit code RESTART when it must be started again.
NEWMONEY_SETTINGS must point at the settings file of a scratch data folder.
"""

import json
import math
import os
import struct
import sys
import threading
import time
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import uvicorn

from backend.services import bank_api, data_folder, market_data, update_check
from tests import fast_database  # noqa: F401

RESTART = 75
"""Exit code of --launcher when the application asked to be started again."""

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "market"
# Trading symbol on Euronext Paris -> ISIN: what the fake Euronext search knows.
EURONEXT_PARIS = {"AI": "FR0000120073", "CW8": "LU1681043599", "SU": "FR0000121972"}
# Symbols Yahoo "does not know" (HTTP 404 with chart.error), to exercise the error paths.
UNKNOWN = {"ZZZZ.PA"}


def _fixture(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fake_internet(request: httpx.Request) -> httpx.Response:
    """Answer Yahoo and Euronext requests from the recorded fixtures; refuse anything else."""
    host, path = request.url.host, request.url.path
    if host == "live.euronext.com":
        query = request.url.params.get("q", "").upper()
        isin = EURONEXT_PARIS.get(query)
        hits = [{"isin": isin, "mic": "XPAR", "label": f"<span class='name'>X</span><span class='symbol'>{query}</span>"}] if isin else []
        return httpx.Response(200, json=hits + [{"isin": "", "mic": "", "label": "See all results"}])
    if host.endswith("finance.yahoo.com"):
        if path.endswith("/finance/search"):
            return httpx.Response(200, json=_fixture("search_air_liquide.json"))
        symbol = path.rsplit("/", 1)[-1]
        if symbol in UNKNOWN:
            return httpx.Response(404, json=_fixture("chart_unknown.json"))
        name = "chart_AI.PA_1d.json" if request.url.params.get("range") == "1d" else "chart_AI.PA_1y.json"
        return httpx.Response(200, json=_fixture(name))
    return httpx.Response(599, json={"error": f"no internet in the end-to-end tests: {host}"})


# Invented Enable Banking: one application, banks of France, one bank's accounts and operations.
FAKE_APPLICATION = {
    "name": "Mon budget", "environment": "PRODUCTION", "active": True,
    "redirect_urls": ["https://localhost:8000/retour-banque"],
}
FAKE_LOGO_URL = "https://enablebanking.com/brands/FR/Banque%20Azur/"
FAKE_BANKS = [
    {"name": "Banque Azur", "country": "FR", "maximum_consent_validity": 90 * 86400, "logo": FAKE_LOGO_URL},
    {"name": "Banque du Littoral", "country": "FR", "maximum_consent_validity": 180 * 86400},
    {"name": "Caisse Exemple", "country": "FR", "maximum_consent_validity": 90 * 86400},
    {"name": "Crédit des Vallées", "country": "FR", "maximum_consent_validity": 180 * 86400},
    {"name": "Néobanque Démo", "country": "FR", "maximum_consent_validity": 90 * 86400, "beta": True},
]
FAKE_ACCOUNTS = [
    {"uid": "uid-courant", "identification_hash": "hash-courant", "name": "Compte courant",
     "cash_account_type": "CACC", "account_id": {"iban": "FR7630004000031234567890143"}},
    {"uid": "uid-carte", "identification_hash": "hash-carte", "name": "Carte bancaire",
     "cash_account_type": "CARD", "account_id": {}},
]
# (days before today, label, amount, status): one pending card payment, left out of the import.
FAKE_OPERATIONS = [
    (1, "CB BOULANGERIE DU MARCHE", "-4.80", "BOOK"),
    (2, "PRLV SEPA ENERGIE EXEMPLE", "-72.40", "BOOK"),
    (3, "CB SUPERMARCHE EXEMPLE", "-63.17", "BOOK"),
    (4, "VIR SEPA SALAIRE EXEMPLE SA", "2150.00", "BOOK"),
    (6, "CB PHARMACIE DU CENTRE", "-12.90", "BOOK"),
    (0, "CB RESTAURANT EXEMPLE", "-38.50", "PDNG"),
]


def logo_png(width: int = 240, height: int = 72) -> bytes:
    """An invented bank logo, as PNG bytes: a blue disc with a white wave, then two bars for a name.

    Drawn pixel by pixel and packed with zlib (no imaging library in the test dependencies).
    """
    rows = []
    for y in range(height):
        row = bytearray([0])                                    # PNG filter: none
        for x in range(width):
            dx, dy = x - height / 2, y - height / 2
            in_disc = dx * dx + dy * dy <= (height / 2 - 4) ** 2
            wave = abs(y - (height / 2 + 7 * math.sin(x / 6))) < 4
            bar = (height + 12 <= x <= width - 12) and (22 <= y <= 34 or 42 <= y <= 50 and x <= width - 60)
            if in_disc:
                pixel = (255, 255, 255) if wave else (29, 106, 196)
            elif bar:
                pixel = (24, 49, 94) if y <= 34 else (29, 106, 196)
            else:
                pixel = (255, 255, 255)
            row.extend(pixel)
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8 bits, RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")


def fake_enable_banking(request: httpx.Request) -> httpx.Response:
    """Answer the account information calls of bank_api like Enable Banking, with invented data.

    The authorization page is https://banque-simulee.test/autoriser?state=<state> (never loaded:
    the test reads the state from it and builds the return address the bank would give).
    Every call must carry a bearer token, as bank_api always sends one, except the logo
    download (public, on enablebanking.com, see FAKE_LOGO_URL).
    """
    if str(request.url) == FAKE_LOGO_URL:
        return httpx.Response(200, content=logo_png(), headers={"Content-Type": "image/png"})
    if not request.headers.get("Authorization", "").startswith("Bearer "):
        return httpx.Response(401, json={"message": "missing token"})
    method, path = request.method, request.url.path
    today = date.today()
    if path == "/application":
        return httpx.Response(200, json=FAKE_APPLICATION)
    if path == "/aspsps":
        country = request.url.params.get("country")
        return httpx.Response(200, json={"aspsps": [bank for bank in FAKE_BANKS if bank["country"] == country]})
    if path == "/auth" and method == "POST":
        state = json.loads(request.content)["state"]
        return httpx.Response(200, json={"url": f"https://banque-simulee.test/autoriser?state={state}"})
    if path == "/sessions" and method == "POST":
        valid_until = datetime.now(timezone.utc) + timedelta(days=90)
        return httpx.Response(200, json={"session_id": "session-simulee", "access": {"valid_until": valid_until.isoformat()},
                                         "accounts": FAKE_ACCOUNTS})
    if path.startswith("/sessions/"):
        return httpx.Response(200, json={} if method == "DELETE" else {"status": "AUTHORIZED"})
    if path.endswith("/balances"):
        return httpx.Response(200, json={"balances": [{"balance_type": "CLBD", "reference_date": today.isoformat(),
                                                       "balance_amount": {"amount": "1842.63", "currency": "EUR"}}]})
    if path.endswith("/transactions"):
        transactions = [{
            "entry_reference": f"ref-{index}", "status": status, "booking_date": (today - timedelta(days=days)).isoformat(),
            "transaction_amount": {"amount": amount.lstrip("-"), "currency": "EUR"},
            "credit_debit_indicator": "DBIT" if amount.startswith("-") else "CRDT",
            "remittance_information": [label],
        } for index, (days, label, amount, status) in enumerate(FAKE_OPERATIONS)]
        return httpx.Response(200, json={"transactions": transactions})
    return httpx.Response(404, json={"message": f"unknown route of the fake Enable Banking: {method} {path}"})


def _run_like_the_launcher(server: uvicorn.Server) -> int:
    """Run server and stop it on the requests the launcher reads; return RESTART when it must come back."""
    from backend import runtime

    def obey() -> None:
        while not (runtime.restart_requested() or runtime.stop_requested()):
            time.sleep(0.1)
        server.should_exit = True

    threading.Thread(target=obey, daemon=True).start()
    server.run()
    return RESTART if runtime.restart_requested() else 0


def fake_github(request: httpx.Request) -> httpx.Response:
    """Answer the search of a new version: 99.0.0 is out."""
    page = f"https://github.com/{update_check.PUBLIC_REPO}/releases/tag/v99.0.0"
    return httpx.Response(200, json={"tag_name": "v99.0.0", "html_url": page})


def main() -> int:
    """Patch the market data, bank and GitHub transports, then serve the application on 127.0.0.1:<port>.

    The code folder is replaced by an empty one: the first-launch screen offers to MOVE the data/
    folder found next to the code, which on the developer's PC could be a real one.
    """
    market_data._TRANSPORT = httpx.MockTransport(fake_internet)
    bank_api._TRANSPORT = httpx.MockTransport(fake_enable_banking)
    update_check._TRANSPORT = httpx.MockTransport(fake_github)
    data_folder.legacy_root = lambda: Path(os.environ["NEWMONEY_SETTINGS"]).parent / "code-folder"
    from backend import runtime
    from backend.main import app  # imported after the patch, settings read from NEWMONEY_SETTINGS

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning"))
    mode = sys.argv[2] if len(sys.argv) > 2 else ""
    if mode == "--launcher":
        return _run_like_the_launcher(server)
    if mode == "--stoppable":
        runtime.attach_server(server)
    server.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
