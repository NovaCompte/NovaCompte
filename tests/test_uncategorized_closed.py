"""Closed accounts are left out of the uncategorized totals, but keep their own count."""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Transaction
from backend.services import uncategorized


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session: Session, name: str, **fields) -> Account:
    account = Account(name=name, type="courant", currency="EUR", opening_balance=0.0, opening_date=date(2026, 1, 1), **fields)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _uncategorized(session: Session, account: Account, count: int) -> None:
    for index in range(count):
        session.add(Transaction(account_id=account.id, date=date(2026, 1, 1 + index), amount=-10.0, raw_payee="X", payee="X"))
    session.commit()


def test_closed_accounts_leave_the_total_but_keep_their_count(session):
    open_account = _account(session, "Ouvert")
    closed = _account(session, "Clos", is_closed=True)
    flagged = _account(session, "Exclu", exclude_from_uncategorized=True)
    _uncategorized(session, open_account, 2)
    _uncategorized(session, closed, 5)
    _uncategorized(session, flagged, 3)

    assert uncategorized.counted_total(session) == 2
    assert uncategorized.excluded_account_ids(session) == {closed.id, flagged.id}
    counts = {entry["account_id"]: entry for entry in uncategorized.account_counts(session)}
    assert counts[closed.id] == {"account_id": closed.id, "count": 5, "excluded": True}
    assert counts[open_account.id]["excluded"] is False
