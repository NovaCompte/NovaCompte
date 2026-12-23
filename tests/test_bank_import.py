from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Category, Rule, Transaction
from backend.services import bank_import, categorizer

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

SAMPLE_BANK_QIF_WITH_CATEGORY = (
    "!Type:Bank\r\n"
    "D10/07/2026\r\n"
    "T-9.64\r\n"
    "PPRLV SEPA AXA ASSURANCES VIE MUTUELLE\r\n"
    "LAssurance habitation et RC\r\n"
    "^\r\n"
).encode("utf-8")


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "import_cache")
    monkeypatch.setattr(bank_import, "imports_dir", lambda: tmp_path / "imports")
    with Session(engine) as db_session:
        yield db_session


def test_analyze_bank_import_parses_qif_bank_dates_and_ignores_categories(session):
    analyzed = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF_WITH_CATEGORY)

    assert analyzed["summary"] == {"total": 1, "new": 1, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 1, "transfers": 0}
    line = analyzed["lines"][0]
    assert line["date"] == "2026-07-10"
    assert line["category_path"] is None
    assert line["category_id"] is None
    assert line["is_transfer"] is False
    assert line["is_split"] is False


def test_analyze_bank_import_handles_two_digit_year_dates(session):
    analyzed = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF)

    assert analyzed["summary"] == {"total": 2, "new": 2, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 2, "transfers": 0}
    assert analyzed["lines"][0]["date"] == "2026-06-03"
    assert analyzed["lines"][1]["date"] == "2026-06-02"


def test_commit_bank_import_writes_transactions_with_no_category(session):
    analyzed = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF)
    committed = bank_import.commit_bank_import(session, analyzed["token"])

    assert committed["summary"] == {"total": 2, "new": 2, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 2}

    transactions = session.exec(select(Transaction).where(Transaction.account_id == 1)).all()
    assert len(transactions) == 2
    assert all(t.category_id is None and not t.is_split and not t.is_transfer for t in transactions)


def test_reimporting_same_bank_qif_file_produces_zero_new_transactions(session):
    first = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF)
    bank_import.commit_bank_import(session, first["token"])

    second = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF)
    assert second["summary"]["new"] == 0
    assert second["summary"]["duplicates"] == 2


def test_commit_bank_import_with_unknown_token_raises_file_not_found(session):
    with pytest.raises(FileNotFoundError):
        bank_import.commit_bank_import(session, "does-not-exist")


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
    "<SIGNONMSGSRSV1>\r\n"
    "<SONRS>\r\n"
    "<STATUS>\r\n"
    "<CODE>0\r\n"
    "<SEVERITY>INFO\r\n"
    "</STATUS>\r\n"
    "<DTSERVER>20260711000000\r\n"
    "<LANGUAGE>FRA\r\n"
    "</SONRS>\r\n"
    "</SIGNONMSGSRSV1>\r\n"
    "<BANKMSGSRSV1>\r\n"
    "<STMTTRNRS>\r\n"
    "<TRNUID>20260711000000\r\n"
    "<STATUS>\r\n"
    "<CODE>0\r\n"
    "<SEVERITY>INFO\r\n"
    "</STATUS>\r\n"
    "<STMTRS>\r\n"
    "<CURDEF>EUR\r\n"
    "<BANKACCTFROM>\r\n"
    "<BANKID>00000\r\n"
    "<BRANCHID>00000\r\n"
    "<ACCTID>00000000001\r\n"
    "<ACCTTYPE>CHECKING\r\n"
    "</BANKACCTFROM>\r\n"
    "<BANKTRANLIST>\r\n"
    "<DTSTART>20230711000000\r\n"
    "<DTEND>20260707000000\r\n"
    "<STMTTRN>\r\n"
    "<TRNTYPE>CREDIT\r\n"
    "<DTPOSTED>20230711\r\n"
    "<DTUSER>20230711\r\n"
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


def test_analyze_bank_import_parses_ofx_transactions_and_ledger_balance(session):
    analyzed = bank_import.analyze_bank_import(session, 1, "comptes.ofx", SAMPLE_OFX)

    assert analyzed["summary"] == {"total": 1, "new": 1, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 1, "transfers": 0}
    assert analyzed["ledger_balance"] == 1250.75
    assert analyzed["ledger_balance_date"] == "2026-07-07"

    line = analyzed["lines"][0]
    assert line["payee"] == "VIR M.OU MME EXEMPLE ABONNEMENT"
    assert line["external_id"] == "FIT000001"
    assert line["dedup_hash"] is None
    assert line["category_id"] is None


