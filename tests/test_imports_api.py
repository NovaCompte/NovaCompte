from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.services import bank_import, qif_money_import

SAMPLE = (
    "!Type:Bank\r\n"
    "D20/03'2019\r\n"
    "T0.00\r\n"
    "PSolde initial\r\n"
    "L[Compte]\r\n"
    "^\r\n"
    "D05/01'2024\r\n"
    "T-30.00\r\n"
    "PCARTE 03/01/24 Restaurant Le Test\r\n"
    "LAlimentation:Restaurant\r\n"
    "^\r\n"
).encode("cp1252")

SAMPLE_BANK_QIF = (
    "!Type:Bank\r\n"
    "D03/06/26\r\n"
    "T-388.43\r\n"
    "PPRLV Axa Banque Financement\r\n"
    "^\r\n"
    "D02/06/26\r\n"
    "T400.00\r\n"
    "PVIR Employeur Exemple\r\n"
    "^\r\n"
).encode("utf-8")

SAMPLE_OFX = (
    "OFXHEADER:100\r\n"
    "DATA:OFXSGML\r\n"
    "VERSION:102\r\n"
    "SECURITY:NONE\r\n"
    "ENCODING:USASCII\r\n"
    "CHARSET:1252\r\n"
    "COMPRESSION:NONE\r\n"
    "OLDFILEUID:NONE\r\n"
    "NEWFILEUID:NONE\r\n"
    "\r\n"
    "<OFX>\r\n"
    "<BANKMSGSRSV1>\r\n"
    "<STMTTRNRS>\r\n"
    "<STMTRS>\r\n"
    "<CURDEF>EUR\r\n"
    "<BANKACCTFROM>\r\n"
    "<BANKID>00000\r\n"
    "<ACCTID>00000000001\r\n"
    "</BANKACCTFROM>\r\n"
    "<BANKTRANLIST>\r\n"
    "<STMTTRN>\r\n"
    "<TRNTYPE>CREDIT\r\n"
    "<DTPOSTED>20230711\r\n"
    "<TRNAMT>10.00\r\n"
    "<FITID>FIT000001\r\n"
    "<NAME>VIR M.OU MME EXEMPLE ABONNEMENT\r\n"
    "</STMTTRN>\r\n"
    "</BANKTRANLIST>\r\n"
    "<LEDGERBAL>\r\n"
    "<BALAMT>1250.75\r\n"
    "<DTASOF>20260707000000\r\n"
    "</LEDGERBAL>\r\n"
    "</STMTRS>\r\n"
    "</STMTTRNRS>\r\n"
    "</BANKMSGSRSV1>\r\n"
    "</OFX>\r\n"
).encode("cp1252")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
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
def account_id(client: TestClient) -> int:
    response = client.post(
        "/accounts",
        json={
            "name": "Compte",
            "person_id": None,
            "type": "courant",
            "institution": None,
            "currency": "EUR",
            "opening_balance": 0.0,
            "opening_date": "2024-01-01",
            "is_closed": False,
            "notes": None,
            "sort_order": 0,
        },
    )
    return response.json()["id"]


@pytest.fixture
def seeded_category(client: TestClient) -> None:
    parent = client.post("/categories", json={"name": "Alimentation", "kind": "depense"}).json()
    client.post(
        "/categories",
        json={"name": "Restaurant", "kind": "depense", "parent_id": parent["id"]},
    )


def test_analyze_endpoint_returns_preview(client: TestClient, account_id: int, seeded_category: None):
    response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("sample.qif", SAMPLE, "application/octet-stream")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {"total": 1, "new": 1, "duplicates": 0, "uncategorized": 0, "transfers": 0}
    assert body["token"]


def test_commit_endpoint_writes_transaction_and_returns_batch(
    client: TestClient, account_id: int, seeded_category: None
):
    analyze_response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("sample.qif", SAMPLE, "application/octet-stream")},
    )
    token = analyze_response.json()["token"]

    commit_response = client.post("/imports/commit", json={"token": token})

    assert commit_response.status_code == 200
    body = commit_response.json()
    assert body["summary"]["new"] == 1
    assert body["import_batch_id"]

    transactions = client.get(f"/accounts/{account_id}/transactions").json()
    assert len(transactions) == 1
    assert transactions[0]["payee"] == "CARTE 03/01/24 Restaurant Le Test"


