"""Tests for the Microsoft Money extract importer (backend/services/mny_import.py)."""

import getpass
import json
from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend import database
from backend.models import Account, Category, ImportBatch, PayeeMemory, Transaction, TransactionSplit
from backend.security import keys, sqlcipher
from backend.services import mny_import
from scripts import import_mny
from tests.security_helpers import TEST_KEY

NO_DATE = "+10000-02-28T00:00"


def _trn(htrn, hacct, amt, dt="2024-01-05T00:00", **extra):
    row = {"htrn": htrn, "hacct": hacct, "amt": amt, "dt": dt, "frq": -1, "grftt": 0, "cs": 0}
    row.update(extra)
    return row


def _tables():
    """A tiny Money extract: two accounts, a categorized expense, a split, a transfer, a bill template."""
    return {
        "ACCT": [
            {"hacct": 1, "at": 0, "szFull": "Banque - Compte Courant", "amtOpen": 100.0, "dtOpen": NO_DATE},
            {"hacct": 2, "at": 0, "szFull": "Banque - Livret", "amtOpen": 0.0, "dtOpen": "2020-01-01T00:00", "fClosed": True},
        ],
        "CAT": [
            {"hcat": 10, "nLevel": 0, "szFull": "REVENUS"},
            {"hcat": 11, "nLevel": 0, "szFull": "DÉPENSES"},
            {"hcat": 20, "nLevel": 1, "hcatParent": 11, "szFull": "Alimentation"},
            {"hcat": 21, "nLevel": 2, "hcatParent": 20, "szFull": "Restaurant"},
            {"hcat": 22, "nLevel": 1, "hcatParent": 10, "szFull": "Salaire"},
        ],
        "PAY": [{"hpay": 5, "szFull": "Le Bistrot"}, {"hpay": 6, "szFull": "Employeur"}],
        "TRN": [
            _trn(100, 1, -30.0, hcat=21, lHpay=5, cs=2, mMemo="midi"),
            _trn(101, 1, 2000.0, hcat=22, lHpay=6, cs=1),
            _trn(102, 1, -50.0, grftt=32, lHpay=5),
            _trn(103, 1, -20.0, grftt=64, hcat=21, lHpay=5, mMemo="_"),
            _trn(104, 1, -30.0, grftt=64, hcat=22, lHpay=5),
            _trn(105, 1, -500.0, hacctLink=2, grftt=6, dt="2024-02-01T00:00"),
            _trn(106, 2, 500.0, hacctLink=1, grftt=2, dt="2024-02-01T00:00"),
            _trn(107, 1, -7.0, hcat=11),
            _trn(108, None, -99.0, frq=3),
            _trn(109, 1, -99.0, frq=0, hcat=21),
        ],
        "TRN_SPLIT": [
            {"htrn": 104, "htrnParent": 102, "iSplit": 1},
            {"htrn": 103, "htrnParent": 102, "iSplit": 0},
        ],
        "TRN_XFER": [{"htrnFrom": 105, "htrnLink": 106}],
    }


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_import_summary_counts(session):
    summary = mny_import.import_money_extract(session, _tables())
    portfolio = summary.pop("portfolio")
    assert portfolio["status"] == "none" and portfolio["checks"] == []
    assert summary.pop("rows") == {
        "read": 10, "imported": 6, "merged": 2, "set_aside": 2,
        "reasons": [{"reason": mny_import.TEMPLATE_REASON, "count": 2}],
    }
    assert summary == {
        "accounts": 2, "categories": 3, "transactions": 6, "splits": 2,
        "transfers_linked": 1, "uncategorized": 1, "skipped": 0,
    }


def test_accounts_types_dates_and_institution(session):
    mny_import.import_money_extract(session, _tables())
    current, savings = session.exec(select(Account).order_by(Account.sort_order)).all()
    assert (current.type, current.availability, current.institution) == ("courant", "daily", "Banque")
    assert current.opening_balance == 100.0
    assert current.opening_date == date(2024, 1, 5)  # no Money date: first transaction
    assert (savings.type, savings.availability, savings.is_closed) == ("epargne", "immediate", True)
    assert savings.opening_date == date(2020, 1, 1)
    batches = session.exec(select(ImportBatch)).all()
    assert {b.format for b in batches} == {"MNY"} and len(batches) == 2


