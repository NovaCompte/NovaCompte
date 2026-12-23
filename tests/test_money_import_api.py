"""Tests for the Money (.mny) import: the service backend/services/mny_rebuild.py and POST /imports/money.

The Java extraction is replaced by a function that returns fictitious tables (or raises the wanted
error); tests/test_mny_extract.py and tests/test_mny_stream_java.py cover the real extraction.
"""

import copy
import logging
import os
import threading
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from backend import database
from backend.main import app
from backend.models import Account, Person, Transaction
from backend.security import guard, sqlcipher
from backend.security.state import security_state
from backend.services import mny_extract, mny_rebuild
from backend.services.errors import ValidationError
from tests.security_helpers import TEST_KEY
from tests.test_mny_import import _tables
from tests.test_mny_portfolio import _essay

PASSWORD = "mot-de-passe-money-de-test"


def _post(client, content=b"mny", password="x"):
    return client.post(
        "/imports/money",
        files={"file": ("Money.mny", content, "application/octet-stream")},
        data={"password": password},
    )


@pytest.fixture
def extraction(monkeypatch):
    """Replace mny_extract.extract_tables; the returned object records its calls and holds what it returns."""

    class Fake:
        tables = None
        error = None
        calls: list

    fake = Fake()
    fake.calls = []

    def extract_tables(upload, password):
        fake.calls.append((upload.read(), password))
        if fake.error is not None:
            raise fake.error
        return copy.deepcopy(fake.tables if fake.tables is not None else _tables())

    monkeypatch.setattr(mny_extract, "extract_tables", extract_tables)
    return fake


@pytest.fixture
def client(extraction):
    return TestClient(app)


def _leftovers():
    return list(database.IMPORTS_DIR.iterdir()) if database.IMPORTS_DIR.exists() else []


def _add_account():
    with Session(database.engine) as session:
        session.add(Account(name="Existant", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)))
        session.commit()


@pytest.mark.parametrize("java", [True, False])
def test_available_reports_empty_database_and_java(client, monkeypatch, java):
    monkeypatch.setattr(mny_extract, "find_runtime", lambda: object() if java else None)
    assert client.get("/imports/money/available").json() == {"available": True, "java": java, "running": False}


def test_not_available_once_an_account_exists(client, monkeypatch):
    monkeypatch.setattr(mny_extract, "find_runtime", lambda: object())
    _add_account()
    assert client.get("/imports/money/available").json() == {"available": False, "java": True, "running": False}


