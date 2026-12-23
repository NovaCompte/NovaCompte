"""Bank connection on unexpected inputs: odd answers, a damaged key, a deleted account.

Enable Banking is played by httpx.MockTransport: no request leaves the machine.
"""

import shutil
import sqlite3
from datetime import date

import httpx
import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from backend.models import Account
from backend.services import accounts_service, bank_api, bank_sync
from backend.services.bank_statement import build_statement, statement_to_ofx
from backend.services.errors import ServiceError, ValidationError
from tests.test_bank_sync import APP_ID, KEY_TEXT, REDIRECT, FakeBank


def _api(monkeypatch, handler, key: str = KEY_TEXT) -> bank_api.BankApi:
    """A client whose requests are answered by `handler`."""
    monkeypatch.setattr(bank_api, "_TRANSPORT", httpx.MockTransport(handler))
    return bank_api.BankApi(APP_ID, key.encode())


@pytest.mark.parametrize("body", [b"<html>Maintenance</html>", b'["not", "an object"]'], ids=["html", "list"])
def test_a_success_answer_that_is_not_the_expected_json_is_a_french_503(monkeypatch, body):
    api = _api(monkeypatch, lambda request: httpx.Response(200, content=body))

    with pytest.raises(bank_api.BankApiUnavailable, match="réponse illisible"):
        api.banks("FR")


def test_an_authorization_answer_without_a_page_is_a_french_503(monkeypatch):
    api = _api(monkeypatch, lambda request: httpx.Response(200, json={}))

    with pytest.raises(bank_api.BankApiUnavailable, match="adresse"):
        api.start_authorization("Banque", "FR", REDIRECT, "state", 3600)


def test_a_damaged_stored_key_says_the_key_is_unreadable(monkeypatch):
    api = _api(monkeypatch, lambda request: httpx.Response(200, json={}), key="-----BEGIN PRIVATE KEY-----\nabc\n")

    with pytest.raises(ValidationError, match="Clé privée illisible"):
        api.application()


@pytest.fixture
def session(migrated_template_db, tmp_path, monkeypatch):
    """A migrated database and a configured fake Enable Banking."""
    from backend import database
    from tests.security_helpers import TEST_KEY

    path = tmp_path / "bank.db"
    shutil.copy(migrated_template_db, path)
    engine = database.create_db_engine(path, TEST_KEY)
    monkeypatch.setattr(bank_api, "_TRANSPORT", httpx.MockTransport(FakeBank().handler))
    with Session(engine) as db_session:
        bank_sync.save_config(db_session, APP_ID, KEY_TEXT)
        yield db_session
    engine.dispose()


def test_a_new_account_does_not_inherit_the_bank_feed_of_a_deleted_one(session):
    """SQLite gives the id of the last deleted row again: the link must not follow it."""
    from backend.models import BankAccountLink, BankSession

    connection = BankSession(bank_name="Banque", country="FR", status="authorized", redirect_url=REDIRECT)
    session.add(connection)
    session.commit()
    link = BankAccountLink(bank_session_id=connection.id, identification_hash="h", uid="u", name="Courant",
                           account_type="CACC")
    old = Account(name="Essai", type="courant", opening_date=date(2026, 1, 1))
    session.add_all([link, old])
    session.commit()
    bank_sync.set_link(session, link.id, old.id)
    old_id = old.id

    accounts_service.delete_account(session, old_id)
    new = Account(name="Livret", type="epargne", opening_date=date(2026, 1, 1))
    session.add(new)
    session.commit()

    assert new.id == old_id
    session.refresh(link)
    assert link.account_id is None


# C-227: the points the audit of 22/12/2026 had left open.


def test_the_http_client_is_closed_with_the_bank_client(monkeypatch):
    api = _api(monkeypatch, lambda request: httpx.Response(200, json={}))
    http = api._http

    del api

    assert http.is_closed


@pytest.mark.parametrize(
    "failure,said",
    [
        (httpx.ConnectError("x"), "connexion impossible"),
        (httpx.ReadTimeout("x"), "délai de réponse dépassé"),
        (httpx.RemoteProtocolError("x"), "échange interrompu"),
    ],
    ids=["connect", "timeout", "protocol"],
)
def test_an_unreachable_bank_api_is_said_in_french(monkeypatch, failure, said):
    def down(request):
        raise failure

    with pytest.raises(bank_api.BankApiUnavailable) as error:
        _api(monkeypatch, down).application()

    assert said in error.value.message and type(failure).__name__ not in error.value.message


def test_a_reading_that_never_ends_is_not_called_unreachable(monkeypatch):
    api = _api(monkeypatch, lambda request: httpx.Response(200, json={"continuation_key": "same"}))

    with pytest.raises(bank_api.BankApiUnavailable) as error:
        api.transactions("uid", None)

    assert error.value.message.startswith("Lecture arrêtée") and "injoignable" not in error.value.message


def test_a_call_is_not_sent_with_almost_no_time_left(monkeypatch):
    sent = []
    api = _api(monkeypatch, lambda request: sent.append(request) or httpx.Response(200, json={}))
    monkeypatch.setattr(bank_api, "_clock", lambda: 100.0)

    with pytest.raises(bank_api.BankApiUnavailable, match="trop longue"):
        api.balances("uid", deadline=100.2)

    assert sent == []


def test_a_bank_page_that_is_not_https_is_refused(monkeypatch):
    api = _api(monkeypatch, lambda request: httpx.Response(200, json={"url": "javascript:alert(1)"}))

    with pytest.raises(bank_api.BankApiUnavailable, match="https"):
        api.start_authorization("Banque", "FR", REDIRECT, "state", 3600)


def test_odd_balances_and_amounts_are_left_out_without_an_error():
    statement = build_statement(
        [{"status": "BOOK", "booking_date": "2026-12-01", "transaction_amount": "12.00"}],
        [{"balance_type": "CLBD", "balance_amount": "558.18"}, "nonsense"],
        "EUR",
        date(2026, 12, 10),
    )

    assert statement.lines == [] and statement.ledger_balance is None


def test_a_huge_label_is_cut_in_the_file_but_not_in_the_computed_id():
    def read(label):
        return build_statement(
            [{"status": "BOOK", "booking_date": "2026-12-01", "remittance_information": [label],
              "transaction_amount": {"amount": "1.00", "currency": "CHF"}}],
            [], "CHF", date(2026, 12, 10),
        )

    long = read("A" * 5000)
    content = statement_to_ofx(long).decode("cp1252")

    assert "<NAME>" + "A" * 255 + "\r\n" in content
    assert long.lines[0]["fitid"] != read("A" * 255).lines[0]["fitid"]
    assert "<CURDEF>CHF\r\n" in content, "the file says the currency of the account"


def test_a_session_is_closed_when_the_connection_cannot_be_saved(session, monkeypatch):
    bank = FakeBank()
    monkeypatch.setattr(bank_api, "_TRANSPORT", httpx.MockTransport(bank.handler))
    bank_sync.start_connection(session, "Boursorama Banque", "FR", None)
    real_commit = session.commit
    calls = []

    def commit():
        calls.append(None)
        if len(calls) == 2:  # the first one purges the stale requests
            raise OperationalError("INSERT", {}, sqlite3.OperationalError("database is locked"))
        real_commit()

    monkeypatch.setattr(session, "commit", commit)

    with pytest.raises(ServiceError, match="Impossible d'enregistrer la connexion"):
        bank_sync.complete_connection(session, f"{REDIRECT}?state={bank.last_state}&code=c1")

    assert bank.closed_sessions == ["s-1"]
