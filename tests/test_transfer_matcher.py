from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Transaction
from backend.services import transfer_matcher


@pytest.fixture
def session(tmp_path: Path) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _make_account(session: Session, name: str) -> int:
    account = Account(name=name, type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _make_transaction(session: Session, account_id: int, **overrides) -> Transaction:
    defaults = dict(
        account_id=account_id,
        date=date(2024, 1, 5),
        amount=-50.0,
        raw_payee="VIR SEPA Vers Compte Epargne",
        payee="VIR SEPA Vers Compte Epargne",
        is_transfer=True,
        transfer_target_name="Compte Epargne",
    )
    defaults.update(overrides)
    transaction = Transaction(**defaults)
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_links_pending_bracket_transfer_when_target_account_and_leg_exist(session: Session):
    source_account_id = _make_account(session, "Compte Courant")
    target_account_id = _make_account(session, "Compte Epargne")

    source_leg = _make_transaction(session, source_account_id)
    target_leg = _make_transaction(
        session,
        target_account_id,
        amount=50.0,
        raw_payee="VIR RECU",
        payee="VIR RECU",
        is_transfer=False,
        transfer_target_name=None,
    )

    linked_count = transfer_matcher.link_bracket_transfers(session)

    assert linked_count == 1
    session.refresh(source_leg)
    session.refresh(target_leg)
    assert source_leg.linked_transaction_id == target_leg.id
    assert target_leg.linked_transaction_id == source_leg.id
    assert target_leg.is_transfer is True


def test_does_not_link_when_target_account_does_not_exist_yet(session: Session):
    source_account_id = _make_account(session, "Compte Courant")
    source_leg = _make_transaction(session, source_account_id)

    linked_count = transfer_matcher.link_bracket_transfers(session)

    assert linked_count == 0
    session.refresh(source_leg)
    assert source_leg.linked_transaction_id is None


def test_does_not_link_when_no_opposite_amount_transaction_exists(session: Session):
    source_account_id = _make_account(session, "Compte Courant")
    target_account_id = _make_account(session, "Compte Epargne")
    source_leg = _make_transaction(session, source_account_id)
    _make_transaction(
        session,
        target_account_id,
        amount=999.0,
        is_transfer=False,
        transfer_target_name=None,
    )

    linked_count = transfer_matcher.link_bracket_transfers(session)

    assert linked_count == 0
    session.refresh(source_leg)
    assert source_leg.linked_transaction_id is None


def test_does_not_link_when_opposite_amount_is_outside_date_window(session: Session):
    source_account_id = _make_account(session, "Compte Courant")
    target_account_id = _make_account(session, "Compte Epargne")
    source_leg = _make_transaction(session, source_account_id, date=date(2024, 1, 5))
    _make_transaction(
        session,
        target_account_id,
        amount=50.0,
        date=date(2024, 2, 5),
        is_transfer=False,
        transfer_target_name=None,
    )

    linked_count = transfer_matcher.link_bracket_transfers(session)

    assert linked_count == 0
    session.refresh(source_leg)
    assert source_leg.linked_transaction_id is None


def test_picks_closest_date_when_multiple_candidates_match(session: Session):
    source_account_id = _make_account(session, "Compte Courant")
    target_account_id = _make_account(session, "Compte Epargne")
    source_leg = _make_transaction(session, source_account_id, date=date(2024, 1, 5))
    far_candidate = _make_transaction(
        session,
        target_account_id,
        amount=50.0,
        date=date(2024, 1, 7),
        is_transfer=False,
        transfer_target_name=None,
    )
    close_candidate = _make_transaction(
        session,
        target_account_id,
        amount=50.0,
        date=date(2024, 1, 6),
        is_transfer=False,
        transfer_target_name=None,
    )

    transfer_matcher.link_bracket_transfers(session)

    session.refresh(source_leg)
    assert source_leg.linked_transaction_id == close_candidate.id
    session.refresh(far_candidate)
    assert far_candidate.linked_transaction_id is None


def test_already_linked_transactions_are_skipped(session: Session):
    source_account_id = _make_account(session, "Compte Courant")
    target_account_id = _make_account(session, "Compte Epargne")
    other_leg = _make_transaction(session, target_account_id, amount=50.0, is_transfer=False, transfer_target_name=None)
    source_leg = _make_transaction(session, source_account_id, linked_transaction_id=other_leg.id)
    other_leg.linked_transaction_id = source_leg.id
    session.add(other_leg)
    session.commit()

    linked_count = transfer_matcher.link_bracket_transfers(session)

    assert linked_count == 0


def test_suggests_pair_with_vir_keyword_and_opposite_amount_across_accounts(session: Session):
    account_a = _make_account(session, "Compte Courant")
    account_b = _make_account(session, "AXA")
    txn_a = _make_transaction(
        session, account_a, amount=-100.0, raw_payee="VIR SEPA Vers Axa Banque", payee="VIR SEPA Vers Axa Banque",
        is_transfer=False, transfer_target_name=None,
    )
    txn_b = _make_transaction(
        session, account_b, amount=100.0, raw_payee="VIR RECU", payee="VIR RECU",
        is_transfer=False, transfer_target_name=None, date=date(2024, 1, 6),
    )

    suggestions = transfer_matcher.suggest_heuristic_transfers(session)

    assert len(suggestions) == 1
    suggestion = suggestions[0]
    ids = {suggestion["transaction_a"]["id"], suggestion["transaction_b"]["id"]}
    assert ids == {txn_a.id, txn_b.id}
    assert suggestion["date_diff_days"] == 1


def test_does_not_suggest_pair_without_transfer_keyword(session: Session):
    account_a = _make_account(session, "Compte Courant")
    account_b = _make_account(session, "AXA")
    _make_transaction(
        session, account_a, amount=-100.0, raw_payee="CARTE Supermarche", payee="CARTE Supermarche",
        is_transfer=False, transfer_target_name=None,
    )
    _make_transaction(
        session, account_b, amount=100.0, raw_payee="Depot especes", payee="Depot especes",
        is_transfer=False, transfer_target_name=None,
    )

    assert transfer_matcher.suggest_heuristic_transfers(session) == []


def test_does_not_suggest_pair_already_linked_or_same_account(session: Session):
    account_a = _make_account(session, "Compte Courant")
    _make_transaction(
        session, account_a, amount=-100.0, raw_payee="VIR SEPA Interne", payee="VIR SEPA Interne",
        is_transfer=False, transfer_target_name=None,
    )
    _make_transaction(
        session, account_a, amount=100.0, raw_payee="VIR RECU Interne", payee="VIR RECU Interne",
        is_transfer=False, transfer_target_name=None,
    )
    account_b = _make_account(session, "AXA")
    already_linked_a = _make_transaction(
        session, account_a, amount=-200.0, raw_payee="VIR SEPA Deja Lie", payee="VIR SEPA Deja Lie",
        is_transfer=True, transfer_target_name=None,
    )
    _make_transaction(
        session, account_b, amount=200.0, raw_payee="VIR RECU Deja Lie", payee="VIR RECU Deja Lie",
        is_transfer=True, transfer_target_name=None, linked_transaction_id=already_linked_a.id,
    )

    assert transfer_matcher.suggest_heuristic_transfers(session) == []


def _brute_force_heuristic(session: Session) -> list[dict]:
    """Reference: the original quadratic scan, kept to check the indexed version gives the same output.

    Card payments are left out first, as in the real matcher (a card payment is never a transfer).
    """
    candidates = [
        candidate
        for candidate in session.exec(select(Transaction).where(Transaction.is_transfer.is_(False))).all()
        if not transfer_matcher._is_card_payment(candidate)
    ]
    names = {account.id: account.name for account in session.exec(select(Account)).all()}
    suggestions = []
    seen_pairs: set[tuple[int, int]] = set()
    for transaction in candidates:
        if not transfer_matcher.TRANSFER_KEYWORD_PATTERN.search(transaction.payee or ""):
            continue
        for other in candidates:
            if other.account_id == transaction.account_id:
                continue
            if abs(other.amount + transaction.amount) >= transfer_matcher.AMOUNT_TOLERANCE:
                continue
            if abs((other.date - transaction.date).days) > transfer_matcher.HEURISTIC_MATCH_WINDOW_DAYS:
                continue
            pair_key = tuple(sorted((transaction.id, other.id)))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)
            suggestions.append(
                {
                    "transaction_a": transfer_matcher._side(transaction, names),
                    "transaction_b": transfer_matcher._side(other, names),
                    "date_diff_days": abs((transaction.date - other.date).days),
                }
            )
    suggestions.sort(key=lambda s: s["date_diff_days"])
    return suggestions


def test_heuristic_matches_brute_force_on_random_data(session: Session):
    """The amount-indexed matcher returns exactly the pairs, sides and order of the quadratic scan,
    including amounts a fraction of a cent apart around the tolerance."""
    import random

    rng = random.Random(42)
    accounts = [_make_account(session, f"Compte {i}") for i in range(4)]
    base_amounts = [10.0, 25.5, 100.0, 100.004, 99.996, 100.006, 0.004, 0.0, 1234.56]
    payees = ["VIR SEPA Epargne", "VIR RECU", "CARTE Supermarche", "PRLV EDF", ""]
    for _ in range(300):
        amount = rng.choice(base_amounts) * rng.choice([1, -1])
        session.add(
            Transaction(
                account_id=rng.choice(accounts),
                date=date(2024, 1, rng.randint(1, 20)),
                amount=amount,
                raw_payee=rng.choice(payees),
                payee=rng.choice(payees),
                is_transfer=rng.random() < 0.1,
            )
        )
    session.commit()

    expected = _brute_force_heuristic(session)
    assert expected, "the random data should produce some pairs"
    assert transfer_matcher.suggest_heuristic_transfers(session) == expected
