"""Tests of the bank connection service (backend/services/bank_sync.py): configuration,
connections and account links.

Enable Banking is played by FakeBank, a stateful httpx.MockTransport handler put in place of
bank_api._TRANSPORT: no request leaves the machine.
"""

import base64
import json
import logging
import sqlite3
import traceback
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, BankAccountLink, BankSession, BankSyncConfig, ImportBatch
from backend.services import bank_api, bank_sync
from backend.services.errors import NotFoundError, ServiceError, ValidationError

APP_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
REDIRECT = "https://localhost:8000/retour-banque"


def new_key_text() -> str:
    """A throwaway RSA private key in the PEM form the Enable Banking control panel downloads."""
    return (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        .decode()
    )


# Generated once per test run (key generation is the slow part).
KEY_TEXT = new_key_text()
NINETY_DAYS = 90 * 86400


class FakeBank:
    """Enable Banking as seen by the tests: answers the endpoints bank_sync uses and remembers.

    `calls` lists every request as (method, path); `last_state` is the `state` of the last
    authorization request; `closed_sessions` the session ids closed with DELETE /sessions/{id},
    `close_tokens` the signed token each of these closings came with; `events` gets
    "close <id>" for each closing, so a test can interleave its own events (commits).
    Each POST /sessions creates a new session id (s-1, s-2...) with two accounts whose
    `identification_hash` never changes while their `uid` changes after `new_uids()`;
    `card_hash` is the card's hash, set it to "hash-courant" to have the bank repeat a hash.
    Every account answers with `transactions` (three booked lines and a pending one) and
    `balances` (a closing balance of 558.18); `last_transactions_query` keeps the query of
    the last GET .../transactions, so a test can check the period asked for.
    A request to any other host than the API is a bank logo download (I-229): it answers
    `logo_bytes` with `logo_status` (or fails as the network when `logo_down`), records the
    address in `logo_requests` (not in `calls`) and runs `on_logo_request` first, when set.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.transactions: list[dict] = [
            {"entry_reference": "12345678901", "status": "BOOK", "booking_date": "2026-12-09",
             "transaction_amount": {"amount": "32.38", "currency": "EUR"}, "credit_debit_indicator": "DBIT",
             "remittance_information": ["CARTE 07/12/26 LIDL            2 CB*4372"]},
            {"entry_reference": "12345678902", "status": "BOOK", "booking_date": "2026-12-02",
             "transaction_amount": {"amount": "750.00", "currency": "EUR"}, "credit_debit_indicator": "CRDT",
             "remittance_information": ["VIR SEPA MLE", "MARGOT LAMBERT"]},
            {"entry_reference": "12345678903", "status": "BOOK", "booking_date": "2026-11-28",
             "transaction_amount": {"amount": "19.99", "currency": "EUR"}, "credit_debit_indicator": "DBIT",
             "remittance_information": ["PRLV SEPA FREE MOBILE"]},
            {"status": "PDNG", "value_date": "2026-12-10",
             "transaction_amount": {"amount": "4.20", "currency": "EUR"}, "credit_debit_indicator": "DBIT",
             "remittance_information": ["CARTE 10/12/26 BOULANGERIE"]},
        ]
        self.balances: list[dict] = [
            {"name": "Solde", "balance_type": "CLBD", "reference_date": "2026-12-10",
             "balance_amount": {"amount": "558.18", "currency": "EUR"}},
        ]
        self.last_transactions_query: dict | None = None
        self.closed_sessions: list[str] = []
        self.close_tokens: list[str] = []
        self.events: list[str] = []
        self.current_hash = "hash-courant"
        self.card_hash = "hash-carte"
        self.last_state: str | None = None
        self.last_auth: dict | None = None
        self.redirect_urls = [REDIRECT]
        self.aspsps = [
            {"name": "Boursorama Banque", "country": "FR", "maximum_consent_validity": NINETY_DAYS, "beta": False},
            {"name": "Banque Nouvelle", "country": "FR", "beta": True},
        ]
        self.logo_bytes = b"\x89PNG\r\n\x1a\n" + b"logo-de-la-banque" * 4
        self.logo_status = 200
        self.logo_down = False
        self.logo_requests: list[str] = []
        self.on_logo_request = None
        self._refusals: dict[str, int] = {}
        self.session_without_accounts = False
        self.only_current_account = False
        self._down = False
        self._sessions = 0
        self._uid_round = 1

    def refuse_all(self, code: int) -> None:
        """Answer every request with the HTTP status `code`."""
        self._refusals["*"] = code

    def refuse(self, path: str, code: int) -> None:
        """Answer requests to `path` (exact path) with the HTTP status `code`."""
        self._refusals[path] = code

    def go_down(self) -> None:
        """Make every request fail as if the network were down."""
        self._down = True

    def come_back(self) -> None:
        """Make the network work again after go_down()."""
        self._down = False

    def new_uids(self) -> None:
        """Give the accounts of the next sessions other uids, as a new consent does."""
        self._uid_round += 1

    def handler(self, request: httpx.Request) -> httpx.Response:
        """Answer one request like Enable Banking would."""
        if request.url.host != "api.enablebanking.com":
            return self._logo(request)
        path = request.url.path
        self.calls.append((request.method, path))
        if self._down:
            raise httpx.ConnectError("no network")
        refusal = self._refusals.get(path) or self._refusals.get("*")
        if refusal:
            return httpx.Response(refusal, json={"message": "Refused"})
        if path == "/application":
            return httpx.Response(200, json={
                "name": "Essai", "environment": "PRODUCTION", "active": True, "redirect_urls": self.redirect_urls,
            })
        if path == "/aspsps":
            return httpx.Response(200, json={"aspsps": self.aspsps})
        if path == "/auth":
            self.last_auth = json.loads(request.content)
            self.last_state = self.last_auth["state"]
            return httpx.Response(200, json={"url": "https://banque.test/login"})
        if path == "/sessions" and request.method == "POST":
            return httpx.Response(200, json=self._new_session())
        if path.startswith("/sessions/") and request.method == "DELETE":
            self.closed_sessions.append(path.rsplit("/", 1)[1])
            self.close_tokens.append(request.headers["Authorization"].removeprefix("Bearer "))
            self.events.append(f"close {self.closed_sessions[-1]}")
            return httpx.Response(204)
        if path.startswith("/accounts/") and path.endswith("/balances"):
            return httpx.Response(200, json={"balances": self.balances})
        if path.startswith("/accounts/") and path.endswith("/transactions"):
            self.last_transactions_query = dict(request.url.params)
            return httpx.Response(200, json={"transactions": self.transactions})
        return httpx.Response(404, json={"message": "unknown"})

    def _logo(self, request: httpx.Request) -> httpx.Response:
        """Answer a logo download (see the class docstring)."""
        if self.on_logo_request is not None:
            self.on_logo_request()
        self.logo_requests.append(str(request.url))
        if self.logo_down:
            raise httpx.ConnectError("no network")
        return httpx.Response(self.logo_status, content=self.logo_bytes, headers={"Content-Type": "image/png"})

    def _new_session(self) -> dict:
        """Body of POST /sessions: a current account with an IBAN and a card without one."""
        self._sessions += 1
        valid_until = datetime.now(timezone.utc) + timedelta(days=90)
        if self.session_without_accounts:
            return {"session_id": f"s-{self._sessions}", "access": {"valid_until": valid_until.isoformat()}, "accounts": []}
        body = {
            "session_id": f"s-{self._sessions}",
            "access": {"valid_until": valid_until.isoformat()},
            "accounts": [
                {
                    "uid": f"uid-{self._uid_round}-courant",
                    "identification_hash": self.current_hash,
                    "name": "Compte courant",
                    "cash_account_type": "CACC",
                    "account_id": {"iban": "FR7630001007941234567890143"},
                },
                {
                    "uid": f"uid-{self._uid_round}-carte",
                    "identification_hash": self.card_hash,
                    "name": "Carte Visa",
                    "cash_account_type": "CARD",
                    "account_id": {},
                },
            ],
        }
        if self.only_current_account:
            del body["accounts"][1:]
        return body


@pytest.fixture
def db():
    """Session on an in-memory database with the current schema."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def bank(monkeypatch) -> FakeBank:
    """The fake Enable Banking, wired in place of the network for every BankApi built afterwards."""
    fake = FakeBank()
    monkeypatch.setattr(bank_api, "_TRANSPORT", httpx.MockTransport(fake.handler))
    return fake