def test_import_succeeds_with_summary_and_balances(client):
    response = _post(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert "warning" not in body
    assert body["accounts"] == 2
    assert body["transactions"] == 6
    balances = {row["name"]: row["balance"] for row in body["balances"]}
    assert balances == {"Banque - Compte Courant": 100 - 30 + 2000 - 50 - 500 - 7, "Banque - Livret": 500.0}
    closed = {row["name"]: row["is_closed"] for row in body["balances"]}
    assert closed["Banque - Livret"] is True


def test_password_reaches_the_extraction_and_is_not_logged(client, extraction, caplog):
    with caplog.at_level(logging.DEBUG):
        response = _post(client, content=b"contenu du fichier", password=PASSWORD)
    assert response.status_code == 200
    assert extraction.calls == [(b"contenu du fichier", PASSWORD)]
    assert PASSWORD not in caplog.text
    assert PASSWORD not in response.text


def test_import_leaves_the_application_open_on_the_new_database(client):
    assert _post(client).status_code == 200
    assert security_state.status() == "unlocked"
    assert security_state.current_key() == TEST_KEY
    assert len(client.get("/accounts").json()) == 2
    with Session(database.engine) as session:
        assert len(session.exec(select(Transaction)).all()) == 6
    assert client.get("/imports/money/available").json()["available"] is False


def test_import_backs_up_the_replaced_database(client):
    body = _post(client).json()
    assert body["backup"] is not None
    assert len(list(database.BACKUPS_DIR.glob("newmoney_*.db"))) == 1


def test_wrong_password_is_422_and_keeps_the_database(client, extraction):
    extraction.error = ValidationError(mny_extract.WRONG_PASSWORD_MESSAGE)
    response = _post(client)
    assert response.status_code == 422
    assert response.json()["detail"] == mny_extract.WRONG_PASSWORD_MESSAGE
    assert client.get("/accounts").json() == []
    assert security_state.status() == "unlocked"
    assert mny_rebuild.take_last_result() is None


def test_not_a_money_file_is_422(client, extraction):
    extraction.error = ValidationError(mny_extract.NOT_MONEY_MESSAGE)
    response = _post(client)
    assert response.status_code == 422
    assert response.json()["detail"] == mny_extract.NOT_MONEY_MESSAGE


def test_missing_java_is_500_with_the_french_message(client, extraction):
    extraction.error = mny_extract.MoneyExtractError(mny_extract.NO_JAVA_MESSAGE)
    response = _post(client)
    assert response.status_code == 500
    assert response.json()["detail"] == mny_extract.NO_JAVA_MESSAGE
    assert security_state.status() == "unlocked"


def test_tables_with_unreadable_content_are_422_and_change_nothing(client, extraction):
    tables = _essay()
    tables["TRN"][0]["grftt"] = "x"
    extraction.tables = tables
    response = _post(client)
    assert response.status_code == 422
    assert response.json()["detail"] == mny_extract.NOT_MONEY_MESSAGE
    assert client.get("/imports/money/available").json()["available"] is True


def test_non_empty_database_is_refused_before_java_is_started(client, extraction):
    _add_account()
    response = _post(client)
    assert response.status_code == 409
    assert extraction.calls == []
    assert [account["name"] for account in client.get("/accounts").json()] == ["Existant"]
    assert security_state.status() == "unlocked"


def test_second_import_while_one_runs_is_409(client, monkeypatch):
    started, release = threading.Event(), threading.Event()
    real_tables = _tables()

    def blocking_extract(upload, password):
        started.set()
        assert release.wait(30)
        return real_tables

    monkeypatch.setattr(mny_extract, "extract_tables", blocking_extract)
    first = {}
    worker = threading.Thread(target=lambda: first.update(response=_post(client)))
    worker.start()
    try:
        assert started.wait(30)
        second = _post(client)
        assert second.status_code == 409
        assert second.json()["detail"] == mny_rebuild.BUSY_MESSAGE
    finally:
        release.set()
        worker.join(30)
    assert first["response"].status_code == 200


def test_nothing_is_written_in_the_imports_folder(client):
    assert _post(client).status_code == 200
    assert _leftovers() == []


def test_last_result_is_given_once_then_204(client):
    assert client.get("/imports/money/last-result").status_code == 204
    posted = _post(client).json()
    response = client.get("/imports/money/last-result")
    assert response.status_code == 200
    assert response.json() == posted
    again = client.get("/imports/money/last-result")
    assert again.status_code == 204
    assert again.content == b""


def test_last_result_is_forgotten_on_lock(client):
    assert _post(client).status_code == 200
    security_state.lock()
    assert mny_rebuild.take_last_result() is None
    security_state.unlock_with_key(TEST_KEY)
    assert client.get("/imports/money/last-result").status_code == 204


def test_lock_right_after_the_swap_leaves_no_last_result(client, monkeypatch):
    """A lock between the swap and the storing of the summary must not leave the summary behind."""
    real_swap = mny_rebuild._swap_database

    def swap_then_lock(tables):
        summary = real_swap(tables)
        security_state.lock()
        return summary

    monkeypatch.setattr(mny_rebuild, "_swap_database", swap_then_lock)
    _post(client)
    assert mny_rebuild.take_last_result() is None
    security_state.unlock_with_key(TEST_KEY)
    assert client.get("/imports/money/last-result").status_code == 204


def test_failed_import_leaves_no_last_result(client, extraction):
    extraction.error = ValidationError(mny_extract.WRONG_PASSWORD_MESSAGE)
    _post(client)
    assert client.get("/imports/money/last-result").status_code == 204


@pytest.mark.parametrize(
    "error", [RuntimeError("disque plein"), PermissionError("fichier utilisé"), sqlcipher.sqlcipher_dbapi.DatabaseError("x")]
)
def test_failed_rebuild_gives_a_french_error_and_keeps_the_old_database(client, monkeypatch, error):
    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(mny_rebuild, "import_money_extract", boom)
    response = _post(client)
    assert response.status_code == 500
    assert response.json()["detail"] == "L'import a échoué : votre base actuelle est conservée."
    assert security_state.status() == "unlocked"
    assert client.get("/accounts").json() == []


def _add_person(name="Ancienne personne"):
    with Session(database.engine) as session:
        session.add(Person(name=name))
        session.commit()


def _person_names(client):
    return [person["name"] for person in client.get("/persons").json()]


def test_replace_failure_keeps_the_old_database_open(client, monkeypatch):
    """os.replace refusing the live file at every attempt: the old base still works, the user stays unlocked."""
    monkeypatch.setattr(mny_rebuild, "REPLACE_DELAY_SECONDS", 0)
    _add_person()
    real_replace = os.replace

    def refuse_live_file(source, target, *args, **kwargs):
        if str(target) == str(database.DB_PATH):
            raise PermissionError("fichier utilisé par un autre programme")
        return real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(mny_rebuild.os, "replace", refuse_live_file)
    response = _post(client)
    assert response.status_code == 500
    assert response.json()["detail"] == mny_rebuild.FILE_IN_USE_MESSAGE
    assert not database.DB_PATH.with_name(database.DB_PATH.name + ".new").exists()
    assert security_state.status() == "unlocked"
    assert security_state.current_key() == TEST_KEY
    assert _person_names(client) == ["Ancienne personne"]
    assert client.get("/accounts").json() == []


def test_replace_is_retried_while_another_program_holds_the_file(client, monkeypatch):
    """An antivirus holding newmoney.db for a moment: the replacement is retried and the import succeeds."""
    monkeypatch.setattr(mny_rebuild, "REPLACE_DELAY_SECONDS", 0)
    real_replace = os.replace
    refusals = []

    def refuse_twice(source, target, *args, **kwargs):
        if str(target) == str(database.DB_PATH) and len(refusals) < 2:
            refusals.append(target)
            raise PermissionError("[WinError 5] Accès refusé")
        return real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(mny_rebuild.os, "replace", refuse_twice)
    response = _post(client)
    assert response.status_code == 200, response.text
    assert len(refusals) == 2
    assert client.get("/accounts").json() != []


def test_database_filled_after_the_idle_wait_is_refused(client, monkeypatch):
    """The second emptiness check, made once nothing else touches the base, catches a write that slipped in."""
    old_engine = database.engine
    real_wait = database.wait_for_idle_sessions

    def write_then_wait(timeout):
        with Session(old_engine) as session:
            session.add(Account(name="Arrivé entre-temps", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)))
            session.commit()
        return real_wait(timeout)

    monkeypatch.setattr(database, "wait_for_idle_sessions", write_then_wait)
    response = _post(client)
    assert response.status_code == 409
    assert security_state.status() == "unlocked"
    assert [account["name"] for account in client.get("/accounts").json()] == ["Arrivé entre-temps"]


