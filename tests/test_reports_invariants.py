"""Figures that must agree with each other, checked on one seeded random set of operations.

Every amount of a pivot report must equal the operations its drill-down lists, the rows must add
up to their section, and the Sankey and the month status must give the same totals. The data mixes
splits, transfers, uncategorized lines, refunds, a closed and a tracked account.
"""

import random
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, Person, Transaction, TransactionSplit
from backend.schemas import PivotParams
from backend.services.month_status import month_status
from backend.services.pivot import pivot_cell, run_pivot
from backend.services.sankey import run_sankey

TODAY = date(2025, 3, 31)


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory):
    path: Path = tmp_path_factory.mktemp("invariants") / "test.db"
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        _fill(db_session, random.Random(7))
        yield db_session


def _fill(session: Session, rng: random.Random) -> None:
    """About 250 operations over 2024 and early 2025."""
    person = Person(name="Alice")
    session.add(person)
    session.commit()
    accounts = [
        Account(name=name, type="courant", opening_date=date(2023, 1, 1), availability=availability,
                person_id=owner, is_closed=closed, tracked_separately=tracked)
        for name, availability, owner, closed, tracked in (
            ("Courant", "daily", person.id, False, False),
            ("Livret", "immediate", None, False, False),
            ("Ancien", None, person.id, True, False),
            ("Commun", "daily", None, False, True),
        )
    ]
    session.add_all(accounts)
    categories = []
    for name, kind, group in (
        ("Salaire", "revenu", None), ("Maison", "depense", "Logement"), ("Courses", "depense", None),
        ("Loisirs", "depense", None), ("Prêts", "transfert", None),
    ):
        root = Category(name=name, kind=kind, report_group=group)
        session.add(root)
        session.commit()
        child = Category(name=f"{name} détail", kind=kind, parent_id=root.id)
        session.add(child)
        session.commit()
        categories += [root, child]
    for _ in range(250):
        account = rng.choice(accounts)
        day = date(2024, 1, 1) + timedelta(days=rng.randrange(450))
        amount = round(rng.uniform(-200, 60), 2)
        if rng.random() < 0.1:
            other = rng.choice([a for a in accounts if a is not account])
            session.add(Transaction(account_id=account.id, date=day, amount=-abs(amount), raw_payee="VIR",
                                    payee="VIR", is_transfer=True, transfer_target_account_id=other.id))
            continue
        category = rng.choice([*categories, None, None])
        if category is not None and category.kind == "revenu":
            amount = round(rng.uniform(-20, 2000), 2)
        payee = f"Tiers {rng.randrange(30)}"
        split = rng.random() < 0.1
        transaction = Transaction(account_id=account.id, date=day, amount=amount, raw_payee=payee, payee=payee,
                                  category_id=None if split or category is None else category.id, is_split=split)
        session.add(transaction)
        if split:
            session.commit()
            first = round(amount * rng.random(), 2)
            for part in (first, round(amount - first, 2)):
                chosen = rng.choice([*categories, None])
                session.add(TransactionSplit(transaction_id=transaction.id, amount=part,
                                             category_id=chosen.id if chosen else None))
    session.commit()


@pytest.mark.parametrize(
    "params",
    [
        PivotParams(period="all", compare="previous_year"),
        PivotParams(period="all", columns="quarter", small_threshold_pct=30, compare="previous_period"),
        PivotParams(period="all", rows="payee", columns="account"),
        PivotParams(period="all", rows="report_group", columns="person", exclude_transfers=False),
        PivotParams(period="custom", date_from=date(2024, 2, 1), date_to=date(2024, 2, 29), rows="subcategory"),
    ],
    ids=["tree", "small", "payee", "transfers", "february"],
)
def test_every_pivot_amount_is_the_sum_of_its_drill_down(session: Session, params: PivotParams):
    result = run_pivot(session, params, today=TODAY)
    columns = [column["key"] for column in result["columns"]]

    for section in result["sections"]:
        roots = [row for row in section["rows"] if row["level"] == 0]
        assert sum(row["total"] for row in roots) == pytest.approx(section["total"], abs=0.005)
        for row in [*section["rows"], {"key": None, "total": section["total"], "values": section["column_totals"]}]:
            assert sum(row["values"].values()) == pytest.approx(row["total"], abs=0.005)
            for column in [None, *columns]:
                cell = pivot_cell(session, params, row["key"], column, today=TODAY, section=section["key"])
                wanted = row["total"] if column is None else row["values"][column]
                assert section["sign"] * cell["total"] == pytest.approx(wanted, abs=0.005), (row["key"], column)
    by_key = {section["key"]: section["total"] for section in result["sections"]}
    assert by_key.get("income", 0) - by_key.get("expense", 0) == pytest.approx(result["grand_total"], abs=0.005)


@pytest.mark.parametrize("direction", ["expense", "income"])
def test_sankey_total_and_omitted_rows_give_the_pivot_section(session: Session, direction: str):
    params = PivotParams(period="all", small_threshold_pct=5)
    sankey = run_sankey(session, params, direction, today=TODAY)
    pivot = run_pivot(session, params, today=TODAY)

    hub = next(node["total"] for node in sankey["nodes"] if node["key"] == "total")
    wanted = next(section["total"] for section in pivot["sections"] if section["key"] == direction)
    assert hub + sum(item["amount"] for item in sankey["omitted"]) == pytest.approx(wanted, abs=0.005)


@pytest.mark.parametrize("month", ["2024-02", "2024-12"])
def test_month_status_gives_the_figures_of_the_report_of_the_own_accounts(session: Session, month: str):
    status = month_status(session, month, today=TODAY)
    year, number = (int(part) for part in month.split("-"))
    start = date(year, number, 1)
    end = date(year + number // 12, number % 12 + 1, 1) - timedelta(days=1)
    own = [account.id for account in session.exec(select(Account).where(Account.tracked_separately.is_(False)))]
    params = PivotParams(period="custom", date_from=start, date_to=end, account_ids=own,
                         columns="none", rows="category", small_threshold_pct=0)
    sections = {section["key"]: section for section in run_pivot(session, params)["sections"]}

    assert status["income"] == pytest.approx(sections["income"]["total"], abs=0.005)
    assert status["expenses"] == pytest.approx(sections["expense"]["total"], abs=0.005)
    spent = {row["label"]: -row["total"] for row in sections["expense"]["rows"]}
    for top in status["top_expense_categories"]:
        assert top["total"] == pytest.approx(spent[top["label"]], abs=0.005)