def test_commit_endpoint_with_unknown_token_returns_404(client: TestClient):
    response = client.post("/imports/commit", json={"token": "does-not-exist"})
    assert response.status_code == 404


def test_analyze_endpoint_routes_bank_qif_ignoring_categories(client: TestClient, account_id: int):
    response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("releve.qif", SAMPLE_BANK_QIF, "application/octet-stream")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {"total": 2, "new": 2, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 2, "transfers": 0}
    assert all(line["category_id"] is None for line in body["lines"])


def test_commit_endpoint_writes_bank_qif_transactions(client: TestClient, account_id: int):
    analyze_response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("releve.qif", SAMPLE_BANK_QIF, "application/octet-stream")},
    )
    token = analyze_response.json()["token"]

    commit_response = client.post("/imports/commit", json={"token": token})
    assert commit_response.status_code == 200
    assert commit_response.json()["summary"]["new"] == 2

    transactions = client.get(f"/accounts/{account_id}/transactions").json()
    assert len(transactions) == 2


def test_commit_import_creates_backup_first(
    client: TestClient, account_id: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from backend import database

    db_file = tmp_path / "live.db"
    db_file.write_bytes(b"sqlite stand-in")
    backups_dir = tmp_path / "backups_for_import"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    monkeypatch.setattr(database, "BACKUPS_DIR", backups_dir)

    token = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("releve.qif", SAMPLE_BANK_QIF, "application/octet-stream")},
    ).json()["token"]
    assert not backups_dir.exists()

    response = client.post("/imports/commit", json={"token": token})

    assert response.status_code == 200
    backups = list(backups_dir.glob("newmoney_*.db"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == b"sqlite stand-in"


def test_commit_with_unknown_token_makes_no_backup(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from backend import database

    db_file = tmp_path / "live.db"
    db_file.write_bytes(b"sqlite stand-in")
    backups_dir = tmp_path / "backups_for_import"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    monkeypatch.setattr(database, "BACKUPS_DIR", backups_dir)

    well_formed_unknown = client.post("/imports/commit", json={"token": "a" * 32})
    malformed = client.post("/imports/commit", json={"token": "does-not-exist"})

    assert well_formed_unknown.status_code == 404
    assert malformed.status_code == 404
    assert not backups_dir.exists()


def test_analyze_endpoint_routes_ofx_with_ledger_balance(client: TestClient, account_id: int):
    response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("comptes.ofx", SAMPLE_OFX, "application/octet-stream")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {"total": 1, "new": 1, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 1, "transfers": 0}
    assert body["ledger_balance"] == 1250.75


def test_commit_endpoint_writes_ofx_transaction_with_external_id(client: TestClient, account_id: int):
    analyze_response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("comptes.ofx", SAMPLE_OFX, "application/octet-stream")},
    )
    token = analyze_response.json()["token"]

    commit_response = client.post("/imports/commit", json={"token": token})
    assert commit_response.status_code == 200
    assert commit_response.json()["summary"]["new"] == 1

    transactions = client.get(f"/accounts/{account_id}/transactions").json()
    assert len(transactions) == 1


@pytest.mark.parametrize(
    "content",
    [
        # two formats mixed: 13/11 proves day first, 11/14 proves month first
        b"!Type:Bank\nD13/11/2026\nT-7.90\nPKIOSQUE\n^\nD11/14/2026\nT-2.00\nPBAR\n^\n",
        b"!Type:Bank\nD31/02/2026\nT-7.90\nPKIOSQUE\n^\n",  # impossible date
        b"!Type:Bank\n2026-11-13\nD2026-11-13\nT-7.90\nPKIOSQUE\n^\n",  # unknown date shape
    ],
)
def test_analyze_unreadable_file_is_a_422_with_a_message(client: TestClient, account_id: int, content: bytes):
    """A file the parser cannot read is the user's file, not a server fault: 422, not 500."""
    response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("bad.qif", content, "application/octet-stream")},
    )

    assert response.status_code == 422
    assert "illisible" in response.json()["detail"]