def test_sweep_removes_only_money_work_folders_and_not_while_an_operation_runs():
    database.IMPORTS_DIR.mkdir(parents=True, exist_ok=True)
    old = database.IMPORTS_DIR / "money-20250101-000000-000000"
    (old / "extract").mkdir(parents=True)
    (old / "extract" / "TRN.jsonl").write_text("{}\n", encoding="utf-8")
    other = database.IMPORTS_DIR / "autre-dossier"
    other.mkdir()
    with mny_rebuild.exclusive_database_operation():
        mny_rebuild.sweep_leftover_work_folders()
        assert old.exists()
    mny_rebuild.sweep_leftover_work_folders()
    assert not old.exists()
    assert other.exists()


def test_unlock_sweeps_old_work_folders_and_leftover_copies(monkeypatch):
    swept = []
    monkeypatch.setattr(mny_extract, "sweep_leftover_copies", lambda: swept.append(True))
    old = database.IMPORTS_DIR / "money-20250101-000000-000000"
    old.mkdir(parents=True)
    (old / "export.nmx").write_bytes(b"x")
    security_state.lock()
    security_state.unlock_with_key(TEST_KEY)
    assert not old.exists()
    assert swept == [True]


def test_failure_reopening_the_database_asks_for_the_password_again(client, monkeypatch):
    real_unlock = security_state.unlock_with_key

    def fail(key):
        raise RuntimeError("base illisible")

    monkeypatch.setattr(security_state, "unlock_with_key", fail)
    response = _post(client)
    assert response.status_code == 500
    assert response.json()["detail"] == mny_rebuild.REOPEN_FAILED_MESSAGE
    assert security_state.status() != "unlocked"  # no key file in the test folder, so not "locked" proper
    assert database.engine is None
    monkeypatch.setattr(security_state, "unlock_with_key", real_unlock)
    security_state.unlock_with_key(TEST_KEY)  # the password unlocks the imported base
    assert len(client.get("/accounts").json()) == 2


