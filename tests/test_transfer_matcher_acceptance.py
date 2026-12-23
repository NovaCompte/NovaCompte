from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Transaction
from backend.services import qif_money_import
from backend.services.seed_categories import seed_categories_from_csv

MONEY_FILE = Path(__file__).resolve().parent / "fixtures" / "money_export.qif"


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        seed_categories_from_csv(db_session)
        yield db_session


def test_bracket_transfer_links_once_counterpart_account_and_leg_exist(session):
    checking_account = Account(
        name="Compte courant exemple", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)
    )
    savings_account = Account(
        name="Livret exemple", type="epargne", opening_balance=0.0, opening_date=date(2024, 1, 1)
    )
    session.add(checking_account)
    session.add(savings_account)
    session.commit()
    session.refresh(checking_account)
    session.refresh(savings_account)

    savings_leg = Transaction(
        account_id=savings_account.id,
        date=date(2024, 1, 10),
        amount=-300.0,
        raw_payee="VIR VERS COMPTE COURANT",
        payee="VIR VERS COMPTE COURANT",
    )
    session.add(savings_leg)
    session.commit()
    session.refresh(savings_leg)

    raw_bytes = MONEY_FILE.read_bytes()
    analyzed = qif_money_import.analyze_money_import(session, checking_account.id, MONEY_FILE.name, raw_bytes)
    qif_money_import.commit_money_import(session, analyzed["token"])

    session.refresh(savings_leg)
    checking_leg = session.exec(
        select(Transaction).where(
            Transaction.account_id == checking_account.id,
            Transaction.date == date(2024, 1, 10),
            Transaction.amount == 300.0,
        )
    ).one()
    assert checking_leg.linked_transaction_id == savings_leg.id
    assert savings_leg.linked_transaction_id == checking_leg.id
    assert savings_leg.is_transfer is True

    # The other "[Livret exemple]" transfers of the file have no counterpart leg and stay unlinked.
    unmatched = session.exec(
        select(Transaction).where(
            Transaction.account_id == checking_account.id,
            Transaction.is_transfer.is_(True),
            Transaction.id != checking_leg.id,
        )
    ).all()
    assert len(unmatched) == 3
    assert all(t.linked_transaction_id is None for t in unmatched)
