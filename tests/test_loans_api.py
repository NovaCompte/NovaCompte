"""REST routes of the loans: shapes, decimals in text, statuses of refused requests."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app

PISCINE = {"name": "Pret piscine", "kind": "consommation", "principal": "14000", "nominal_rate": "3.445",
           "first_due_date": "2024-11-07", "term_months": 48, "insurance_monthly": "5.72"}


@pytest.fixture
def client(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def loan_id(client) -> int:
    response = client.post("/loans", json=PISCINE)
    assert response.status_code == 201, response.text
    return response.json()["loan"]["id"]


def test_create_then_list(client):
    created = client.post("/loans", json=PISCINE).json()
    assert created["loan"]["installment"] == "312.64"
    assert len(created["installments"]) == 48 and created["status"]["name"] == "Pret piscine"
    listed = client.get("/loans").json()
    assert listed[0]["name"] == "Pret piscine" and listed[0]["principal"] == "14000"


def test_installment_helper(client):
    response = client.get("/loans/installment", params={"principal": "17000", "rate": "4.6", "term": 48})
    assert response.json() == {"installment": "388.43"}
    assert client.get("/loans/installment", params={"principal": "0", "rate": "4.6", "term": 48}).status_code == 422


def test_get_one_and_unknown(client, loan_id):
    body = client.get(f"/loans/{loan_id}").json()
    assert body["loan"]["id"] == loan_id and body["status"]["loan_id"] == loan_id
    assert client.get("/loans/9999").status_code == 404


def test_update_loan(client, loan_id):
    response = client.put(f"/loans/{loan_id}", json={"notes": "Piscine"})
    assert response.status_code == 200 and response.json()["loan"]["notes"] == "Piscine"
    assert client.put("/loans/9999", json={"notes": "x"}).status_code == 404


def test_create_refused_with_422(client):
    assert client.post("/loans", json={**PISCINE, "principal": "-5"}).status_code == 422


def test_schedule_by_text_and_rows(client, loan_id):
    rows = client.get(f"/loans/{loan_id}").json()["installments"]
    lines = ["Date\tEcheance\tCapital\tInterets\tAssurance\tCapital restant"]
    for row in rows:
        day = row["due_date"].split("-")
        cells = [row[k].replace(".", ",") for k in ("payment", "principal", "interest", "insurance", "remaining")]
        lines.append("\t".join([f"{day[2]}/{day[1]}/{day[0]}", *cells]))
    response = client.put(f"/loans/{loan_id}/schedule", json={"text": "\n".join(lines)})
    assert response.status_code == 200 and response.json()["loan"]["schedule_source"] == "banque"
    body = [{k: row[k] for k in ("due_date", "payment", "principal", "interest", "insurance", "remaining")}
            for row in rows]
    assert client.put(f"/loans/{loan_id}/schedule", json={"rows": body}).status_code == 200


def test_invalid_schedule_names_the_line(client, loan_id):
    text = "Date\tEcheance\tCapital\tInterets\tAssurance\tCapital restant\n07/11/2024\tabc\t1\t1\t0\t1"
    response = client.put(f"/loans/{loan_id}/schedule", json={"text": text})
    assert response.status_code == 422 and "ligne 1" in response.json()["detail"]
    assert client.put(f"/loans/{loan_id}/schedule", json={}).status_code == 422


def test_payment_candidates_link_and_unlink(client, loan_id):
    courant = client.post("/accounts", json={"name": "Courant", "type": "courant",
                                             "opening_date": "2024-01-01", "opening_balance": 0}).json()["id"]
    op = client.post("/transactions", json={"account_id": courant, "date": "2024-11-07", "amount": -318.36,
                                            "payee": "Banque"})
    assert op.status_code in (200, 201), op.text
    op_id = op.json()["id"]
    candidates = client.get(f"/loans/{loan_id}/payment-candidates").json()
    assert candidates[0]["installment_number"] == 1
    assert candidates[0]["candidates"][0]["transaction_id"] == op_id
    linked = client.post(f"/loans/{loan_id}/payments", json={"transaction_ids": [op_id]})
    assert linked.status_code == 200 and linked.json()["linked"] == 1
    assert client.delete(f"/loans/{loan_id}/payments/{op_id}").status_code == 204
    assert client.post(f"/loans/{loan_id}/payments", json={"transaction_ids": [9999]}).status_code == 404


def test_recalibrate(client, loan_id):
    response = client.post(f"/loans/{loan_id}/recalibrate", json={"date": "2025-01-20", "remaining": "12000"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"difference", "adjustment_id", "installments_recomputed"}
    assert isinstance(body["difference"], str)
    future = client.post(f"/loans/{loan_id}/recalibrate", json={"date": "2999-01-01", "remaining": "12000"})
    assert future.status_code == 422


def test_delete_loan(client, loan_id):
    assert client.delete(f"/loans/{loan_id}").status_code == 204
    assert client.get(f"/loans/{loan_id}").status_code == 404
    assert client.get("/loans").json() == []
    assert client.delete(f"/loans/{loan_id}").status_code == 404


def test_credit_account_cannot_be_deleted_through_accounts(client, loan_id):
    account_id = client.get(f"/loans/{loan_id}").json()["loan"]["account_id"]
    assert client.delete(f"/accounts/{account_id}").status_code == 409


def test_installment_helper_refuses_absurd_numbers_with_422(client):
    for principal in ("1e30", "NaN"):
        response = client.get("/loans/installment", params={"principal": principal, "rate": "4.6", "term": 48})
        assert response.status_code == 422, response.text


def test_update_with_a_null_tracked_separately_keeps_it(client, loan_id):
    """M6: "tracked_separately": null is "not sent", not a NULL written to a non-null column."""
    response = client.put(f"/loans/{loan_id}", json={"tracked_separately": None, "notes": "x"})
    assert response.status_code == 200, response.text
    account_id = response.json()["loan"]["account_id"]
    account = next(a for a in client.get("/accounts").json() if a["id"] == account_id)
    assert account["tracked_separately"] is False


def test_the_account_of_a_loan_keeps_its_type_through_rest(client, loan_id):
    """M8: PUT /accounts refuses to change the type or availability of a loan's account."""
    account_id = client.get(f"/loans/{loan_id}").json()["loan"]["account_id"]
    account = next(a for a in client.get("/accounts").json() if a["id"] == account_id)
    response = client.put(f"/accounts/{account_id}", json={**account, "type": "courant"})
    assert response.status_code == 422 and "crédit" in response.json()["detail"]
    response = client.put(f"/accounts/{account_id}", json={**account, "availability": "locked"})
    assert response.status_code == 422
    assert client.put(f"/accounts/{account_id}", json={**account, "name": "Piscine"}).status_code == 200