def test_application_locked_during_the_import_is_not_reopened(client, monkeypatch):
    """An idle lock in the middle of the import must not be undone by reopening with the remembered key."""
    real_rebuild = mny_rebuild.rebuild

    def rebuild_then_lock(*args, **kwargs):
        result = real_rebuild(*args, **kwargs)
        security_state.lock()
        return result

    monkeypatch.setattr(mny_rebuild, "rebuild", rebuild_then_lock)
    response = _post(client)
    assert response.status_code == 500
    assert response.json()["detail"] == mny_rebuild.LOCKED_DURING_MESSAGE
    assert security_state.status() != "unlocked"  # no key file in the test folder, so not "locked" proper
    assert database.engine is None
    assert mny_rebuild.take_last_result() is None


def test_restore_is_refused_while_an_import_runs(client):
    backup = client.post("/backup").json()
    with mny_rebuild.exclusive_database_operation():
        response = client.post(f"/backups/{backup['filename']}/restore")
        assert response.status_code == 409
        assert _post(client).status_code == 409
    assert client.post(f"/backups/{backup['filename']}/restore").status_code == 200


def test_busy_when_a_request_keeps_the_database(client, monkeypatch):
    monkeypatch.setattr(mny_rebuild, "IDLE_WAIT_SECONDS", 0.05)
    with database.track_session():
        response = _post(client)
    assert response.status_code == 409
    assert response.json()["detail"] == mny_rebuild.BUSY_MESSAGE
    assert security_state.status() == "unlocked"


def test_second_import_while_the_lock_is_taken_is_refused(client, extraction):
    assert mny_rebuild._import_lock.acquire(blocking=False)
    try:
        assert _post(client).status_code == 409
    finally:
        mny_rebuild._import_lock.release()
    assert extraction.calls == []


def test_session_survives_the_import(client):
    """The user stays logged in: the sessions known to the security state are not cleared."""
    token = security_state.create_session()
    assert _post(client).status_code == 200
    assert security_state.is_session_valid(token)


@pytest.mark.real_security
def test_import_requires_a_session():
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/imports/money/available").status_code == 401
    assert client.get("/imports/money/last-result").status_code == 401
    assert client.post("/imports/money", files={"file": ("a.mny", b"x")}, data={"password": "x"}).status_code == 401