def _analyze_qif(client: TestClient, account_id: int, content: bytes) -> dict:
    """POST a bank QIF to /imports/analyze and return the JSON answer (asserting 200)."""
    response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("releve.qif", content, "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_analyze_reads_a_month_first_file_as_such_and_says_so(client: TestClient, account_id: int):
    """11/14/2026 proves month first: 03/04/2026 of the same file is 4 March, and a notice says so."""
    body = _analyze_qif(
        client, account_id,
        b"!Type:Bank\nD03/04/2026\nT-7.90\nPKIOSQUE\n^\nD11/14/2026\nT-2.00\nPBAR\n^\n",
    )
    assert [line["date"] for line in body["lines"]] == ["2026-03-04", "2026-11-14"]
    assert "mois en premier" in body["date_notice"]


def test_analyze_warns_when_no_date_settles_the_order(client: TestClient, account_id: int):
    """All days 12 or less: read day first, with a notice asking to check the dates."""
    body = _analyze_qif(client, account_id, b"!Type:Bank\nD03/04/2026\nT-7.90\nPKIOSQUE\n^\n")
    assert body["lines"][0]["date"] == "2026-04-03"
    assert "vérifiez" in body["date_notice"]


def test_analyze_day_first_file_has_no_notice(client: TestClient, account_id: int):
    """A French file with a day above 12 is the usual case: nothing to say."""
    body = _analyze_qif(
        client, account_id,
        b"!Type:Bank\nD03/04/2026\nT-7.90\nPKIOSQUE\n^\nD25/04/2026\nT-2.00\nPBAR\n^\n",
    )
    assert [line["date"] for line in body["lines"]] == ["2026-04-03", "2026-04-25"]
    assert body["date_notice"] is None


def test_commit_of_a_month_first_file_keeps_the_previewed_dates(client: TestClient, account_id: int):
    """The commit re-reads the cached file: it must decide the same order as the preview."""
    body = _analyze_qif(
        client, account_id,
        b"!Type:Bank\nD03/04/2026\nT-7.90\nPKIOSQUE\n^\nD11/14/2026\nT-2.00\nPBAR\n^\n",
    )
    assert client.post("/imports/commit", json={"token": body["token"]}).status_code == 200
    dates = sorted(t["date"] for t in client.get(f"/accounts/{account_id}/transactions").json())
    assert dates == ["2026-03-04", "2026-11-14"]


def _analyze_bank_qif(client: TestClient, account_id: int) -> dict:
    """Analyze SAMPLE_BANK_QIF (position 0: Axa -388.43, position 1: Employeur +400)."""
    return client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("releve.qif", SAMPLE_BANK_QIF, "application/octet-stream")},
    ).json()


