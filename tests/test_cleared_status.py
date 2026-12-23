from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import create_db_engine, get_db_session, init_db, migrate_cleared_status_values
from backend.main import app
from backend.models import Account, Transaction
from backend.services import qif_money_import
from backend.services.errors import ConflictError, NotFoundError
from backend.services.reconciliation import normalize_cleared, set_cleared
from tests.security_helpers import TEST_KEY


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("*", "cleared"),
        ("c", "cleared"),
        ("C", "cleared"),
        ("X", "reconciled"),
        ("x", "reconciled"),
        ("R", "reconciled"),
        ("r", "reconciled"),
        (" x ", "reconciled"),
        ("?", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_cleared_mapping(raw, expected):
    assert normalize_cleared(raw) == expected


def _statuses(engine) -> list:
    with engine.connect() as conn:
        rows = conn.exec_driver_sql(
            "SELECT cleared_status FROM transactions ORDER BY id"
        ).fetchall()
    return [row[0] for row in rows]


def _seed_raw_statuses(engine, values: list) -> None:
    init_db(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO accounts (id, name, type, currency, opening_balance, opening_date, "
            "is_closed, sort_order) VALUES (1, 'Compte', 'courant', 'EUR', 0.0, '2024-01-01', 0, 0)"
        )
        for index, value in enumerate(values, start=1):
            conn.exec_driver_sql(
                "INSERT INTO transactions (id, account_id, date, amount, raw_payee, payee, "
                "normalized_payee, is_split, is_transfer, created_at, updated_at, cleared_status) "
                "VALUES (?, 1, '2024-01-01', -1.0, 'P', 'P', 'p', 0, 0, '2024-01-01', '2024-01-01', ?)",
                (index, value),
            )


RAW_VALUES = ["*", "c", "C", "X", "x", "R", "r", " x ", "?", None, "cleared", "reconciled"]
NORMALIZED = [
    "cleared", "cleared", "cleared", "reconciled", "reconciled", "reconciled", "reconciled",
    "reconciled", None, None, "cleared", "reconciled",
]


def test_migration_normalizes_existing_values(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _seed_raw_statuses(engine, RAW_VALUES)

    migrate_cleared_status_values(engine)

    assert _statuses(engine) == NORMALIZED


def test_migration_idempotent(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    _seed_raw_statuses(engine, RAW_VALUES)

    init_db(engine)
    init_db(engine)

    assert _statuses(engine) == NORMALIZED


MONEY_QIF = (
    "!Type:Bank\r\n"
    "D05/01'2024\r\n"
    "T-30.00\r\n"
    "PCARTE Restaurant\r\n"
    "C*\r\n"
    "^\r\n"
    "D06/01'2024\r\n"
    "T-20.00\r\n"
    "PCARTE Boulangerie\r\n"
    "CX\r\n"
    "^\r\n"
    "D07/01'2024\r\n"
    "T-10.00\r\n"
    "PCARTE Autre\r\n"
    "C?\r\n"
    "^\r\n"
).encode("cp1252")


@pytest.fixture
def session(tmp_path: Path) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def account_id(session: Session) -> int:
    account = Account(name="Compte", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _make_transaction(session: Session, account_id: int, status: str | None) -> Transaction:
    transaction = Transaction(
        account_id=account_id,
        date=date(2024, 1, 5),
        amount=-10.0,
        raw_payee="P",
        payee="P",
        normalized_payee="p",
        cleared_status=status,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_money_import_stores_normalized(
    session: Session, account_id: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")

    preview = qif_money_import.analyze_money_import(session, account_id, "t.qif", MONEY_QIF)
    qif_money_import.commit_money_import(session, preview["token"])

    stored = session.exec(select(Transaction).order_by(Transaction.date)).all()
    assert [t.cleared_status for t in stored] == ["cleared", "reconciled", None]


def test_set_cleared_toggle(session: Session, account_id: int):
    transaction = _make_transaction(session, account_id, None)

    assert set_cleared(session, transaction.id, True).cleared_status == "cleared"
    assert set_cleared(session, transaction.id, False).cleared_status is None

    reconciled = _make_transaction(session, account_id, "reconciled")
    assert set_cleared(session, reconciled.id, True).cleared_status == "reconciled"


def test_set_cleared_unknown_transaction(session: Session):
    with pytest.raises(NotFoundError):
        set_cleared(session, 999, True)


def test_unclear_reconciled_requires_confirm(session: Session, account_id: int):
    transaction = _make_transaction(session, account_id, "reconciled")

    with pytest.raises(ConflictError) as excinfo:
        set_cleared(session, transaction.id, False)
    assert excinfo.value.message == "Transaction is reconciled"
    assert excinfo.value.message_fr == "Opération rapprochée : confirmez pour la dépointer."
    session.refresh(transaction)
    assert transaction.cleared_status == "reconciled"

    result = set_cleared(session, transaction.id, False, confirm_reconciled=True)
    assert result.cleared_status is None


@pytest.fixture
def client(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'api.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)

    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    with Session(engine) as seed_session:
        account = Account(
            name="Compte", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)
        )
        seed_session.add(account)
        seed_session.commit()
        seed_session.refresh(account)
        first = _make_transaction(seed_session, account.id, None)
        second = _make_transaction(seed_session, account.id, "reconciled")
        ids = (first.id, second.id)
    test_client = TestClient(app)
    test_client.ids = ids
    yield test_client
    app.dependency_overrides.clear()


def test_transaction_read_exposes_cleared_status(client: TestClient):
    plain_id, reconciled_id = client.ids

    response = client.put(f"/transactions/{plain_id}/cleared", json={"cleared": True})
    assert response.status_code == 200
    assert response.json()["cleared_status"] == "cleared"

    response = client.put(
        f"/transactions/{plain_id}",
        json={"date": "2024-01-05", "amount": -10.0, "payee": "P", "memo": "note"},
    )
    assert response.status_code == 200
    assert response.json()["cleared_status"] == "cleared"

    response = client.put(f"/transactions/{plain_id}/cleared", json={"cleared": False})
    assert response.json()["cleared_status"] is None

    response = client.put(f"/transactions/{reconciled_id}/cleared", json={"cleared": False})
    assert response.status_code == 409
    assert response.json()["detail"] == "Transaction is reconciled"

    response = client.put(
        f"/transactions/{reconciled_id}/cleared",
        json={"cleared": False, "confirm_reconciled": True},
    )
    assert response.status_code == 200
    assert response.json()["cleared_status"] is None

    response = client.put("/transactions/9999/cleared", json={"cleared": True})
    assert response.status_code == 404
    assert response.json()["detail"] == "Transaction not found"