def test_category_tree_and_kinds(session):
    mny_import.import_money_extract(session, _tables())
    categories = {c.name: c for c in session.exec(select(Category)).all()}
    assert set(categories) == {"Alimentation", "Restaurant", "Salaire"}
    assert categories["Restaurant"].parent_id == categories["Alimentation"].id
    assert categories["Alimentation"].kind == "depense"
    assert categories["Salaire"].kind == "revenu"


def test_transactions_skip_templates_and_split_children(session):
    mny_import.import_money_extract(session, _tables())
    ids = {t.external_id for t in session.exec(select(Transaction)).all()}
    assert ids == {"mny:100", "mny:101", "mny:102", "mny:105", "mny:106", "mny:107"}


def test_categorized_transaction_fields(session):
    mny_import.import_money_extract(session, _tables())
    lunch = session.exec(select(Transaction).where(Transaction.external_id == "mny:100")).one()
    restaurant = session.exec(select(Category).where(Category.name == "Restaurant")).one()
    assert (lunch.payee, lunch.memo, lunch.category_id, lunch.category_source) == ("Le Bistrot", "midi", restaurant.id, "import")
    assert lunch.cleared_status == "reconciled"
    salary = session.exec(select(Transaction).where(Transaction.external_id == "mny:101")).one()
    assert salary.cleared_status == "cleared"
    root_only = session.exec(select(Transaction).where(Transaction.external_id == "mny:107")).one()
    assert root_only.category_id is None


def test_split_parent_and_lines(session):
    mny_import.import_money_extract(session, _tables())
    parent = session.exec(select(Transaction).where(Transaction.external_id == "mny:102")).one()
    assert parent.is_split and parent.category_id is None and parent.amount == -50.0
    lines = session.exec(select(TransactionSplit).where(TransactionSplit.transaction_id == parent.id)).all()
    assert sorted((line.amount, line.memo) for line in lines) == [(-30.0, None), (-20.0, None)]


def test_transfer_pair_is_linked(session):
    mny_import.import_money_extract(session, _tables())
    out = session.exec(select(Transaction).where(Transaction.external_id == "mny:105")).one()
    back = session.exec(select(Transaction).where(Transaction.external_id == "mny:106")).one()
    assert out.linked_transaction_id == back.id and back.linked_transaction_id == out.id
    assert out.is_transfer and back.is_transfer
    assert (out.transfer_target_name, back.transfer_target_name) == ("Banque - Livret", "Banque - Compte Courant")
    assert out.category_id is None


def test_payee_memory_counts_single_category_only(session):
    mny_import.import_money_extract(session, _tables())
    memory = session.exec(select(PayeeMemory)).all()
    assert sorted((m.normalized_payee, m.hit_count) for m in memory) == [("EMPLOYEUR", 1), ("LE BISTROT", 1)]


def test_account_kind_from_name():
    assert mny_import.account_kind({"szFull": "Fortuneo - PEA", "at": 0}) == ("pea", "invested")
    assert mny_import.account_kind({"szFull": "Compte d'épargne Bloqué", "at": 0}) == ("epargne_bloquee", "locked")
    assert mny_import.account_kind({"szFull": "Visa Premier", "at": 1}) == ("carte", "daily")
    assert mny_import.account_kind({"szFull": "CIC - Compte courant", "at": 0}) == ("courant", "daily")


@pytest.mark.parametrize("name", ["Prêt CT", "Pret CT voiture", "Crédit AV", "Emprunt CT"])
def test_loan_with_initials_is_not_an_investment(name):
    """C-150: CT (court terme) and AV in a loan name do not make it a securities account."""
    assert mny_import.account_kind({"szFull": name, "at": 0}) == ("courant", "daily")


def test_initials_and_full_names_still_mean_investment():
    assert mny_import.account_kind({"szFull": "Boursorama CT", "at": 0}) == ("titres", "invested")
    assert mny_import.account_kind({"szFull": "AV Linxea", "at": 0}) == ("assurance_vie", "invested")
    assert mny_import.account_kind({"szFull": "Prêt CT", "at": 5}) == ("titres", "invested")


def test_parse_money_date_sentinel():
    assert mny_import.parse_money_date(NO_DATE) is None
    assert mny_import.parse_money_date(None) is None
    assert mny_import.parse_money_date("2024-03-04T00:00") == date(2024, 3, 4)


