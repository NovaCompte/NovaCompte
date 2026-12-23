from datetime import date, datetime

from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import (
    Account,
    Category,
    ImportBatch,
    PayeeMemory,
    Person,
    Rule,
    SavedReport,
    Setting,
    Transaction,
    TransactionSplit,
)


def make_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return engine


def test_person_and_account_round_trip():
    engine = make_engine()
    with Session(engine) as session:
        person = Person(name="Gaspard", color="#3366ff", sort_order=0)
        session.add(person)
        session.commit()
        session.refresh(person)

        account = Account(
            name="Compte Courant",
            person_id=person.id,
            type="courant",
            institution="Boursorama",
            currency="EUR",
            opening_balance=100.0,
            opening_date=date(2020, 1, 1),
            is_closed=False,
        )
        session.add(account)
        session.commit()
        session.refresh(account)

        assert account.id is not None
        assert account.person_id == person.id
        assert account.currency == "EUR"


def test_category_two_levels_with_report_group():
    engine = make_engine()
    with Session(engine) as session:
        parent = Category(name="Alimentation", kind="depense", report_group="Alimentation")
        session.add(parent)
        session.commit()
        session.refresh(parent)

        child = Category(
            name="Restaurant",
            parent_id=parent.id,
            kind="depense",
            report_group="Alimentation",
        )
        session.add(child)
        session.commit()
        session.refresh(child)

        assert child.parent_id == parent.id


def test_transaction_with_split_and_transfer_fields():
    engine = make_engine()
    with Session(engine) as session:
        account = Account(name="Compte A", type="courant", currency="EUR",
                           opening_balance=0.0, opening_date=date(2020, 1, 1))
        session.add(account)
        session.commit()
        session.refresh(account)

        category = Category(name="Alimentation", kind="depense")
        session.add(category)
        session.commit()
        session.refresh(category)

        txn = Transaction(
            account_id=account.id,
            date=date(2026, 1, 15),
            amount=-42.5,
            raw_payee="CARTE 15/01 CARREFOUR",
            payee="Carrefour",
            normalized_payee="carrefour",
            memo="courses",
            category_id=category.id,
            is_split=True,
            is_transfer=False,
            cleared_status="cleared",
            external_id="FITID123",
            dedup_hash="abc123",
        )
        session.add(txn)
        session.commit()
        session.refresh(txn)

        split = TransactionSplit(transaction_id=txn.id, category_id=category.id,
                                  amount=-42.5, memo="courses")
        session.add(split)
        session.commit()

        results = session.exec(select(TransactionSplit).where(
            TransactionSplit.transaction_id == txn.id)).all()
        assert len(results) == 1
        assert results[0].amount == -42.5


def test_rule_payee_memory_import_batch_saved_report_setting():
    engine = make_engine()
    with Session(engine) as session:
        category = Category(name="Loisirs", kind="depense")
        session.add(category)
        session.commit()
        session.refresh(category)

        rule = Rule(field="payee", match_type="contient", pattern="NETFLIX",
                     category_id=category.id, priority=10, enabled=True)
        memory = PayeeMemory(normalized_payee="netflix", category_id=category.id,
                              hit_count=3, last_used=datetime(2026, 1, 1))
        batch = ImportBatch(account_id=1, filename="releve.qif", format="QIF",
                             detected_locale="FR", detected_encoding="UTF-8",
                             imported_at=datetime(2026, 1, 1), count_total=10,
                             count_new=8, count_duplicates=2, count_uncategorized=3)
        report = SavedReport(name="Depenses du mois", config_json="{}", is_favorite=True,
                              sort_order=0)
        setting = Setting(key="theme", value="dark")

        session.add_all([rule, memory, batch, report, setting])
        session.commit()

        assert session.exec(select(Rule)).first().pattern == "NETFLIX"
        assert session.exec(select(Setting)).first().key == "theme"