def test_import_tab_has_the_money_card(client):
    page = client.get("/").text
    for element_id in ("money-import-card", "money-import-file", "money-import-button", "money-import-balances-tbody"):
        assert f'id="{element_id}"' in page
    assert "Supprimez maintenant le fichier" not in page and "money-import-password" in page
    api_js = client.get("/static/js/api.js").text
    assert "importMoneyFile" in api_js and "getMoneyImportAvailability" in api_js


def test_securities_are_imported_and_checked(client, extraction):
    extraction.tables = _essay()
    body = _post(client).json()
    assert body["rows"] == {"read": 25, "imported": 20, "merged": 5, "set_aside": 0, "reasons": []}
    check = body["portfolio"]["checks"][0]
    assert (check["account"], check["total"], check["total_money"], check["ok"]) == ("CT essai", "5227.00", "5227.00", True)
    assert client.get("/portfolio/accounts").json()[0]["total"] == "5227.00"
    assert {row["name"]: row["balance"] for row in body["balances"]}["CT essai"] == 5227.0
    assert body["portfolio"]["issues_total"] == 0


def test_issues_reach_the_screen_with_their_date(client, extraction):
    tables = _essay()
    tables["LOT"][0]["qty"] = 96.0
    extraction.tables = tables
    issue = _post(client).json()["portfolio"]["issues"][0]
    assert (issue["account"], issue["security"], issue["date"]) == ("CT essai", "Action A", "2026-11-25")


def test_undoing_the_import_of_a_securities_account_is_refused(client, extraction):
    """Its buys and sales are not in the batch: deleting the cash alone would leave a false account."""
    extraction.tables = _essay()
    _post(client)
    batches = {row["account_name"]: row["id"] for row in client.get("/imports").json()}
    assert client.delete(f"/imports/{batches['CT essai']}").status_code == 409
    assert client.delete(f"/imports/{batches['Compte courant']}").status_code == 200


# ---- Lost answer during the swap: the state route answers while the import has the database out ----


def _session_client() -> TestClient:
    """A TestClient holding a live session cookie, for the tests that keep the real route guard."""
    client = TestClient(app)
    client.cookies.set(guard.SESSION_COOKIE, security_state.create_session())
    return client


@pytest.mark.real_security
def test_available_says_running_while_the_import_has_the_database_out(extraction, monkeypatch):
    """A page whose answer was lost (proxy timeout during the rebuild) can still ask, and is told to wait.

    Only a browser holding a live session is answered; the other routes keep refusing (423), and
    /security/status keeps that browser unlocked instead of sending it to the lock screen.
    """
    monkeypatch.setattr(mny_extract, "find_runtime", lambda: object())
    entered, release = threading.Event(), threading.Event()
    real_rebuild = mny_rebuild.rebuild

    def slow_rebuild(*args, **kwargs):
        entered.set()
        assert release.wait(20)
        return real_rebuild(*args, **kwargs)

    monkeypatch.setattr(mny_rebuild, "rebuild", slow_rebuild)
    uploader, page, stranger = _session_client(), _session_client(), TestClient(app)
    outcome = {}
    worker = threading.Thread(target=lambda: outcome.setdefault("response", _post(uploader)))
    worker.start()
    try:
        assert entered.wait(20)
        assert database.engine is None  # the import has the database out
        assert page.get("/imports/money/available").json() == {"available": False, "java": True, "running": True}
        status = page.get("/security/status").json()
        assert status["status"] == "unlocked" and status["idle_minutes"] is not None
        assert page.get("/accounts").status_code == 423
        assert stranger.get("/imports/money/available").status_code == 423
        assert stranger.get("/security/status").json()["status"] != "unlocked"
    finally:
        release.set()
        worker.join(30)
    assert outcome["response"].status_code == 200, outcome["response"].text
    assert page.get("/imports/money/available").json() == {"available": False, "java": True, "running": False}