def test_payment_review_search_and_apply(client, loan_id):
    courant = client.post("/accounts", json={"name": "Courant", "type": "courant",
                                             "opening_date": "2024-01-01", "opening_balance": 0}).json()["id"]
    op_id = client.post("/transactions", json={"account_id": courant, "date": "2024-11-07", "amount": -318.36,
                                               "payee": "Banque"}).json()["id"]
    review = client.get(f"/loans/{loan_id}/payment-review")
    assert review.status_code == 200, review.text
    body = review.json()
    assert set(body) == {"history_start", "start_number", "past", "current", "shifts"}
    first = body["current"][0]
    assert (first["installment_number"], first["status"], first["expected"]) == (1, "found", "318.36")
    assert first["candidates"][0]["transaction_id"] == op_id
    found = client.get(f"/loans/{loan_id}/payment-search", params={"installment": 1, "days": 45}).json()
    assert [c["transaction_id"] for c in found] == [op_id]
    applied = client.post(f"/loans/{loan_id}/payments",
                          json={"links": [{"transaction_id": op_id, "installment_number": 1}]})
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert (body["linked"], body["outside"], body["start_date"]) == (1, 0, None)
    assert "avant rattachement credit" in body["backup"]  # in the test's isolated backups folder
    assert client.delete(f"/loans/{loan_id}/payments/{op_id}").status_code == 204
    outside = client.post(f"/loans/{loan_id}/payments", json={"outside": [1]}).json()
    assert outside["outside"] == 1
    refused = client.post(f"/loans/{loan_id}/payments", json={"outside": [1]})
    assert refused.status_code == 422
    unfound = client.post(f"/loans/{loan_id}/payments", json={"unfound": [2]}).json()
    assert unfound["unfound"] == 1
    status = client.get(f"/loans/{loan_id}").json()["status"]
    assert (status["elsewhere"], status["unfound"]) == ([1], [2])
