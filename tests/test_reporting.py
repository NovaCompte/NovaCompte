from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Person, Transaction
from backend.schemas import ReportParams
from backend.services import reporting


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _account(session: Session, name: str, person_id=None) -> Account:
    account = Account(name=name, person_id=person_id, type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _person(session: Session, name: str) -> Person:
    person = Person(name=name)
    session.add(person)
    session.commit()
    session.refresh(person)
    return person


def _category(session: Session, name: str, parent_id=None, report_group=None) -> Category:
    category = Category(name=name, kind="depense", parent_id=parent_id, report_group=report_group)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _txn(session: Session, account_id: int, **overrides) -> Transaction:
    defaults = dict(date=date.today(), amount=-10.0, raw_payee="X", payee="X")
    defaults.update(overrides)
    transaction = Transaction(account_id=account_id, **defaults)
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_current_month_period_excludes_transactions_outside_month(session: Session):
    account = _account(session, "Compte")
    today = date.today()
    _txn(session, account.id, date=today, amount=-5.0)
    outside_month = today.replace(day=1) - timedelta(days=1)
    _txn(session, account.id, date=outside_month, amount=-999.0)

    result = reporting.run_report(
        session, ReportParams(period="current_month", group_by="account")
    )

    assert result["total"] == -5.0


def test_previous_month_period_covers_prior_calendar_month_only(session: Session):
    account = _account(session, "Compte")
    today = date.today()
    last_day_prev_month = today.replace(day=1) - timedelta(days=1)
    first_day_prev_month = last_day_prev_month.replace(day=1)
    _txn(session, account.id, date=last_day_prev_month, amount=-20.0)
    _txn(session, account.id, date=first_day_prev_month, amount=-30.0)
    _txn(session, account.id, date=today, amount=-999.0)

    result = reporting.run_report(
        session, ReportParams(period="previous_month", group_by="account")
    )

    assert result["total"] == -50.0


def test_year_period_covers_january_first_to_today(session: Session):
    account = _account(session, "Compte")
    today = date.today()
    _txn(session, account.id, date=today.replace(month=1, day=1), amount=-1.0)
    _txn(session, account.id, date=today, amount=-2.0)
    last_year = today.replace(year=today.year - 1)
    _txn(session, account.id, date=last_year, amount=-999.0)

    result = reporting.run_report(session, ReportParams(period="year", group_by="account"))

    assert result["total"] == -3.0


def test_custom_period_uses_explicit_date_range(session: Session):
    account = _account(session, "Compte")
    _txn(session, account.id, date=date(2024, 3, 10), amount=-7.0)
    _txn(session, account.id, date=date(2024, 4, 1), amount=-999.0)

    result = reporting.run_report(
        session,
        ReportParams(
            period="custom", date_from=date(2024, 3, 1), date_to=date(2024, 3, 31), group_by="account"
        ),
    )

    assert result["total"] == -7.0


def test_exclude_transfers_true_by_default(session: Session):
    account = _account(session, "Compte")
    _txn(session, account.id, amount=-10.0, is_transfer=False)
    _txn(session, account.id, amount=-500.0, is_transfer=True)

    result = reporting.run_report(session, ReportParams(period="year", group_by="account"))

    assert result["total"] == -10.0


def test_exclude_transfers_false_includes_transfer_transactions(session: Session):
    account = _account(session, "Compte")
    _txn(session, account.id, amount=-10.0, is_transfer=False)
    _txn(session, account.id, amount=-500.0, is_transfer=True)

    result = reporting.run_report(
        session, ReportParams(period="year", group_by="account", exclude_transfers=False)
    )

    assert result["total"] == -510.0


def test_scope_account_filters_to_single_account(session: Session):
    account_a = _account(session, "Compte A")
    account_b = _account(session, "Compte B")
    _txn(session, account_a.id, amount=-10.0)
    _txn(session, account_b.id, amount=-999.0)

    result = reporting.run_report(
        session, ReportParams(period="year", scope="account", scope_id=account_a.id, group_by="account")
    )

    assert result["total"] == -10.0


def test_scope_person_filters_to_all_of_that_persons_accounts(session: Session):
    person = _person(session, "Gaspard")
    other_person = _person(session, "Conjointe")
    account_a = _account(session, "Compte A", person_id=person.id)
    account_b = _account(session, "Compte B", person_id=person.id)
    account_c = _account(session, "Compte C", person_id=other_person.id)
    _txn(session, account_a.id, amount=-10.0)
    _txn(session, account_b.id, amount=-20.0)
    _txn(session, account_c.id, amount=-999.0)

    result = reporting.run_report(
        session, ReportParams(period="year", scope="person", scope_id=person.id, group_by="account")
    )

    assert result["total"] == -30.0


def test_group_by_category_uses_root_category_name_for_subcategory_transaction(session: Session):
    account = _account(session, "Compte")
    root = _category(session, "Alimentation")
    sub = _category(session, "Restaurant", parent_id=root.id)
    _txn(session, account.id, amount=-10.0, category_id=sub.id)

    result = reporting.run_report(session, ReportParams(period="year", group_by="category"))

    assert result["rows"] == [{"label": "Alimentation", "total": -10.0, "count": 1}]


def test_group_by_subcategory_uses_parent_gt_child_label(session: Session):
    account = _account(session, "Compte")
    root = _category(session, "Alimentation")
    sub = _category(session, "Restaurant", parent_id=root.id)
    _txn(session, account.id, amount=-10.0, category_id=sub.id)

    result = reporting.run_report(session, ReportParams(period="year", group_by="subcategory"))

    assert result["rows"] == [{"label": "Alimentation > Restaurant", "total": -10.0, "count": 1}]


def test_group_by_report_group_uses_categorys_report_group_field(session: Session):
    account = _account(session, "Compte")
    root = _category(session, "Alimentation")
    sub = _category(session, "Restaurant", parent_id=root.id, report_group="Vie quotidienne")
    _txn(session, account.id, amount=-10.0, category_id=sub.id)

    result = reporting.run_report(session, ReportParams(period="year", group_by="report_group"))

    assert result["rows"] == [{"label": "Vie quotidienne", "total": -10.0, "count": 1}]


def test_transaction_without_category_labeled_non_categorise(session: Session):
    account = _account(session, "Compte")
    _txn(session, account.id, amount=-10.0, category_id=None)

    result = reporting.run_report(session, ReportParams(period="year", group_by="category"))

    assert result["rows"] == [{"label": "(non catégorisé)", "total": -10.0, "count": 1}]


def test_group_by_person_labels_by_account_owner(session: Session):
    person = _person(session, "Gaspard")
    account = _account(session, "Compte", person_id=person.id)
    _txn(session, account.id, amount=-10.0)

    result = reporting.run_report(session, ReportParams(period="year", group_by="person"))

    assert result["rows"] == [{"label": "Gaspard", "total": -10.0, "count": 1}]


def test_group_by_month_sorts_chronologically(session: Session):
    account = _account(session, "Compte")
    _txn(session, account.id, date=date(2024, 3, 15), amount=-10.0)
    _txn(session, account.id, date=date(2024, 1, 15), amount=-20.0)
    _txn(session, account.id, date=date(2024, 2, 15), amount=-30.0)

    result = reporting.run_report(
        session,
        ReportParams(period="custom", date_from=date(2024, 1, 1), date_to=date(2024, 12, 31), group_by="month"),
    )

    assert [row["label"] for row in result["rows"]] == ["2024-01", "2024-02", "2024-03"]
