"""Tests of the bank fetch into the usual import preview (bank_sync.default_date_from, fetch_preview).

Enable Banking is played by FakeBank from tests/test_bank_sync.py; the preview, the commit and
the undo are the regular import functions, working on a cache folder under tmp_path.
"""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlmodel import Session, func, select

from backend.models import Account, BankAccountLink, BankSession, ImportBatch, Transaction
from backend.services import bank_api, bank_import, bank_sync, qif_money_import
from backend.services.errors import NotFoundError, ValidationError
from backend.services.import_dispatch import commit_import
from backend.services.imports_service import undo_import
from tests.test_bank_sync import add_account, bank, connect, db, links  # noqa: F401  (fixtures)

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def import_folders(tmp_path, monkeypatch):
    """Cache and archive folders of the import under tmp_path, as in tests/test_imports_api.py."""
    monkeypatch.setattr(qif_money_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(qif_money_import, "imports_dir", lambda: tmp_path / "imports")
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")


@pytest.fixture
def linked(db, bank) -> dict:
    """Boursorama connected, its current account feeding an open NovaCompte account in euros."""
    connect(db, bank)
    account = add_account(db, "Compte courant")
    link_id = links(db)[0]["link_id"]
    bank_sync.set_link(db, link_id, account.id)
    return {"link_id": link_id, "account_id": account.id}


@pytest.fixture
def unlinked(db, linked) -> dict:
    """The card of the same connection, fed into no NovaCompte account."""
    return {"link_id": links(db)[1]["link_id"]}


def add_transaction(db: Session, account_id: int, day: date, amount: float, payee: str) -> Transaction:
    """Insert an operation typed by hand (no import batch, no external id)."""
    transaction = Transaction(account_id=account_id, date=day, amount=amount, raw_payee=payee, payee=payee)
    db.add(transaction)
    db.commit()
    db.refresh(transaction)
    return transaction


def close_account(db: Session, account_id: int) -> None:
    """Close a NovaCompte account."""
    account = db.get(Account, account_id)
    account.is_closed = True
    db.add(account)
    db.commit()


def count_transactions(db: Session, account_id: int) -> int:
    """Number of operations of an account."""
    return db.exec(select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id)).one()


def expire(db: Session) -> None:
    """Make every bank connection's consent end a minute ago."""
    for connection in db.exec(select(BankSession)).all():
        connection.valid_until = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.add(connection)
    db.commit()


# Tests given by the plan (verbatim).


def test_fetch_gives_the_usual_preview(db, bank, linked):
    preview = bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert preview["account_id"] == linked["account_id"] and preview["token"]
    assert preview["summary"]["total"] == 3 and preview["summary"]["new"] == 3
    assert preview["filename"] == "banque-boursorama-banque-2026-12-10.ofx"
    assert preview["ledger_balance"] == 558.18
    assert preview["date_notice"] == "Lignes écartées : 1 opération en attente."


def test_second_fetch_after_commit_only_shows_exact_duplicates(db, bank, linked):
    first = bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    commit_import(db, first["token"])
    again = bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert again["summary"]["new"] == 0 and again["summary"]["duplicates"] == 3


def test_operation_typed_from_a_qif_comes_back_as_probable_duplicate(db, bank, linked):
    add_transaction(db, linked["account_id"], date(2026, 12, 8), -32.38, "CARTE 07/12/26 LIDL")   # no external_id
    preview = bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert preview["summary"]["probable_duplicates"] == 1


def test_committed_fetch_is_an_import_batch_that_can_be_undone(db, bank, linked):
    result = commit_import(db, bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)["token"])
    assert bank_sync.status(db)["sessions"][0]["accounts"][0]["last_import_at"] is not None
    undo_import(db, result["import_batch_id"])
    assert count_transactions(db, linked["account_id"]) == 0


def test_period_starts_ten_days_before_the_last_imported_operation(db, bank, linked):
    commit_import(db, bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)["token"])     # last booked: 2026-12-09
    add_transaction(db, linked["account_id"], date(2027, 6, 1), -1.0, "saisie future")          # manual, in the future
    bank.calls.clear()
    bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert bank.last_transactions_query == {"date_from": "2026-11-29"}


def test_first_fetch_asks_for_the_longest_period_and_a_chosen_date_wins(db, bank, linked):
    bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert bank.last_transactions_query == {"strategy": "longest"}
    bank_sync.fetch_preview(db, linked["link_id"], date_from=date(2026, 1, 1), today=TODAY)
    assert bank.last_transactions_query == {"date_from": "2026-01-01"}


