"""REST tests of the /bank-sync routes, with Enable Banking played by FakeBank (tests/test_bank_sync.py)."""

import logging
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.services import bank_import, qif_money_import
from tests.test_bank_sync import APP_ID, KEY_TEXT, REDIRECT, bank, key_fragments, locked_database  # noqa: F401  (fixture)


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Test client on a file database, with the import cache folders under tmp_path."""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")

    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def account_id(client) -> int:
    """An open NovaCompte account."""
    return client.post("/accounts", json={
        "name": "Compte", "person_id": None, "type": "courant", "institution": None, "currency": "EUR",
        "opening_balance": 0.0, "opening_date": "2024-01-01", "is_closed": False, "notes": None, "sort_order": 0,
    }).json()["id"]


def configure(client):
    """Declare the application."""
    return client.put("/bank-sync/config", json={"application_id": APP_ID, "private_key_pem": KEY_TEXT})


def pasted(bank) -> str:
    """The address the bank sends the user back to, as copied from the browser."""
    return f"{REDIRECT}?state={bank.last_state}&code=c1"


def run_full_cycle(client, bank, account_id) -> list[str]:
    """Every route once, in order; returns the text of every answer."""
    answers = [
        client.get("/bank-sync/status"),
        configure(client),
        client.get("/bank-sync/banks", params={"country": "FR"}),
        client.post("/bank-sync/sessions", json={"bank": "Boursorama Banque", "country": "FR"}),
        client.post("/bank-sync/sessions/complete", json={"returned_url": pasted(bank)}),
    ]
    link_id = answers[-1].json()["sessions"][0]["accounts"][0]["link_id"]
    answers.append(client.put(f"/bank-sync/links/{link_id}", json={"account_id": account_id}))
    answers.append(client.post(f"/bank-sync/links/{link_id}/fetch", json={}))
    answers.append(client.put("/bank-sync/config", json={"application_id": APP_ID, "private_key_pem": "pas-une-cle"}))
    return [answer.text for answer in answers]


def test_full_cycle_through_the_routes(client, bank, account_id):
    assert client.get("/bank-sync/status").json() == {"configured": False, "application_id": None, "sessions": []}
    assert configure(client).status_code == 200
    names = [bank_row["name"] for bank_row in client.get("/bank-sync/banks", params={"country": "FR"}).json()["banks"]]
    assert names == ["Banque Nouvelle", "Boursorama Banque"]
    started = client.post("/bank-sync/sessions", json={"bank": "Boursorama Banque", "country": "FR"}).json()
    assert started["url"] and started["redirect_url"] == REDIRECT
    status = client.post("/bank-sync/sessions/complete", json={"returned_url": pasted(bank)}).json()
    link_id = status["sessions"][0]["accounts"][0]["link_id"]
    assert client.put(f"/bank-sync/links/{link_id}", json={"account_id": account_id}).json()["account_id"] == account_id
    preview = client.post(f"/bank-sync/links/{link_id}/fetch", json={}).json()
    assert client.post("/imports/commit", json={"token": preview["token"], "include_lines": [], "edits": []}).status_code == 200


def test_links_can_be_unset_and_connections_and_config_forgotten(client, bank, account_id):
    configure(client)
    client.post("/bank-sync/sessions", json={"bank": "Boursorama Banque", "country": "FR"})
    status = client.post("/bank-sync/sessions/complete", json={"returned_url": pasted(bank)}).json()
    link_id = status["sessions"][0]["accounts"][0]["link_id"]
    client.put(f"/bank-sync/links/{link_id}", json={"account_id": account_id})
    assert client.put(f"/bank-sync/links/{link_id}", json={"account_id": None}).json()["account_id"] is None
    assert client.put(f"/bank-sync/links/{link_id}", json={"account_id": "x"}).status_code == 422
    deleted = client.delete(f"/bank-sync/sessions/{status['sessions'][0]['id']}")
    assert deleted.status_code == 204 and deleted.content == b""
    assert client.get("/bank-sync/status").json()["sessions"] == []
    assert client.delete("/bank-sync/sessions/999").status_code == 404
    assert client.delete("/bank-sync/config").status_code == 204
    assert client.get("/bank-sync/status").json()["configured"] is False


def test_future_date_from_is_422(client, bank, account_id):
    configure(client)
    client.post("/bank-sync/sessions", json={"bank": "Boursorama Banque", "country": "FR"})
    status = client.post("/bank-sync/sessions/complete", json={"returned_url": pasted(bank)}).json()
    link_id = status["sessions"][0]["accounts"][0]["link_id"]
    client.put(f"/bank-sync/links/{link_id}", json={"account_id": account_id})
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    answer = client.post(f"/bank-sync/links/{link_id}/fetch", json={"date_from": tomorrow})
    assert answer.status_code == 422 and "futur" in answer.json()["detail"]
    assert client.post(f"/bank-sync/links/{link_id}/fetch", json={"date_from": date.today().isoformat()}).status_code == 200


def test_no_answer_ever_contains_the_key(client, bank, account_id):
    bodies = run_full_cycle(client, bank, account_id)
    fragment = KEY_TEXT.splitlines()[1][:30]
    assert not any("PRIVATE KEY" in body or "private_key" in body or fragment in body for body in bodies)


@pytest.mark.parametrize("body", [
    {"private_key_pem": "secret-x"},
    {"application_id": 5, "private_key_pem": "secret-x"},
    {"application_id": APP_ID, "private_key_pem": "secret" * 5000},
])
def test_validation_errors_never_echo_the_body(client, body):
    answer = client.put("/bank-sync/config", json=body)
    assert answer.status_code == 422 and "secret" not in answer.text


def test_validation_errors_elsewhere_keep_their_input(client):
    answer = client.post("/accounts", json={"name": 5})
    assert answer.status_code == 422 and any("input" in error for error in answer.json()["detail"])


@pytest.mark.parametrize("refusal", [401, 403, 429])
def test_enable_banking_refusal_is_502_never_401_or_423(client, bank, refusal):
    configure(client)
    bank.refuse_all(refusal)
    answer = client.get("/bank-sync/banks", params={"country": "FR"})
    assert answer.status_code == 502 and str(refusal) in answer.json()["detail"]


def test_enable_banking_down_is_503(client, bank):
    configure(client)
    bank.go_down()
    assert client.get("/bank-sync/banks", params={"country": "FR"}).status_code == 503


def test_routes_before_configuration_answer_422(client):
    assert client.get("/bank-sync/banks", params={"country": "FR"}).status_code == 422


def test_bad_key_is_422_and_not_echoed(client):
    answer = client.put("/bank-sync/config", json={"application_id": APP_ID, "private_key_pem": "secret-pas-une-cle"})
    assert answer.status_code == 422 and "secret" not in answer.text


def test_database_failure_on_save_is_a_french_answer_without_the_key(client, bank, monkeypatch, caplog):
    with caplog.at_level(logging.DEBUG), monkeypatch.context() as patch:
        patch.setattr(Session, "commit", locked_database)
        answer = configure(client)
    assert answer.status_code == 503 and "Impossible d'enregistrer" in answer.json()["detail"]
    assert not [fragment for fragment in key_fragments() if fragment in answer.text + caplog.text]
    assert client.get("/bank-sync/status").json()["configured"] is False


@pytest.mark.real_security
def test_routes_are_behind_the_route_guard():
    assert TestClient(app).get("/bank-sync/status").status_code in (401, 423)
