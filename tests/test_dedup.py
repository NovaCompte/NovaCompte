from datetime import date

from sqlmodel import Session, SQLModel, create_engine

from backend.models import Transaction
from backend.services.dedup import compute_dedup_hash, find_existing_hashes


def make_session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_compute_dedup_hash_is_deterministic():
    first = compute_dedup_hash(1, date(2024, 1, 5), -30.0, "Carrefour")
    second = compute_dedup_hash(1, date(2024, 1, 5), -30.0, "Carrefour")
    assert first == second


def test_compute_dedup_hash_is_case_and_whitespace_insensitive_on_payee():
    first = compute_dedup_hash(1, date(2024, 1, 5), -30.0, "Carrefour")
    second = compute_dedup_hash(1, date(2024, 1, 5), -30.0, "  CARREFOUR  ")
    assert first == second


def test_compute_dedup_hash_differs_on_account():
    first = compute_dedup_hash(1, date(2024, 1, 5), -30.0, "Carrefour")
    second = compute_dedup_hash(2, date(2024, 1, 5), -30.0, "Carrefour")
    assert first != second


def test_find_existing_hashes_returns_only_that_accounts_non_null_hashes():
    session = make_session()
    session.add(
        Transaction(
            account_id=1, date=date(2024, 1, 5), amount=-30.0,
            raw_payee="Carrefour", payee="Carrefour", dedup_hash="hash-a",
        )
    )
    session.add(
        Transaction(
            account_id=2, date=date(2024, 1, 5), amount=-30.0,
            raw_payee="Carrefour", payee="Carrefour", dedup_hash="hash-b",
        )
    )
    session.add(
        Transaction(
            account_id=1, date=date(2024, 1, 6), amount=-10.0,
            raw_payee="Netflix", payee="Netflix", dedup_hash=None,
        )
    )
    session.commit()

    assert find_existing_hashes(session, 1) == {"hash-a"}


def test_find_existing_external_ids_returns_only_that_accounts_non_null_ids():
    session = make_session()
    session.add(
        Transaction(
            account_id=1, date=date(2024, 1, 5), amount=-30.0,
            raw_payee="Carrefour", payee="Carrefour", external_id="FITID-A",
        )
    )
    session.add(
        Transaction(
            account_id=2, date=date(2024, 1, 5), amount=-30.0,
            raw_payee="Carrefour", payee="Carrefour", external_id="FITID-B",
        )
    )
    session.add(
        Transaction(
            account_id=1, date=date(2024, 1, 6), amount=-10.0,
            raw_payee="Sans FITID", payee="Sans FITID",
        )
    )
    session.commit()

    from backend.services.dedup import find_existing_external_ids

    assert find_existing_external_ids(session, 1) == {"FITID-A"}