def test_fetch_refusals_write_nothing(db, bank, linked, unlinked):
    close_account(db, linked["account_id"])
    for link_id in (linked["link_id"], unlinked["link_id"]):
        with pytest.raises(ValidationError):
            bank_sync.fetch_preview(db, link_id, today=TODAY)
    assert bank_sync.status(db)["sessions"][0]["accounts"][0]["account_id"] is None
    with pytest.raises(NotFoundError):
        bank_sync.fetch_preview(db, 99999, today=TODAY)


def test_expired_connection_is_refused_without_calling_the_bank(db, bank, linked):
    expire(db); bank.calls.clear()
    with pytest.raises(ValidationError, match="reconnectez"):
        bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert bank.calls == []


def test_bank_failure_leaves_no_cached_file(db, bank, linked, tmp_path):
    bank.go_down()
    with pytest.raises(bank_api.BankApiUnavailable):
        bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert not list((tmp_path / "import_cache").glob("*"))


# Decisions the tests above do not cover.


def test_refusals_happen_before_any_call_and_store_nothing(db, bank, linked, unlinked, tmp_path):
    bank.calls.clear()
    with pytest.raises(ValidationError, match="aucun compte NovaCompte"):
        bank_sync.fetch_preview(db, unlinked["link_id"], today=TODAY)
    db.delete(db.get(Account, linked["account_id"]))                   # vanished NovaCompte account
    db.commit()
    with pytest.raises(ValidationError, match="n'existe plus ou est clos"):
        bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert bank.calls == [] and db.exec(select(ImportBatch)).all() == []
    assert not list((tmp_path / "import_cache").glob("*"))


def test_fetch_deadline_starts_before_the_balances(db, bank, linked, monkeypatch, tmp_path):
    monkeypatch.setattr(bank_api, "FETCH_DEADLINE_SECONDS", 0)
    bank.calls.clear()
    with pytest.raises(bank_api.BankApiUnavailable, match="trop longue"):
        bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert bank.calls == [] and not list((tmp_path / "import_cache").glob("*"))


def test_link_without_uid_is_refused(db, bank, linked):
    link = db.get(BankAccountLink, linked["link_id"])
    link.uid = None
    db.add(link)
    db.commit()
    bank.calls.clear()
    with pytest.raises(ValidationError, match="identifiant"):
        bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert bank.calls == []


def test_bank_refusal_leaves_no_cached_file(db, bank, linked, tmp_path):
    bank.refuse_all(403)
    with pytest.raises(bank_api.BankApiRefused):
        bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert not list((tmp_path / "import_cache").glob("*"))


def test_file_name_drops_accents_and_punctuation(db, bank, linked):
    connection = db.exec(select(BankSession)).one()
    connection.bank_name = "Crédit Agricole d'Île-de-France"
    db.add(connection)
    db.commit()
    preview = bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert preview["filename"] == "banque-credit-agricole-d-ile-de-france-2026-12-10.ofx"


def test_lines_in_another_currency_than_the_account_are_left_out(db, bank, linked):
    account = db.get(Account, linked["account_id"])
    account.currency = "USD"
    db.add(account)
    db.commit()
    preview = bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    assert preview["summary"]["total"] == 0
    assert preview["date_notice"] == "Lignes écartées : 1 opération en attente, 3 en devise étrangère."


def test_nothing_skipped_gives_no_notice(db, bank, linked):
    bank.transactions = bank.transactions[:3]
    assert bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)["date_notice"] is None


def test_default_date_from_ignores_manual_and_future_operations(db, linked):
    account_id = linked["account_id"]
    assert bank_sync.default_date_from(db, account_id, TODAY) is None
    add_transaction(db, account_id, date(2026, 12, 9), -5.0, "saisie")             # manual
    assert bank_sync.default_date_from(db, account_id, TODAY) is None
    batch = ImportBatch(account_id=account_id, filename="releve.qif", format="QIF")
    db.add(batch)
    db.commit()
    for day in (date(2026, 11, 20), date(2026, 12, 10), date(2026, 12, 15)):        # the last one is future
        db.add(Transaction(account_id=account_id, date=day, amount=-1.0, raw_payee="x", payee="x",
                           import_batch_id=batch.id))
    db.commit()
    assert bank_sync.default_date_from(db, account_id, TODAY) == date(2026, 11, 30)


def test_future_date_from_is_refused_before_any_call(db, bank, linked):
    bank.calls.clear()
    with pytest.raises(ValidationError, match="ne peut pas être dans le futur") as refused:
        bank_sync.fetch_preview(db, linked["link_id"], date_from=TODAY + timedelta(days=1), today=TODAY)
    assert refused.value.message == refused.value.message_fr
    assert bank.calls == []
    assert bank_sync.fetch_preview(db, linked["link_id"], date_from=TODAY, today=TODAY)["token"]