def test_read_extract_drops_rows_without_id(tmp_path):
    (tmp_path / "TRN.jsonl").write_text(json.dumps(_trn(1, 1, -1.0)) + "\n" + json.dumps({"fPrint": False}) + "\n", encoding="utf-8")
    (tmp_path / "ACCT.jsonl").write_text(json.dumps({"hacct": 1}) + "\n", encoding="utf-8")
    tables = mny_import.read_extract(tmp_path)
    assert [row["htrn"] for row in tables["TRN"]] == [1]
    assert tables["ACCT"] == [{"hacct": 1}]


def test_rebuild_backs_up_and_replaces_database(tmp_path):
    tables = _tables()
    db_path = tmp_path / "data" / "newmoney.db"
    backups = tmp_path / "backups"
    first = import_mny.rebuild(tables, db_path, backups, TEST_KEY)
    assert not backups.exists()  # nothing to back up the first time
    second = import_mny.rebuild(tables, db_path, backups, TEST_KEY)
    assert len(list(backups.glob("*.db"))) == 1
    assert first["transactions"] == second["transactions"] == 6  # replaced, not appended
    balances = {name: balance for name, balance, _ in second["balances"]}
    assert balances == {"Banque - Compte Courant": 100 - 30 + 2000 - 50 - 500 - 7, "Banque - Livret": 500.0}


FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
PASSWORD = "un mot de passe de test"


def _write_extract(tmp_path):
    extract = tmp_path / "extract"
    extract.mkdir()
    for name, rows in _tables().items():
        (extract / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return extract


def _main_with(monkeypatch, tmp_path, extract, password=PASSWORD):
    """Run import_mny.main() on tmp_path/data/newmoney.db with getpass answering password."""
    monkeypatch.setattr(database, "BACKUPS_DIR", tmp_path / "backups")
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": password)
    db_path = tmp_path / "data" / "newmoney.db"
    monkeypatch.setattr("sys.argv", ["import_mny.py", str(extract), "--reset", "--db", str(db_path)])
    return db_path, import_mny.main()


def test_main_refuses_without_key_file(monkeypatch, tmp_path, capsys):
    (tmp_path / "data").mkdir()
    extract = _write_extract(tmp_path)
    db_path, code = _main_with(monkeypatch, tmp_path, extract)
    assert code == 1
    assert "Lancez d'abord NovaCompte pour créer votre mot de passe" in capsys.readouterr().err
    assert not db_path.exists()


def test_main_asks_password_and_builds_encrypted_database(monkeypatch, tmp_path, capsys):
    (tmp_path / "data").mkdir()
    keys.write_keyfile(keys.keyfile_path(tmp_path / "data"), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)
    extract = _write_extract(tmp_path)
    db_path, code = _main_with(monkeypatch, tmp_path, extract)
    assert code == 0
    assert "Soldes" in capsys.readouterr().out
    assert not sqlcipher.is_plaintext_sqlite(db_path)
    conn = sqlcipher.connect(db_path, TEST_KEY)
    try:
        assert conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 6
    finally:
        conn.close()


def test_main_wrong_password_leaves_database_untouched(monkeypatch, tmp_path, capsys):
    (tmp_path / "data").mkdir()
    keys.write_keyfile(keys.keyfile_path(tmp_path / "data"), TEST_KEY, PASSWORD, kdf_params=FAST_KDF)
    extract = _write_extract(tmp_path)
    db_path, code = _main_with(monkeypatch, tmp_path, extract, password="un autre mot de passe")
    assert code == 1
    assert "Mot de passe incorrect" in capsys.readouterr().err
    assert not db_path.exists()


def test_main_refuses_while_no_data_folder_is_chosen(monkeypatch, tmp_path, capsys):
    """Before the first launch chose the data folder, the script stops with a French message."""
    for name in ("DATA_ROOT", "DATA_DIR", "BACKUPS_DIR", "IMPORTS_DIR", "LOGS_DIR", "DB_PATH"):
        monkeypatch.setattr(database, name, None)
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": pytest.fail("no password may be asked"))
    extract = _write_extract(tmp_path)
    monkeypatch.setattr("sys.argv", ["import_mny.py", str(extract), "--reset"])
    assert import_mny.main() == 1
    assert "Aucun dossier de données n'est choisi" in capsys.readouterr().err