def add_account(db: Session, name: str, is_closed: bool = False) -> Account:
    """Insert and return a NovaCompte account."""
    account = Account(name=name, type="courant", opening_date=date(2026, 1, 1), is_closed=is_closed)
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


@pytest.fixture
def account(db) -> Account:
    """An open NovaCompte account."""
    return add_account(db, "Compte joint")


@pytest.fixture
def closed_account(db) -> Account:
    """A closed NovaCompte account."""
    return add_account(db, "Ancien compte", is_closed=True)


def connect(db: Session, bank: FakeBank) -> dict:
    """Declare the application when needed, then connect Boursorama through the pasted address."""
    if not bank_sync.status(db)["configured"]:
        bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    return bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&code=c1")


def links(db: Session) -> list[dict]:
    """Account rows of the first connection, as status() shows them."""
    return bank_sync.status(db)["sessions"][0]["accounts"]


def first_link(db: Session) -> dict:
    """First account row of the first connection."""
    return links(db)[0]


# Tests given by the plan (verbatim).


def test_save_config_verifies_first_and_status_never_shows_the_key(db, bank):
    info = bank_sync.save_config(db, APP_ID, KEY_TEXT)
    assert info["name"] == "Essai" and info["redirect_urls"] == [REDIRECT]
    status = bank_sync.status(db)
    assert status["configured"] and status["application_id"] == APP_ID
    assert "BEGIN" not in json.dumps(status) and "private_key" not in json.dumps(status)


