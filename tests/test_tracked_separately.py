"""Accounts tracked separately: followed in NovaCompte but not part of the user's own money."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import (
    create_db_engine,
    get_db_session,
    migrate_accounts_tracked_separately,
)
from backend.main import app
from backend.models import Account, Transaction
from tests.security_helpers import TEST_KEY


@pytest.fixture
def engine(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def client(engine):
    def override_get_db_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _account(session: Session, name: str, tracked: bool = False, **fields) -> Account:
    account = Account(
        name=name, type="courant", opening_date=date(2024, 1, 1), tracked_separately=tracked, **fields
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _tx(session: Session, account: Account, amount: float, payee: str = "X", day: date = date(2026, 11, 3), **fields) -> Transaction:
    transaction = Transaction(
        account_id=account.id, date=day, amount=amount, raw_payee=payee, payee=payee, **fields
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_migration_adds_column_idempotently(tmp_path: Path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE accounts (id INTEGER NOT NULL PRIMARY KEY, name VARCHAR NOT NULL)"
        )
        conn.exec_driver_sql("INSERT INTO accounts (id, name) VALUES (1, 'Ancien')")
    migrate_accounts_tracked_separately(engine)
    migrate_accounts_tracked_separately(engine)  # idempotent
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT tracked_separately FROM accounts").fetchall()
    assert rows == [(0,)]
    engine.dispose()


def test_api_create_and_update_round_trip(client: TestClient):
    payload = {"name": "Commun", "type": "courant", "opening_date": "2024-01-01"}
    created = client.post("/accounts", json={**payload, "tracked_separately": True}).json()
    assert created["tracked_separately"] is True
    updated = client.put(
        f"/accounts/{created['id']}", json={**payload, "tracked_separately": False}
    ).json()
    assert updated["tracked_separately"] is False


# --- Probable transfers -----------------------------------------------------------------

from backend.services.transfer_matcher import link_bracket_transfers, suggest_heuristic_transfers  # noqa: E402


def _payment_pair(session: Session, own: Account, other: Account) -> None:
    """A VIR payment from `own` and its opposite amount on `other`, the same day."""
    _tx(session, own, -700.0, "VIR COMPTE COMMUN")
    _tx(session, other, 700.0, "VIR M DURAND GASPARD")


def test_heuristic_skips_pair_with_a_tracked_account(session: Session):
    _payment_pair(session, _account(session, "Perso"), _account(session, "Commun", tracked=True))
    assert suggest_heuristic_transfers(session) == []


def test_heuristic_skips_closed_tracked_account(session: Session):
    closed = _account(session, "CIC commun", tracked=True, is_closed=True)
    _payment_pair(session, _account(session, "Perso"), closed)
    assert suggest_heuristic_transfers(session) == []


def test_heuristic_skips_pair_between_two_tracked_accounts(session: Session):
    _payment_pair(
        session, _account(session, "Livret Lucie", tracked=True), _account(session, "Linxea Lucie", tracked=True)
    )
    assert suggest_heuristic_transfers(session) == []


def test_heuristic_still_pairs_two_own_accounts(session: Session):
    _payment_pair(session, _account(session, "Perso"), _account(session, "Livret"))
    assert len(suggest_heuristic_transfers(session)) == 1


def test_bracket_transfer_to_tracked_account_still_links(session: Session):
    own = _account(session, "Perso")
    tracked = _account(session, "Commun", tracked=True)
    leg = _tx(session, own, -50.0, "VIR SEPA Vers Commun", is_transfer=True, transfer_target_name="Commun")
    other = _tx(session, tracked, 50.0, "VIR RECU")
    assert link_bracket_transfers(session) == 1
    session.refresh(leg)
    assert leg.linked_transaction_id == other.id


# --- The user's own money ---------------------------------------------------------------

from backend.models import Category, Person  # noqa: E402
from backend.services import month_status, summary  # noqa: E402
from backend.services.savings import available_savings  # noqa: E402


@pytest.fixture
def own_and_tracked(session: Session):
    """Own account worth 100 and a tracked account (Lucie's, immediate) worth 2000.

    This month the own account spends 50 on Epicerie, the tracked one 300 on Electricite.
    """
    lucie = Person(name="Lucie")
    epicerie = Category(name="Epicerie", kind="depense")
    electricite = Category(name="Electricite", kind="depense")
    session.add_all([lucie, epicerie, electricite])
    session.commit()
    own = _account(session, "Own", opening_balance=150.0, availability="immediate")
    tracked = _account(
        session, "Lucie livret", tracked=True, opening_balance=2300.0,
        person_id=lucie.id, availability="immediate",
    )
    _tx(session, own, -50.0, day=date.today(), category_id=epicerie.id)
    _tx(session, tracked, -300.0, day=date.today(), category_id=electricite.id)
    return own, tracked


def test_summary_leaves_tracked_account_out_of_net_worth(session: Session, own_and_tracked):
    result = summary.build_summary(session)
    assert result["total_net_worth"] == 100
    assert [a["account_name"] for a in result["by_account"]] == ["Own"]
    assert result["balance_history"][-1]["balance"] == 100


def test_summary_drops_person_with_only_tracked_accounts(session: Session, own_and_tracked):
    names = [p["person_name"] for p in summary.build_summary(session)["by_person"]]
    assert "Lucie" not in names


def test_top_categories_ignore_tracked_account_expenses(session: Session, own_and_tracked):
    labels = [row["label"] for row in summary.build_summary(session)["top_categories"]]
    assert labels == ["Epicerie"]


def test_month_status_top_categories_ignore_tracked_account(session: Session, own_and_tracked):
    rows = month_status.month_status(session)["top_expense_categories"]
    assert [row["label"] for row in rows] == ["Epicerie"]


def test_available_savings_ignores_tracked_account(session: Session, own_and_tracked):
    assert available_savings(session)["immediate"]["total"] == 100


def test_unticking_restores_account(session: Session, own_and_tracked):
    _, tracked = own_and_tracked
    tracked.tracked_separately = False
    session.add(tracked)
    session.commit()
    assert summary.build_summary(session)["total_net_worth"] == 2100
    assert available_savings(session)["immediate"]["total"] == 2100


def test_tracked_account_still_counts_uncategorized(session: Session, own_and_tracked):
    _, tracked = own_and_tracked
    _tx(session, tracked, -20.0)
    assert summary.build_summary(session)["uncategorized_count"] == 1


def test_month_status_figures_ignore_tracked_account(session: Session, own_and_tracked):
    _, tracked = own_and_tracked
    _tx(session, tracked, 700.0, "VIR MLE MARGOT", day=date.today())  # funding of the joint account
    current = month_status.month_status(session)
    assert current["expenses"] == 50
    assert current["income"] == 0
    assert current["saved"] == -50


# --- Same net worth in the Summary and in the Etats view (C-260) --------------------------

from backend.services.checks import check_data  # noqa: E402
from backend.services.net_worth import net_worth_series  # noqa: E402


@pytest.mark.parametrize("group_by", ["total", "account", "person", "availability"])
def test_etats_net_worth_matches_the_summary(session: Session, own_and_tracked, group_by):
    _, tracked = own_and_tracked
    today = date.today()
    result = net_worth_series(session, today.replace(day=1), today, group_by)
    assert result["points"][-1]["total"] == summary.build_summary(session)["total_net_worth"] == 100
    assert f"acct:{tracked.id}" not in {serie["key"] for serie in result["series"]}


def test_etats_net_worth_can_include_tracked_accounts(client: TestClient, session: Session, own_and_tracked):
    today = date.today()
    params = {"date_from": today.replace(day=1).isoformat(), "date_to": today.isoformat()}
    assert client.get("/reports/net-worth", params=params).json()["points"][-1]["total"] == 100
    params["include_tracked"] = "true"
    assert client.get("/reports/net-worth", params=params).json()["points"][-1]["total"] == 2100


# --- Leftovers of the first version (I-117) -----------------------------------------------

def test_transfer_to_a_tracked_account_is_not_savings(session: Session, own_and_tracked):
    own, tracked = own_and_tracked
    _tx(session, tracked, 80.0, day=date.today(), is_transfer=True)
    _tx(session, own, 30.0, day=date.today(), is_transfer=True)
    assert month_status.month_status(session)["transfers_to_savings"]["immediate"] == 30


def test_check_data_does_not_ask_availability_of_a_tracked_account(session: Session):
    _account(session, "Commun", tracked=True)
    _account(session, "Perso")
    names = [row["name"] for row in check_data(session)["accounts_without_availability"]]
    assert names == ["Perso"]


def test_balance_history_leaves_tracked_account_out_of_past_months(session: Session, own_and_tracked):
    history = summary.build_summary(session)["balance_history"]
    assert [row["balance"] for row in history] == [150] * 11 + [100]