def test_commit_bank_import_writes_ofx_transaction_with_external_id(session):
    analyzed = bank_import.analyze_bank_import(session, 1, "comptes.ofx", SAMPLE_OFX)
    committed = bank_import.commit_bank_import(session, analyzed["token"])

    assert committed["summary"] == {"total": 1, "new": 1, "duplicates": 0, "probable_duplicates": 0, "mirrors": 0, "uncategorized": 1}

    transactions = session.exec(select(Transaction).where(Transaction.account_id == 1)).all()
    assert len(transactions) == 1
    assert transactions[0].external_id == "FIT000001"


def test_reimporting_same_ofx_file_produces_zero_new_transactions_via_fitid(session):
    first = bank_import.analyze_bank_import(session, 1, "comptes.ofx", SAMPLE_OFX)
    bank_import.commit_bank_import(session, first["token"])

    second = bank_import.analyze_bank_import(session, 1, "comptes.ofx", SAMPLE_OFX)
    assert second["summary"]["new"] == 0
    assert second["summary"]["duplicates"] == 1


def test_analyze_bank_import_applies_matching_rule_to_qif_bank_line(session):
    category = Category(name="Assurance", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    session.add(Rule(field="payee", match_type="contient", pattern="AXA", category_id=category.id))
    session.commit()

    analyzed = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF_WITH_CATEGORY)

    line = analyzed["lines"][0]
    assert line["category_id"] == category.id
    assert line["is_uncategorized"] is False
    assert line["category_path"] is None  # bank category itself is still never resolved/stored


def test_commit_bank_import_writes_transaction_with_rule_matched_category(session):
    category = Category(name="Assurance", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    session.add(Rule(field="payee", match_type="contient", pattern="AXA", category_id=category.id))
    session.commit()

    analyzed = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF_WITH_CATEGORY)
    committed = bank_import.commit_bank_import(session, analyzed["token"])

    assert committed["summary"]["uncategorized"] == 0
    transactions = session.exec(select(Transaction).where(Transaction.account_id == 1)).all()
    assert transactions[0].category_id == category.id