def test_save_config_stores_nothing_when_enable_banking_refuses(db, bank):
    bank.refuse_all(401)
    with pytest.raises(bank_api.BankApiRefused):
        bank_sync.save_config(db, APP_ID, KEY_TEXT)
    assert bank_sync.status(db)["configured"] is False


def test_status_reads_only_the_database(db, bank):
    connect(db, bank)
    bank.calls.clear()
    bank_sync.status(db)
    assert bank.calls == []


def test_connect_a_bank_with_the_pasted_address(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    started = bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    assert started == {"url": "https://banque.test/login", "redirect_url": REDIRECT}
    status = bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&code=c1")
    (connection,) = status["sessions"]
    assert connection["state"] == "authorized" and len(connection["accounts"]) == 2
    assert all(a["account_id"] is None for a in connection["accounts"])
    assert connection["accounts"][0]["iban_masked"] == "FR76...0143"


@pytest.mark.parametrize("pasted", ["n'importe quoi", REDIRECT + "?state=autre&code=c1",
                                    REDIRECT + "?error=access_denied&error_description=Cancelled+by+user"])
def test_unusable_pasted_address_stores_no_connection(db, bank, pasted):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    with pytest.raises(ValidationError):
        bank_sync.complete_connection(db, pasted)
    assert bank_sync.status(db)["sessions"] == []


def test_code_already_used_stores_no_connection(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    bank.refuse("/sessions", 422)
    with pytest.raises(bank_api.BankApiRefused):
        bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&code=c1")
    assert bank_sync.status(db)["sessions"] == []


def test_delete_connection_closes_the_session_and_drops_its_links(db, bank, account):
    connect(db, bank); bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    bank_sync.delete_connection(db, bank_sync.status(db)["sessions"][0]["id"])
    assert bank_sync.status(db)["sessions"] == [] and bank.closed_sessions == ["s-1"]
    with pytest.raises(NotFoundError):
        bank_sync.delete_connection(db, 99999)


def test_reconnecting_keeps_the_links_by_identification_hash(db, bank, account):
    connect(db, bank); link = first_link(db); bank_sync.set_link(db, link["link_id"], account.id)
    bank.new_uids()                                            # same identification_hash, other uid
    connect(db, bank)
    (connection,) = bank_sync.status(db)["sessions"]
    assert [a["account_id"] for a in connection["accounts"]] == [account.id, None]
    assert bank.closed_sessions == ["s-1"]


def test_set_link_refusals(db, bank, account, closed_account):
    connect(db, bank); first, second = links(db)
    bank_sync.set_link(db, first["link_id"], account.id)
    for target in (closed_account.id, 99999, account.id):      # closed, unknown, already taken
        with pytest.raises(ValidationError):
            bank_sync.set_link(db, second["link_id"], target)
    assert bank_sync.set_link(db, first["link_id"], None)["account_id"] is None


def test_delete_config_wipes_everything_even_when_enable_banking_is_down(db, bank, account):
    connect(db, bank); bank.go_down()
    bank_sync.delete_config(db)
    assert bank_sync.status(db) == {"configured": False, "application_id": None, "sessions": []}


# Decisions of the plan that the tests above do not cover.


def test_api_for_without_configuration_is_refused(db, bank):
    with pytest.raises(ValidationError, match="non configurée"):
        bank_sync.api_for(db)
    assert bank.calls == []


def test_refused_key_is_never_echoed(db, bank):
    with pytest.raises(ValidationError) as error:
        bank_sync.save_config(db, APP_ID, "secret-qui-n-est-pas-une-cle")
    assert "secret" not in error.value.message and bank.calls == []
    bank.refuse_all(401)
    with pytest.raises(bank_api.BankApiRefused) as error:
        bank_sync.save_config(db, APP_ID, KEY_TEXT)
    assert "BEGIN" not in error.value.message


def test_list_banks_gives_days_and_the_return_addresses(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    listed = bank_sync.list_banks(db, "fr")
    assert listed["redirect_urls"] == [REDIRECT]
    assert listed["banks"] == [
        {"name": "Banque Nouvelle", "country": "FR", "max_days": None, "beta": True},
        {"name": "Boursorama Banque", "country": "FR", "max_days": 90, "beta": False},
    ]


def test_consent_lasts_a_day_less_than_the_bank_allows_or_ninety_days(db, bank):
    # Asking for exactly the maximum was refused by Enable Banking on 10/12/2026 ("ASPSP does
    # not support consent validity more than 15552000 seconds in the future"): the clocks differ.
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank.aspsps[0]["maximum_consent_validity"] = 15552000
    for name, days in (("Boursorama Banque", 179), ("Banque Nouvelle", 90)):
        bank_sync.start_connection(db, name, "FR", None)
        asked = datetime.fromisoformat(bank.last_auth["access"]["valid_until"]) - datetime.now(timezone.utc)
        assert abs(asked - timedelta(days=days)) < timedelta(minutes=1)


def test_a_very_short_bank_consent_is_asked_as_is(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank.aspsps[0]["maximum_consent_validity"] = 86400
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    asked = datetime.fromisoformat(bank.last_auth["access"]["valid_until"]) - datetime.now(timezone.utc)
    assert timedelta(hours=23) < asked <= timedelta(days=1)


def test_return_address_must_be_one_of_the_application(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank.redirect_urls = ["https://a.test/retour", "https://b.test/retour"]
    assert bank_sync.start_connection(db, "Boursorama Banque", "FR", "https://b.test/retour")["redirect_url"] == "https://b.test/retour"
    assert bank.last_auth["redirect_url"] == "https://b.test/retour"
    with pytest.raises(ValidationError):
        bank_sync.start_connection(db, "Boursorama Banque", "FR", "https://autre.test/retour")
    bank.redirect_urls = []
    with pytest.raises(ValidationError, match="panneau de contrôle"):
        bank_sync.start_connection(db, "Boursorama Banque", "FR", None)


def test_unknown_bank_is_refused_and_stores_nothing(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    with pytest.raises(ValidationError):
        bank_sync.start_connection(db, "Banque Imaginaire", "FR", None)
    assert db.exec(select(BankSession)).all() == []


def test_pending_requests_older_than_an_hour_are_forgotten(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    old_state = bank.last_state
    pending = db.exec(select(BankSession)).one()
    pending.created_at = datetime.now(timezone.utc) - timedelta(hours=2)
    db.add(pending)
    db.commit()
    with pytest.raises(ValidationError, match="aucune connexion en cours"):
        bank_sync.complete_connection(db, f"{REDIRECT}?state={old_state}&code=c1")
    assert db.exec(select(BankSession)).all() == []


def test_expired_connection_and_vanished_or_closed_account(db, bank, account):
    connect(db, bank)
    bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    connection = db.exec(select(BankSession)).one()
    connection.valid_until = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.add(connection)
    account.is_closed = True
    db.add(account)
    db.commit()
    shown = bank_sync.status(db)["sessions"][0]
    assert shown["state"] == "expired"
    assert (shown["accounts"][0]["account_id"], shown["accounts"][0]["account_name"]) == (None, None)


def test_last_import_at_comes_from_the_latest_bank_import(db, bank, account):
    connect(db, bank)
    row = bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    assert row["account_name"] == "Compte joint" and row["last_import_at"] is None
    when = datetime(2026, 12, 9, 8, 30, tzinfo=timezone.utc)
    db.add(ImportBatch(account_id=account.id, filename="banque-boursorama-banque-2026-12-09.ofx", format="OFX", imported_at=when))
    db.add(ImportBatch(account_id=account.id, filename="releve.qif", format="QIF", imported_at=when + timedelta(days=1)))
    db.commit()
    assert first_link(db)["last_import_at"] == when


def signed_by(token: str, app_id: str, key_text: str) -> bool:
    """Whether `token` names `app_id` as its key id and carries a valid signature of `key_text`."""
    header, payload, signature = token.split(".")
    if json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4)))["kid"] != app_id:
        return False
    public_key = serialization.load_pem_private_key(key_text.encode(), password=None).public_key()
    raw = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    try:
        public_key.verify(raw, f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        return False
    return True


def test_other_application_closes_old_connections_with_the_old_key(db, bank, account):
    connect(db, bank); bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    bank_sync.start_connection(db, "Banque Nouvelle", "FR", None)     # a pending request too
    other_app, other_key = "ffffffff-0000-1111-2222-333333333333", new_key_text()
    bank_sync.save_config(db, other_app, other_key)
    assert bank.closed_sessions == ["s-1"] and signed_by(bank.close_tokens[0], APP_ID, KEY_TEXT)
    assert bank_sync.status(db) == {"configured": True, "application_id": other_app, "sessions": []}
    assert db.exec(select(BankSession)).all() == [] and db.exec(select(BankAccountLink)).all() == []


def test_new_key_for_the_same_application_keeps_the_connections(db, bank, account):
    connect(db, bank); bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    bank_sync.save_config(db, APP_ID, new_key_text())
    assert bank.closed_sessions == []
    assert first_link(db)["account_id"] == account.id


# Fix round 1: closing after the commit, resilience, one account per link.


def record_commits(db: Session, bank: FakeBank) -> None:
    """Add "commit" to bank.events at each commit of `db`, to check the order of commits and closings."""
    event.listen(db, "after_commit", lambda _session: bank.events.append("commit"))


def test_old_sessions_are_closed_only_after_the_commit(db, bank):
    connect(db, bank); record_commits(db, bank)
    connect(db, bank)                                                   # reconnection
    assert bank.events[-2:] == ["commit", "close s-1"]
    bank_sync.delete_connection(db, bank_sync.status(db)["sessions"][0]["id"])
    assert bank.events[-2:] == ["commit", "close s-2"]
    connect(db, bank)
    bank_sync.delete_config(db)
    assert bank.events[-2:] == ["commit", "close s-3"]


@pytest.mark.parametrize("failure", ["down", "refused"])
def test_delete_connection_succeeds_locally_when_enable_banking_fails(db, bank, failure):
    connect(db, bank)
    if failure == "down":
        bank.go_down()
    else:
        bank.refuse("/sessions/s-1", 500)
    bank_sync.delete_connection(db, bank_sync.status(db)["sessions"][0]["id"])
    assert bank_sync.status(db)["sessions"] == [] and db.exec(select(BankAccountLink)).all() == []


def test_pending_request_survives_an_unreachable_enable_banking(db, bank):
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    address = f"{REDIRECT}?state={bank.last_state}&code=c1"
    bank.go_down()
    with pytest.raises(bank_api.BankApiUnavailable):
        bank_sync.complete_connection(db, address)
    bank.come_back()
    (connection,) = bank_sync.complete_connection(db, address)["sessions"]
    assert connection["state"] == "authorized"


def test_reconnection_gives_a_new_money_account_to_one_link_only(db, bank, account):
    connect(db, bank); bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    bank.card_hash = "hash-courant"                                     # the bank repeats a hash
    connect(db, bank)
    former, new = linked_per_connection(db)
    assert former == [("Carte Visa", None)]                             # its hash did not come back
    assert [account_id for _, account_id in new] == [account.id, None]


def test_reconnection_never_matches_an_empty_hash(db, bank, account):
    bank.card_hash = ""
    connect(db, bank); bank_sync.set_link(db, links(db)[1]["link_id"], account.id)
    bank.new_uids()
    connect(db, bank)
    assert linked_per_connection(db) == [
        [("Carte Visa", account.id)],                                   # not recognized: it stays
        [("Compte courant", None), ("Carte Visa", None)],
    ]


# Final review: the key never reaches an error, a log or a repr.


def key_fragments() -> list[str]:
    """Pieces of KEY_TEXT that must never be shown: the PEM header, the start and the end of its body."""
    body = KEY_TEXT.strip().splitlines()[1:-1]
    return ["PRIVATE KEY", body[0][:30], body[-1][-20:]]


def locked_database(*_args) -> None:
    """Stand-in for Session.commit: fail as SQLite does, with the bound parameters (the key) in the error."""
    raise OperationalError(
        "UPDATE bank_sync_config SET private_key_pem=? WHERE bank_sync_config.id = ?",
        (KEY_TEXT, 1),
        sqlite3.OperationalError("database is locked"),
    )


@pytest.mark.parametrize("action", ["save", "delete"])
def test_database_failure_on_the_config_never_carries_the_key(db, bank, monkeypatch, caplog, action):
    if action == "delete":
        bank_sync.save_config(db, APP_ID, KEY_TEXT)
    with caplog.at_level(logging.DEBUG), monkeypatch.context() as patch:
        patch.setattr(db, "commit", locked_database)
        with pytest.raises(ServiceError) as error:
            bank_sync.save_config(db, APP_ID, KEY_TEXT) if action == "save" else bank_sync.delete_config(db)
    assert "Impossible" in error.value.message and error.value.message_fr == error.value.message
    assert error.value.__cause__ is None and error.value.__suppress_context__
    shown = error.value.message + "".join(traceback.format_exception(error.value)) + caplog.text
    assert not [fragment for fragment in key_fragments() if fragment in shown]
    assert bank_sync.status(db)["configured"] is (action == "delete")


def test_config_repr_never_shows_the_key():
    config = BankSyncConfig(id=1, application_id=APP_ID, private_key_pem=KEY_TEXT)
    assert APP_ID in repr(config)
    assert not [fragment for fragment in key_fragments() if fragment in repr(config) + str(config)]


def test_a_session_without_any_account_is_still_stored(db, bank, caplog):
    """C-231: no account (restricted application, accounts not linked): the connection is kept and the log says so."""
    bank.session_without_accounts = True
    caplog.set_level("INFO", logger="backend.services.bank_sync")
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    status = bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&code=c1")
    assert status["sessions"][0]["accounts"] == []
    assert "« Boursorama Banque » : 0 compte(s) donné(s) par Enable Banking" in caplog.text


def test_a_refused_end_of_connection_writes_its_reason_without_code_or_state(db, bank, caplog):
    """C-232: the reason of a refusal is in the log, the code and the state are not."""
    caplog.set_level("INFO", logger="backend.services.bank_sync")
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    with pytest.raises(ValidationError):
        bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&error=server_error")
    assert "Fin de connexion bancaire refusée : La banque a refusé l'autorisation : server_error" in caplog.text
    assert bank.last_state not in caplog.text


# C-271 and I-223: a reconnection only replaces a connection it shares an account with.


def test_a_reconnection_without_any_account_keeps_the_links(db, bank, account):
    """C-271: an empty answer (restricted application, bank hiccup) erased every link."""
    connect(db, bank); bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    bank.session_without_accounts = True

    connect(db, bank)

    kept, empty = bank_sync.status(db)["sessions"]
    assert [a["account_id"] for a in kept["accounts"]] == [account.id, None]
    assert empty["accounts"] == []
    assert bank.closed_sessions == []


def test_a_second_login_at_the_same_bank_is_kept_beside_the_first(db, bank, account):
    """I-223: another person's access to the same bank shares no account with the first one."""
    connect(db, bank); bank_sync.set_link(db, first_link(db)["link_id"], account.id)
    bank.current_hash, bank.card_hash = "hash-conjoint", "hash-carte-conjoint"

    connect(db, bank)

    first, second = bank_sync.status(db)["sessions"]
    assert [a["account_id"] for a in first["accounts"]] == [account.id, None]
    assert [a["account_id"] for a in second["accounts"]] == [None, None]
    assert bank.closed_sessions == []


def linked_per_connection(db: Session) -> list[list[tuple[str, int | None]]]:
    """(bank account name, NovaCompte account) of each connection."""
    return [
        [(a["name"], a["account_id"]) for a in connection["accounts"]]
        for connection in bank_sync.status(db)["sessions"]
    ]


def connect_and_link(db: Session, bank: FakeBank, *accounts: Account) -> None:
    """Connect, then link the accounts of the newest connection to these NovaCompte accounts, in order."""
    connect(db, bank)
    rows = bank_sync.status(db)["sessions"][-1]["accounts"]
    for row, account in zip(rows, accounts):
        bank_sync.set_link(db, row["link_id"], account.id)


def test_a_joint_account_moves_to_the_second_login_and_the_other_accounts_stay(db, bank, account):
    """A couple: the second login shares the joint account only."""
    own = add_account(db, "Carte de Camille")
    connect_and_link(db, bank, account, own)
    bank.card_hash = "hash-carte-conjoint"

    connect(db, bank)

    assert linked_per_connection(db) == [
        [("Carte Visa", own.id)],
        [("Compte courant", account.id), ("Carte Visa", None)],
    ]
    assert bank.closed_sessions == [], "the first login's consent still reads its own account"


def test_an_account_unticked_at_the_renewal_stays_on_the_former_connection(db, bank, account):
    card = add_account(db, "Carte")
    connect_and_link(db, bank, account, card)
    bank.only_current_account = True

    connect(db, bank)

    assert linked_per_connection(db) == [[("Carte Visa", card.id)], [("Compte courant", account.id)]]
    assert bank.closed_sessions == []


def test_each_former_connection_gives_up_only_the_accounts_found_again(db, bank, account):
    first_card, second_current, second_card = (add_account(db, name) for name in ("C1", "B2", "C2"))
    connect_and_link(db, bank, account, first_card)
    bank.current_hash, bank.card_hash = "hash-b", "hash-b-carte"
    connect_and_link(db, bank, second_current, second_card)
    bank.current_hash, bank.card_hash = "hash-courant", "hash-b"

    connect(db, bank)

    assert linked_per_connection(db) == [
        [("Carte Visa", first_card.id)],
        [("Carte Visa", second_card.id)],
        [("Compte courant", account.id), ("Carte Visa", second_current.id)],
    ]
    assert bank.closed_sessions == []


def test_a_former_connection_emptied_by_the_new_one_is_closed(db, bank, account):
    connect_and_link(db, bank, account)
    bank.only_current_account = True
    bank.card_hash = "hash-carte"
    connect(db, bank)  # the card stays on the first connection
    bank.only_current_account = False
    bank.current_hash = "hash-autre"

    connect(db, bank)  # gives the card again: the first connection is now empty

    assert linked_per_connection(db) == [
        [("Compte courant", account.id)],
        [("Compte courant", None), ("Carte Visa", None)],
    ]
    assert bank.closed_sessions == ["s-1"]


def test_renewing_a_connection_that_never_got_an_account_replaces_it(db, bank):
    """The restricted-application path: connect, link the accounts at Enable Banking, renew."""
    bank.session_without_accounts = True
    connect(db, bank)
    bank.session_without_accounts = False

    connect(db, bank)

    (connection,) = bank_sync.status(db)["sessions"]
    assert len(connection["accounts"]) == 2
    assert bank.closed_sessions == ["s-1"]