def test_commit_applies_category_and_memo_typed_in_the_preview(client: TestClient, account_id: int):
    category = client.post("/categories", json={"name": "Crédit", "kind": "depense"}).json()
    token = _analyze_bank_qif(client, account_id)["token"]

    response = client.post(
        "/imports/commit",
        json={
            "token": token,
            "edits": [
                {"position": 0, "category_id": category["id"], "memo": "  pret voiture  "},
                {"position": 1, "memo": "salaire juin"},
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["summary"]["uncategorized"] == 1
    by_payee = {t["payee"]: t for t in client.get(f"/accounts/{account_id}/transactions").json()}
    axa = by_payee["PRLV Axa Banque Financement"]
    assert axa["category_id"] == category["id"]
    assert axa["category_source"] == "manual"
    assert axa["memo"] == "pret voiture"
    salary = by_payee["VIR Employeur Exemple"]
    assert salary["category_id"] is None
    assert salary["memo"] == "salaire juin"


def test_category_chosen_at_import_feeds_the_payee_memory(client: TestClient, account_id: int):
    category = client.post("/categories", json={"name": "Crédit", "kind": "depense"}).json()
    token = _analyze_bank_qif(client, account_id)["token"]
    client.post(
        "/imports/commit",
        json={"token": token, "edits": [{"position": 0, "category_id": category["id"]}]},
    )
    for transaction in client.get(f"/accounts/{account_id}/transactions").json():
        client.delete(f"/transactions/{transaction['id']}")

    lines = _analyze_bank_qif(client, account_id)["lines"]

    assert lines[0]["category_id"] == category["id"]


def test_commit_edit_can_clear_the_automatic_category(client: TestClient, account_id: int):
    category = client.post("/categories", json={"name": "Crédit", "kind": "depense"}).json()
    token = _analyze_bank_qif(client, account_id)["token"]
    client.post(
        "/imports/commit",
        json={"token": token, "edits": [{"position": 0, "category_id": category["id"]}]},
    )
    for transaction in client.get(f"/accounts/{account_id}/transactions").json():
        client.delete(f"/transactions/{transaction['id']}")
    token = _analyze_bank_qif(client, account_id)["token"]

    client.post("/imports/commit", json={"token": token, "edits": [{"position": 0, "category_id": None}]})

    axa = next(t for t in client.get(f"/accounts/{account_id}/transactions").json() if t["amount"] < 0)
    assert axa["category_id"] is None
    assert axa["category_source"] is None


@pytest.mark.parametrize(
    "edit", [{"position": 5, "memo": "x"}, {"position": 0, "category_id": 999}]
)
def test_commit_refuses_an_edit_of_an_unknown_line_or_category(
    client: TestClient, account_id: int, edit: dict
):
    token = _analyze_bank_qif(client, account_id)["token"]

    response = client.post("/imports/commit", json={"token": token, "edits": [edit]})

    assert response.status_code == 422
    assert client.get(f"/accounts/{account_id}/transactions").json() == []


def _other_account(client: TestClient, name: str = "Boursorama", is_closed: bool = False) -> int:
    """Create a second account, the transfer target of the C-206 tests."""
    return client.post(
        "/accounts",
        json={
            "name": name,
            "person_id": None,
            "type": "courant",
            "institution": None,
            "currency": "EUR",
            "opening_balance": 0.0,
            "opening_date": "2024-01-01",
            "is_closed": is_closed,
            "notes": None,
            "sort_order": 1,
        },
    ).json()["id"]


def test_commit_edit_makes_a_line_a_pending_transfer(client: TestClient, account_id: int):
    """C-206: "Virement : <compte>" chosen in the preview, the other side not imported yet."""
    target = _other_account(client)
    token = _analyze_bank_qif(client, account_id)["token"]

    response = client.post(
        "/imports/commit",
        json={"token": token, "edits": [{"position": 1, "transfer_account_id": target}]},
    )

    assert response.status_code == 200
    # The transfer is not counted as uncategorized, the other line still is.
    assert response.json()["summary"]["uncategorized"] == 1
    incoming = next(t for t in client.get(f"/accounts/{account_id}/transactions").json() if t["amount"] > 0)
    assert incoming["is_transfer"] is True
    assert incoming["transfer_state"] == "pending"
    assert incoming["transfer_account_id"] == target
    assert incoming["category_id"] is None


def test_commit_edit_links_a_transfer_to_the_other_side(client: TestClient, account_id: int):
    """C-206: the other account already holds the opposite operation, both get linked."""
    target = _other_account(client)
    other = client.post(
        "/transactions",
        json={"account_id": target, "date": "2026-06-02", "amount": -400.0, "payee": "VIR vers Compte"},
    ).json()
    token = _analyze_bank_qif(client, account_id)["token"]

    client.post(
        "/imports/commit",
        json={"token": token, "edits": [{"position": 1, "transfer_account_id": target}]},
    )

    incoming = next(t for t in client.get(f"/accounts/{account_id}/transactions").json() if t["amount"] > 0)
    assert incoming["transfer_state"] == "linked"
    assert incoming["linked_transaction_id"] == other["id"]


def test_commit_edit_transfer_wins_over_a_category(client: TestClient, account_id: int):
    category = client.post("/categories", json={"name": "Salaire", "kind": "revenu"}).json()
    target = _other_account(client)
    token = _analyze_bank_qif(client, account_id)["token"]

    client.post(
        "/imports/commit",
        json={
            "token": token,
            "edits": [{"position": 1, "category_id": category["id"], "transfer_account_id": target}],
        },
    )

    incoming = next(t for t in client.get(f"/accounts/{account_id}/transactions").json() if t["amount"] > 0)
    assert incoming["is_transfer"] is True
    assert incoming["category_id"] is None


@pytest.mark.parametrize("target_kind", ["unknown", "closed", "self"])
def test_commit_refuses_an_unusable_transfer_account(
    client: TestClient, account_id: int, target_kind: str
):
    """A target the user picked must be usable: refused before anything is written."""
    target = {
        "unknown": lambda: 999,
        "closed": lambda: _other_account(client, "Ancien compte", is_closed=True),
        "self": lambda: account_id,
    }[target_kind]()
    token = _analyze_bank_qif(client, account_id)["token"]

    response = client.post(
        "/imports/commit",
        json={"token": token, "edits": [{"position": 1, "transfer_account_id": target}]},
    )

    assert response.status_code == 422
    assert client.get(f"/accounts/{account_id}/transactions").json() == []


def test_commit_edit_transfer_to_a_credit_account_creates_its_mirror(client: TestClient, account_id: int):
    """C1: a debit sent to a loan's Credit account in the preview reaches it (that account is never imported)."""
    loan = client.post("/loans", json={
        "name": "Pret Axa", "kind": "consommation", "principal": "5000", "nominal_rate": "4.6",
        "first_due_date": "2026-01-03", "term_months": 13, "paying_account_id": account_id,
    }).json()["loan"]
    credit_id = loan["account_id"]
    before = client.get(f"/accounts/{credit_id}/balance").json()["balance"]
    token = _analyze_bank_qif(client, account_id)["token"]

    client.post(
        "/imports/commit",
        json={"token": token, "edits": [{"position": 0, "transfer_account_id": credit_id}]},
    )

    debit = next(t for t in client.get(f"/accounts/{account_id}/transactions").json() if t["amount"] < 0)
    assert debit["transfer_state"] == "linked"
    assert debit["transfer_account_id"] == credit_id
    after = client.get(f"/accounts/{credit_id}/balance").json()["balance"]
    assert after == pytest.approx(before + 388.43)


def test_analyze_refuses_a_file_above_the_maximum_size_in_french(client, account_id, tmp_path, monkeypatch):
    """C-272: the same limit as the MCP tool, checked before anything is parsed or cached."""
    from backend.services import import_dispatch

    monkeypatch.setattr(import_dispatch, "MAX_IMPORT_BYTES", len(SAMPLE_BANK_QIF))

    def post(content):
        return client.post(
            "/imports/analyze",
            data={"account_id": str(account_id)},
            files={"file": ("releve.qif", content, "application/octet-stream")},
        )

    assert post(SAMPLE_BANK_QIF).status_code == 200
    refused = post(SAMPLE_BANK_QIF + b" ")
    assert refused.status_code == 413
    assert refused.json()["detail"].startswith("Fichier trop volumineux")


def test_analyze_runs_outside_the_event_loop():
    """A large file parsed in an async route froze every other request (C-272)."""
    import inspect

    from backend.routers import imports

    assert not inspect.iscoroutinefunction(imports.analyze_import_endpoint)


def test_csv_columns_route_reads_the_same_file_again(client, account_id):
    raw = b"Date;Libelle;Detail;Montant\n14/06/2026;CB;CAFE DES ARTS;3,00\n"
    first = client.post("/imports/analyze", data={"account_id": str(account_id)}, files={"file": ("carte.csv", raw)}).json()
    route = f"/imports/analysis/{first['token']}/columns"
    second = client.post(route, json={"date": 0, "label": 2, "amount": 3, "invert": True})
    assert second.status_code == 200 and second.json()["lines"][0]["payee"] == "CAFE DES ARTS"
    assert second.json()["lines"][0]["amount"] == -3 and second.json()["token"] == first["token"]
    assert client.post(route, json={"date": 0, "label": 2}).status_code == 422
    assert client.post(f"/imports/analysis/{'0' * 32}/columns", json={"date": 0, "label": 2, "amount": 3}).status_code == 404
    assert client.post("/imports/commit", json={"token": first["token"]}).json()["summary"]["new"] == 1
    assert client.get("/imports").json()[0]["format"] == "CSV"