@pytest.mark.real_security
def test_available_is_refused_once_the_application_locked_during_the_import(extraction, monkeypatch):
    """A lock in the middle of the import ends the sessions: the state route then answers 423 like the others."""
    entered, release = threading.Event(), threading.Event()
    real_rebuild = mny_rebuild.rebuild

    def slow_rebuild(*args, **kwargs):
        entered.set()
        assert release.wait(20)
        return real_rebuild(*args, **kwargs)

    monkeypatch.setattr(mny_rebuild, "rebuild", slow_rebuild)
    uploader, page = _session_client(), _session_client()
    worker = threading.Thread(target=lambda: _post(uploader))
    worker.start()
    try:
        assert entered.wait(20)
        security_state.lock()
        assert page.get("/imports/money/available").status_code == 423
        assert page.get("/security/status").json()["status"] != "unlocked"
    finally:
        release.set()
        worker.join(30)


def test_import_running_is_set_for_the_whole_import_only(client, extraction, monkeypatch):
    seen = []
    real_extract = mny_extract.extract_tables

    def extract_and_look(upload, password):
        seen.append(mny_rebuild.import_running())
        return real_extract(upload, password)

    monkeypatch.setattr(mny_extract, "extract_tables", extract_and_look)
    assert mny_rebuild.import_running() is False
    assert _post(client).status_code == 200
    assert seen == [True]
    assert mny_rebuild.import_running() is False
    extraction.error = ValidationError(mny_extract.WRONG_PASSWORD_MESSAGE)
    assert _post(client).status_code in (409, 422)
    assert mny_rebuild.import_running() is False


# ---- Failures are logged without any value of the user's data ----

SECRET_VALUE = "Tiers-Confidentiel-4242"


def _failing_import(session, tables):
    """Stand-in for import_money_extract that fails in SQL with SECRET_VALUE among the bound parameters.

    A value the column type cannot convert makes SQLAlchemy raise a StatementError at the flush,
    whose text lists the parameters of the row unless the engine hides them.
    """
    session.add(Account(name="Compte", type="courant", opening_balance=0.0, opening_date=SECRET_VALUE))
    session.flush()


def test_rebuild_engine_hides_the_sql_parameters(tmp_path, monkeypatch):
    monkeypatch.setattr(mny_rebuild, "import_money_extract", _failing_import)
    with pytest.raises(SQLAlchemyError) as caught:
        mny_rebuild.rebuild({}, tmp_path / "newmoney.db", tmp_path / "backups", TEST_KEY)
    assert SECRET_VALUE not in str(caught.value)


def test_failed_rebuild_logs_no_row_value(client, monkeypatch, caplog):
    monkeypatch.setattr(mny_rebuild, "import_money_extract", _failing_import)
    with caplog.at_level(logging.DEBUG):
        response = _post(client)
    assert response.status_code == 500
    assert response.json()["detail"] == mny_rebuild.FAILED_MESSAGE
    assert "StatementError" in caplog.text
    assert SECRET_VALUE not in caplog.text and SECRET_VALUE not in response.text


def test_content_error_is_logged_by_its_type_only(client, monkeypatch, caplog):
    """A converter that trips on an unusual file leaves a trace to diagnose, but never the value it tripped on."""

    def broken(session, tables):
        raise KeyError(SECRET_VALUE)

    monkeypatch.setattr(mny_rebuild, "import_money_extract", broken)
    with caplog.at_level(logging.DEBUG):
        response = _post(client)
    assert response.status_code == 422
    assert response.json()["detail"] == mny_extract.NOT_MONEY_MESSAGE
    assert "KeyError" in caplog.text and "broken" in caplog.text
    assert SECRET_VALUE not in caplog.text


def test_failed_reopening_is_logged_without_the_error_text(client, monkeypatch, caplog):
    def fail(key):
        raise RuntimeError(SECRET_VALUE)

    monkeypatch.setattr(security_state, "unlock_with_key", fail)
    with caplog.at_level(logging.DEBUG):
        response = _post(client)
    assert response.json()["detail"] == mny_rebuild.REOPEN_FAILED_MESSAGE
    assert "RuntimeError" in caplog.text and SECRET_VALUE not in caplog.text
