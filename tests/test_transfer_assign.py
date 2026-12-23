"""assign_transfer / clear_transfer / find_counterpart / transfer_fields (transfer_matcher)."""

from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Transaction
from backend.services import transfer_matcher
from backend.services.errors import NotFoundError, ValidationError


@pytest.fixture
def session(tmp_path: Path) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, name: str, is_closed: bool = False) -> int:
    account = Account(
        name=name,
        type="courant",
        opening_balance=0.0,
        opening_date=date(2024, 1, 1),
        is_closed=is_closed,
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _tx(session: Session, account_id: int, amount: float, day: int = 5, **overrides) -> Transaction:
    defaults = dict(
        account_id=account_id,
        date=date(2024, 1, day),
        amount=amount,
        raw_payee="VIREMENT",
        payee="VIREMENT",
    )
    defaults.update(overrides)
    transaction = Transaction(**defaults)
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _reload(session: Session, transaction: Transaction) -> Transaction:
    session.expire_all()
    return session.get(Transaction, transaction.id)


def test_assign_links_existing_counterpart(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0)
    opposite = _tx(session, b, 50.0, day=6)

    result = transfer_matcher.assign_transfer(session, source.id, b)

    assert result == {"state": "linked", "linked_transaction_id": opposite.id}
    source, opposite = _reload(session, source), _reload(session, opposite)
    assert source.is_transfer and opposite.is_transfer
    assert source.linked_transaction_id == opposite.id
    assert opposite.linked_transaction_id == source.id


def test_assign_pending_when_nothing_in_front(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0)

    result = transfer_matcher.assign_transfer(session, source.id, b)

    assert result == {"state": "pending", "linked_transaction_id": None}
    source = _reload(session, source)
    assert source.is_transfer
    assert source.linked_transaction_id is None
    assert source.transfer_target_account_id == b
    assert len(session.exec(select(Transaction)).all()) == 1


def test_assign_with_mirror_creates_opposite_operation(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0)

    result = transfer_matcher.assign_transfer(session, source.id, b, create_mirror=True)

    assert result["state"] == "mirror_created"
    mirror = session.get(Transaction, result["linked_transaction_id"])
    assert mirror.account_id == b
    assert mirror.amount == 50.0
    assert mirror.date == source.date
    assert mirror.payee == "Virement : Courant"
    assert mirror.is_transfer
    assert mirror.dedup_hash is None and mirror.import_batch_id is None
    assert mirror.category_id is None
    assert _reload(session, source).linked_transaction_id == mirror.id
    assert mirror.linked_transaction_id == source.id


def test_mirror_not_created_when_counterpart_exists(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0)
    opposite = _tx(session, b, 50.0)

    result = transfer_matcher.assign_transfer(session, source.id, b, create_mirror=True)

    assert result == {"state": "linked", "linked_transaction_id": opposite.id}
    assert len(session.exec(select(Transaction)).all()) == 2


def test_two_equal_candidates_closest_date_then_lowest_id(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0, day=10)
    far = _tx(session, b, 50.0, day=12)
    near_first = _tx(session, b, 50.0, day=11)
    near_second = _tx(session, b, 50.0, day=11)

    found = transfer_matcher.find_counterpart(session, source, b)

    assert found.id == near_first.id
    assert far.id != found.id and near_second.id != found.id


def test_candidate_already_linked_elsewhere_is_never_taken(session: Session):
    a, b, c = _account(session, "Courant"), _account(session, "Livret"), _account(session, "Autre")
    source = _tx(session, a, -50.0)
    taken = _tx(session, b, 50.0)
    elsewhere = _tx(session, c, -50.0, is_transfer=True)
    taken.is_transfer, taken.linked_transaction_id = True, elsewhere.id
    elsewhere.linked_transaction_id = taken.id
    session.add(taken)
    session.add(elsewhere)
    session.commit()

    result = transfer_matcher.assign_transfer(session, source.id, b)

    assert result["state"] == "pending"
    assert _reload(session, taken).linked_transaction_id == elsewhere.id


def test_candidate_outside_window_or_wrong_amount_is_ignored(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0, day=1)
    _tx(session, b, 50.0, day=20)
    _tx(session, b, 49.0, day=2)

    assert transfer_matcher.find_counterpart(session, source, b) is None


def test_reassign_to_other_account_frees_previous_partner(session: Session):
    a, b, c = _account(session, "Courant"), _account(session, "Livret"), _account(session, "Autre")
    source = _tx(session, a, -50.0)
    partner = _tx(session, b, 50.0)
    transfer_matcher.assign_transfer(session, source.id, b)

    result = transfer_matcher.assign_transfer(session, source.id, c)

    assert result["state"] == "pending"
    partner = _reload(session, partner)
    assert partner.is_transfer is False
    assert partner.linked_transaction_id is None
    source = _reload(session, source)
    assert source.linked_transaction_id is None
    assert source.transfer_target_account_id == c


def test_assign_refuses_split_closed_and_same_account(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    closed = _account(session, "Ancien", is_closed=True)
    plain = _tx(session, a, -50.0)
    split = _tx(session, a, -20.0, is_split=True)

    with pytest.raises(ValidationError):
        transfer_matcher.assign_transfer(session, split.id, b)
    with pytest.raises(ValidationError):
        transfer_matcher.assign_transfer(session, plain.id, closed)
    with pytest.raises(ValidationError):
        transfer_matcher.assign_transfer(session, plain.id, a)


def test_assign_unknown_transaction_or_account(session: Session):
    a = _account(session, "Courant")
    plain = _tx(session, a, -50.0)

    with pytest.raises(NotFoundError):
        transfer_matcher.assign_transfer(session, 999, a)
    with pytest.raises(NotFoundError):
        transfer_matcher.assign_transfer(session, plain.id, 999)


def test_assign_clears_category(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0, category_id=None, category_source="manual")
    transfer_matcher.assign_transfer(session, source.id, b)

    source = _reload(session, source)
    assert source.category_id is None
    assert source.category_source is None


def test_clear_transfer_unlinks_both_sides_and_pending(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0)
    opposite = _tx(session, b, 50.0)
    transfer_matcher.assign_transfer(session, source.id, b)

    transfer_matcher.clear_transfer(session, source.id)
    source, opposite = _reload(session, source), _reload(session, opposite)
    assert not source.is_transfer and not opposite.is_transfer
    assert source.linked_transaction_id is None and opposite.linked_transaction_id is None

    pending = _tx(session, a, -10.0)
    transfer_matcher.assign_transfer(session, pending.id, b)
    transfer_matcher.clear_transfer(session, pending.id)
    pending = _reload(session, pending)
    assert not pending.is_transfer
    assert pending.transfer_target_account_id is None
    assert pending.transfer_target_name is None


def test_clear_transfer_on_normal_operation_is_a_noop(session: Session):
    a = _account(session, "Courant")
    plain = _tx(session, a, -5.0)

    transfer_matcher.clear_transfer(session, plain.id)

    assert not _reload(session, plain).is_transfer


def test_transfer_fields_states(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    normal = _tx(session, a, -1.0)
    linked_a = _tx(session, a, -50.0)
    linked_b = _tx(session, b, 50.0)
    transfer_matcher.assign_transfer(session, linked_a.id, b)
    pending_by_id = _tx(session, a, -20.0, day=20)
    transfer_matcher.assign_transfer(session, pending_by_id.id, b)
    pending_by_name = _tx(
        session, a, -30.0, day=25, is_transfer=True, transfer_target_name="Livret"
    )

    fields = transfer_matcher.transfer_fields(
        session, [normal, linked_a, linked_b, pending_by_id, pending_by_name]
    )

    assert fields[normal.id] == {"transfer_account_id": None, "transfer_state": "none"}
    assert fields[linked_a.id] == {"transfer_account_id": b, "transfer_state": "linked"}
    assert fields[linked_b.id] == {"transfer_account_id": a, "transfer_state": "linked"}
    assert fields[pending_by_id.id] == {"transfer_account_id": b, "transfer_state": "pending"}
    assert fields[pending_by_name.id] == {"transfer_account_id": b, "transfer_state": "pending"}


def test_pending_by_account_id_links_when_counterpart_arrives(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0)
    transfer_matcher.assign_transfer(session, source.id, b)
    opposite = _tx(session, b, 50.0, day=6)

    linked = transfer_matcher.link_bracket_transfers(session)

    assert linked == 1
    source, opposite = _reload(session, source), _reload(session, opposite)
    assert source.linked_transaction_id == opposite.id
    assert opposite.linked_transaction_id == source.id
    assert opposite.is_transfer
    assert source.transfer_target_account_id is None


def test_pending_stays_pending_without_counterpart(session: Session):
    a, b = _account(session, "Courant"), _account(session, "Livret")
    source = _tx(session, a, -50.0)
    transfer_matcher.assign_transfer(session, source.id, b)
    _tx(session, b, 70.0, day=6)

    assert transfer_matcher.link_bracket_transfers(session) == 0

    source = _reload(session, source)
    assert source.linked_transaction_id is None
    assert source.transfer_target_account_id == b
