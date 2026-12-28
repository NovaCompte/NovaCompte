"""Monthly settlement of a deferred debit card (account of type "carte").

The current account is debited once a month for all the purchases of the card. That debit is a
transfer to the card account, whose opposite operation is always created, because many card
statements never show it. When the statement does show it, the line takes its place.
"""

from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, func, select

from backend.models import Account, Rule, Transaction
from backend.services import bank_import
from backend.services.imports_service import undo_import
from backend.services.transfer_matcher import assign_transfer

CURRENT, CARD, SAVINGS = 1, 2, 3


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    opened = date(2026, 11, 1)
    with Session(engine) as db_session:
        db_session.add(Account(id=CURRENT, name="Courant", type="courant", opening_date=opened))
        db_session.add(Account(id=CARD, name="Carte", type="carte", opening_date=opened))
        db_session.add(Account(id=SAVINGS, name="Livret", type="epargne", opening_date=opened))
        db_session.commit()
        yield db_session


def _add(session: Session, account_id: int, day: date, amount: float, payee: str = "PRLV CARTE DIFFEREE") -> Transaction:
    """Store one ordinary operation."""
    transaction = Transaction(account_id=account_id, date=day, amount=amount, payee=payee, raw_payee=payee)
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _import(session: Session, account_id: int, *records: tuple[str, str, str]) -> dict:
    """Import a bank QIF made of (dd/mm/yyyy, amount, payee) records."""
    body = "".join(f"D{day}\r\nT{amount}\r\nP{payee}\r\n^\r\n" for day, amount, payee in records)
    raw = ("!Type:Bank\r\n" + body).encode("utf-8")
    analyzed = bank_import.analyze_bank_import(session, account_id, "f.qif", raw)
    return bank_import.commit_bank_import(session, analyzed["token"])


def _settlement_rule(session: Session) -> None:
    """The rule the user creates once: the monthly debit is a transfer to the card."""
    session.add(Rule(field="payee", match_type="contient", pattern="CARTE DIFFEREE", transfer_account_id=CARD))
    session.commit()


def _balance(session: Session, account_id: int) -> float:
    """Sum of the operations of an account, to the cent."""
    total = session.exec(select(func.sum(Transaction.amount)).where(Transaction.account_id == account_id)).one()
    return round(total or 0.0, 2)


def _count(session: Session, account_id: int) -> int:
    """Number of operations of an account."""
    return len(session.exec(select(Transaction).where(Transaction.account_id == account_id)).all())


@pytest.mark.parametrize("card_type", ["carte", " Carte "])
def test_a_debit_to_a_card_creates_the_settlement(session, card_type):
    card = session.get(Account, CARD)
    card.type = card_type
    session.add(card)
    session.commit()
    debit = _add(session, CURRENT, date(2026, 12, 4), -102.5)

    result = assign_transfer(session, debit.id, CARD)

    assert result["state"] == "mirror_created"
    mirror = session.get(Transaction, result["linked_transaction_id"])
    assert (mirror.account_id, mirror.amount, mirror.date) == (CARD, 102.5, date(2026, 12, 4))
    assert mirror.linked_transaction_id == debit.id


def test_nothing_is_created_for_a_credit_or_before_the_opening_date(session):
    credit = _add(session, CURRENT, date(2026, 12, 4), 30.0)
    before = _add(session, CURRENT, date(2026, 10, 31), -80.0)

    assert assign_transfer(session, credit.id, CARD)["state"] == "pending"
    assert assign_transfer(session, before.id, CARD)["state"] == "pending"
    assert _count(session, CARD) == 0


def test_a_debit_to_another_account_still_waits(session):
    debit = _add(session, CURRENT, date(2026, 12, 4), -50.0)

    assert assign_transfer(session, debit.id, SAVINGS)["state"] == "pending"


@pytest.mark.parametrize(("day", "linked"), [(19, True), (18, False)])
def test_a_settlement_already_there_is_linked_up_to_fifteen_days_apart(session, day, linked):
    settlement = _add(session, CARD, date(2026, 11, day), 102.5, "REGLEMENT")
    debit = _add(session, CURRENT, date(2026, 12, 4), -102.5)

    result = assign_transfer(session, debit.id, CARD)

    assert (result["state"] == "linked") is linked
    assert (result["linked_transaction_id"] == settlement.id) is linked


def test_the_wider_gap_works_from_the_card_side_and_stays_off_other_accounts(session):
    settlement = _add(session, CARD, date(2026, 11, 30), 102.5, "REGLEMENT")
    debit = _add(session, CURRENT, date(2026, 12, 8), -102.5)
    assert assign_transfer(session, settlement.id, CURRENT)["linked_transaction_id"] == debit.id

    _add(session, SAVINGS, date(2026, 11, 30), 70.0, "RECU")
    other = _add(session, CURRENT, date(2026, 12, 8), -70.0)
    assert assign_transfer(session, other.id, SAVINGS)["state"] == "pending"


def test_two_months_of_imports_with_a_rule_settle_the_card_alone(session):
    _settlement_rule(session)
    _import(session, CARD, ("12/11/2026", "-42.50", "RESTAURANT"), ("18/11/2026", "-60.00", "STATION"))
    _import(session, CURRENT, ("04/12/2026", "-102.50", "PRLV CARTE DIFFEREE"))
    assert _balance(session, CARD) == 0.0

    _import(session, CARD, ("10/12/2026", "-20.00", "CINEMA"))
    assert _balance(session, CARD) == -20.0
    _import(session, CURRENT, ("04/01/2027", "-20.00", "PRLV CARTE DIFFEREE"))
    assert _balance(session, CARD) == 0.0


def test_the_settlement_line_of_the_card_statement_takes_the_place_of_the_created_one(session):
    _settlement_rule(session)
    _import(session, CURRENT, ("04/12/2026", "-102.50", "PRLV CARTE DIFFEREE"))

    committed = _import(
        session, CARD,
        ("12/11/2026", "-42.50", "RESTAURANT"), ("18/11/2026", "-60.00", "STATION"),
        ("30/11/2026", "102.50", "REGLEMENT"),
    )

    assert committed["summary"]["mirrors"] == 1
    assert _count(session, CARD) == 3
    assert _balance(session, CARD) == 0.0


def test_same_amount_two_months_running_keeps_two_settlements(session):
    _settlement_rule(session)
    _import(
        session, CURRENT,
        ("04/12/2026", "-50.00", "PRLV CARTE DIFFEREE"), ("04/01/2027", "-50.00", "PRLV CARTE DIFFEREE"),
    )

    committed = _import(session, CARD, ("30/11/2026", "50.00", "REGLEMENT"), ("31/12/2026", "50.00", "REGLEMENT"))

    assert committed["summary"]["mirrors"] == 2
    assert _count(session, CARD) == 2


def test_undoing_then_importing_again_does_not_settle_twice(session, monkeypatch, tmp_path):
    monkeypatch.setattr("backend.services.imports_service.create_backup", lambda *_: tmp_path / "backup.db")
    _settlement_rule(session)
    line = ("04/12/2026", "-102.50", "PRLV CARTE DIFFEREE")
    batch_id = _import(session, CURRENT, line)["import_batch_id"]

    undo_import(session, batch_id)
    _import(session, CURRENT, line)

    assert _count(session, CARD) == 1
    assert _balance(session, CARD) == 102.5