def test_analyze_bank_import_applies_payee_memory_suggestion_to_ofx_line(session):
    from backend.models import PayeeMemory
    from backend.services.payee_normalize import normalize_payee

    category = Category(name="Abonnements", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    session.add(
        PayeeMemory(
            normalized_payee=normalize_payee("VIR M.OU MME EXEMPLE ABONNEMENT"),
            category_id=category.id,
            hit_count=3,
        )
    )
    session.commit()

    analyzed = bank_import.analyze_bank_import(session, 1, "comptes.ofx", SAMPLE_OFX)

    line = analyzed["lines"][0]
    assert line["category_id"] == category.id
    assert line["is_uncategorized"] is False


def test_commit_bank_import_does_not_feed_payee_memory_from_auto_categorization(session):
    from sqlmodel import select as sql_select

    from backend.models import PayeeMemory

    category = Category(name="Assurance", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    session.add(Rule(field="payee", match_type="contient", pattern="AXA", category_id=category.id))
    session.commit()

    analyzed = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF_WITH_CATEGORY)
    bank_import.commit_bank_import(session, analyzed["token"])

    memories = session.exec(sql_select(PayeeMemory)).all()
    assert memories == []


def test_bank_import_links_pending_transfer(session):
    """An operation waiting for its counterpart is linked once the other statement is imported."""
    from datetime import date

    from backend.models import Account
    from backend.services import transfer_matcher

    for name in ("Courant", "Livret"):
        session.add(Account(name=name, type="courant", opening_balance=0.0, opening_date=date(2026, 1, 1)))
    session.commit()
    source = Transaction(
        account_id=1, date=date(2026, 6, 3), amount=-50.0, raw_payee="VIR LIVRET", payee="VIR LIVRET"
    )
    session.add(source)
    session.commit()
    transfer_matcher.assign_transfer(session, source.id, 2)
    assert session.get(Transaction, source.id).linked_transaction_id is None

    statement = (
        "!Type:Bank\r\nD03/06/26\r\nT50.00\r\nPVIR RECU COURANT\r\n^\r\n"
    ).encode("utf-8")
    analyzed = bank_import.analyze_bank_import(session, 2, "livret.qif", statement)
    bank_import.commit_bank_import(session, analyzed["token"])

    session.expire_all()
    source = session.get(Transaction, source.id)
    opposite = session.exec(select(Transaction).where(Transaction.account_id == 2)).one()
    assert source.linked_transaction_id == opposite.id
    assert opposite.linked_transaction_id == source.id
    assert opposite.is_transfer


def _transfer_rule_setup(session):
    from datetime import date

    from backend.models import Account, Rule

    for name in ("Courant", "Livret"):
        session.add(Account(name=name, type="courant", opening_balance=0.0, opening_date=date(2026, 1, 1)))
    session.commit()
    session.add(Rule(field="payee", match_type="contient", pattern="LIVRET", category_id=None, transfer_account_id=2))
    session.commit()


STATEMENT_LIVRET = (
    "!Type:Bank\r\nD03/06/26\r\nT-50.00\r\nPVIR LIVRET A\r\n^\r\n"
).encode("utf-8")


def test_import_applies_transfer_rule_pending(session):
    _transfer_rule_setup(session)

    analyzed = bank_import.analyze_bank_import(session, 1, "courant.qif", STATEMENT_LIVRET)
    assert analyzed["lines"][0]["is_uncategorized"] is False
    committed = bank_import.commit_bank_import(session, analyzed["token"])

    assert committed["summary"]["uncategorized"] == 0
    transaction = session.exec(select(Transaction).where(Transaction.account_id == 1)).one()
    assert transaction.is_transfer and transaction.linked_transaction_id is None
    assert transaction.transfer_target_account_id == 2
    assert transaction.category_id is None


def test_import_transfer_rule_links_when_counterpart_exists(session):
    from datetime import date

    _transfer_rule_setup(session)
    opposite = Transaction(
        account_id=2, date=date(2026, 6, 4), amount=50.0, raw_payee="RECU", payee="RECU"
    )
    session.add(opposite)
    session.commit()

    analyzed = bank_import.analyze_bank_import(session, 1, "courant.qif", STATEMENT_LIVRET)
    bank_import.commit_bank_import(session, analyzed["token"])

    session.expire_all()
    transaction = session.exec(select(Transaction).where(Transaction.account_id == 1)).one()
    assert transaction.linked_transaction_id == opposite.id
    assert session.get(Transaction, opposite.id).linked_transaction_id == transaction.id


def test_preview_line_shows_the_category_a_rule_will_set(session):
    """The Import preview shows category_label: the category the line will get, not the bank's."""
    parent = Category(name="Assurances", kind="depense")
    session.add(parent)
    session.commit()
    session.refresh(parent)
    child = Category(name="Habitation", kind="depense", parent_id=parent.id)
    session.add(child)
    session.commit()
    session.refresh(child)
    session.add(Rule(field="payee", match_type="contient", pattern="AXA", category_id=child.id))
    session.commit()

    line = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF_WITH_CATEGORY)["lines"][0]

    assert line["category_label"] == "Assurances > Habitation"
    assert line["category_path"] is None


def test_preview_line_names_the_target_of_a_transfer_rule(session):
    _transfer_rule_setup(session)

    line = bank_import.analyze_bank_import(session, 1, "courant.qif", STATEMENT_LIVRET)["lines"][0]

    assert line["category_label"] == "Virement : Livret"


def test_preview_line_without_category_has_no_label(session):
    line = bank_import.analyze_bank_import(session, 1, "releve.qif", SAMPLE_BANK_QIF)["lines"][0]
    assert line["category_label"] is None


def test_ofx_memo_reaches_the_preview_and_the_operation(session):
    with_memo = SAMPLE_OFX.replace(b"<NAME>VIR M.OU MME EXEMPLE ABONNEMENT\r\n",
                                   b"<NAME>VIR M.OU MME EXEMPLE ABONNEMENT\r\n<MEMO>Loyer janvier\r\n")
    analyzed = bank_import.analyze_bank_import(session, 1, "comptes.ofx", with_memo)
    assert analyzed["lines"][0]["memo"] == "Loyer janvier"
    assert analyzed["lines"][0]["payee"] == "VIR M.OU MME EXEMPLE ABONNEMENT"

    bank_import.commit_bank_import(session, analyzed["token"])
    transaction = session.exec(select(Transaction).where(Transaction.account_id == 1)).one()
    assert transaction.memo == "Loyer janvier"


def test_ofx_without_memo_keeps_an_empty_memo(session):
    analyzed = bank_import.analyze_bank_import(session, 1, "comptes.ofx", SAMPLE_OFX)
    assert analyzed["lines"][0]["memo"] is None
    bank_import.commit_bank_import(session, analyzed["token"])
    assert session.exec(select(Transaction).where(Transaction.account_id == 1)).one().memo is None