# C-271: a bank may give the same entry_reference to another operation at a later reading.


def booked(reference: str, day: str, amount: str, label: str) -> dict:
    """A booked debit as the bank sends it."""
    return {"entry_reference": reference, "status": "BOOK", "booking_date": day,
            "transaction_amount": {"amount": amount, "currency": "EUR"}, "credit_debit_indicator": "DBIT",
            "remittance_information": [label]}


def read_and_commit(db, linked) -> dict:
    """Fetch the linked account, commit the preview, return its summary."""
    preview = bank_sync.fetch_preview(db, linked["link_id"], today=TODAY)
    commit_import(db, preview["token"])
    return preview["summary"]


@pytest.mark.parametrize(
    "day,amount,label",
    [
        ("2026-12-09", "80.00", "CARTE STATION SERVICE"),
        ("2026-12-09", "19.99", "PRLV SEPA FREE MOBILE"),  # the monthly repeat
        ("2026-11-11", "55.00", "PRLV SEPA FREE MOBILE"),
    ],
    ids=["other-everything", "same-amount-and-payee-next-month", "other-amount"],
)
def test_a_reference_reused_for_another_operation_is_not_a_duplicate(db, bank, linked, day, amount, label):
    bank.transactions = [booked("1", "2026-11-09", "19.99", "PRLV SEPA FREE MOBILE")]
    read_and_commit(db, linked)
    bank.transactions = [booked("1", day, amount, label)]

    assert read_and_commit(db, linked)["new"] == 1
    assert count_transactions(db, linked["account_id"]) == 2
    # Read again, the new operation is recognized: its substitute id is stable.
    assert read_and_commit(db, linked)["duplicates"] == 1
    assert count_transactions(db, linked["account_id"]) == 2


@pytest.mark.parametrize(
    "day,amount,label",
    [
        ("2026-12-02", "19.99", "PRLV SEPA FREE MOBILE"),
        ("2026-12-03", "19.99", "PRLV SEPA FREE MOBILE FACTURE"),  # booked a day later, longer label
        ("2026-12-02", "19.99", "FREE"),
        ("2026-12-02", "21.50", "PRLV SEPA FREE MOBILE"),  # as after an amount corrected by hand
    ],
    ids=["identical", "next-day", "other-label", "other-amount-same-day"],
)
def test_the_same_operation_read_again_stays_a_duplicate(db, bank, linked, day, amount, label):
    bank.transactions = [booked("1", "2026-12-02", "19.99", "PRLV SEPA FREE MOBILE")]
    read_and_commit(db, linked)
    bank.transactions = [booked("1", day, amount, label)]

    assert read_and_commit(db, linked)["duplicates"] == 1
    assert count_transactions(db, linked["account_id"]) == 1


@pytest.mark.parametrize("day", ["2026-11-22", "2026-12-17"], ids=["moved-earlier", "moved-later"])
def test_an_operation_whose_date_the_user_moved_stays_a_duplicate(db, bank, linked, day):
    bank.transactions = [booked("1", "2026-12-02", "19.99", "PRLV SEPA FREE MOBILE")]
    read_and_commit(db, linked)
    operation = db.exec(select(Transaction).where(Transaction.external_id == "1")).one()
    operation.date = date.fromisoformat(day)
    db.add(operation)
    db.commit()

    assert read_and_commit(db, linked)["duplicates"] == 1
    assert count_transactions(db, linked["account_id"]) == 1


def test_the_monthly_repeat_under_the_same_reference_is_new(db, bank, linked):
    bank.transactions = [booked("1", "2026-11-02", "19.99", "PRLV SEPA FREE MOBILE")]
    read_and_commit(db, linked)
    bank.transactions = [booked("1", "2026-11-30", "19.99", "PRLV SEPA FREE MOBILE")]  # 28 days: February

    assert read_and_commit(db, linked)["new"] == 1


def test_a_substitute_id_survives_the_deletion_of_the_first_operation(db, bank, linked):
    """Once the older operation is gone the reference is free again: the newer one must not come back."""
    bank.transactions = [booked("1", "2026-11-09", "19.99", "PRLV SEPA FREE MOBILE")]
    read_and_commit(db, linked)
    bank.transactions = [booked("1", "2026-12-09", "80.00", "CARTE STATION SERVICE")]
    read_and_commit(db, linked)
    first = db.exec(select(Transaction).where(Transaction.external_id == "1")).one()
    db.delete(first)
    db.commit()

    assert read_and_commit(db, linked)["duplicates"] == 1
    assert count_transactions(db, linked["account_id"]) == 1
