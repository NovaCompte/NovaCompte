"""Applying and counting rules in bulk gives the results of the line by line code (C-279, I-037)."""

import random
from datetime import date, timedelta

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, PayeeMemory, Rule, Transaction
from backend.routers.rules import apply_rules_to_uncategorized
from backend.services import rules_service, suggestions_service
from backend.services.categorizer import (
    MatchInput,
    applicable_rules,
    categorize_with_source,
    closed_account_ids,
    get_thresholds,
    load_active_rules,
    rule_matches,
)
from backend.services.classifier import get_model
from backend.services.errors import ServiceError
from backend.services.payee_normalize import normalize_payee
from backend.services.transfer_matcher import assign_transfer
from backend.services.uncategorized import uncategorized_conditions

PAYEES = ["CARREFOUR", "AMAZON", "EDF", "FREE MOBILE", "VIR LIVRET", "VIR PEL", "PHARMACIE", "LOYER"]


def _generate(engine, seed: int, history: int = 250, uncategorized: int = 150) -> None:
    """Accounts, categories, rules (some to transfers), payee memory, history and lines to categorize."""
    rng = random.Random(seed)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        accounts = [Account(name=f"Compte {i}", type="courant", opening_date=date(2020, 1, 1), is_closed=i == 3)
                    for i in range(4)]
        categories = [Category(name=f"Cat {i}", kind="depense") for i in range(6)]
        session.add_all(accounts + categories)
        session.commit()
        account_ids = [a.id for a in accounts]
        category_ids = [c.id for c in categories]

        def operation(categorized: bool) -> Transaction:
            payee = rng.choice(PAYEES)
            label = f"{payee} {rng.choice(['PARIS', 'LYON'])}"
            values = {}
            if categorized:
                # Noisy history: the classifier is sure of some payees and only proposes for others.
                usual = category_ids[PAYEES.index(payee) % 6]
                noisy = payee in ("LOYER", "PHARMACIE") and rng.random() < 0.3
                values = {"category_id": rng.choice(category_ids) if noisy else usual,
                          "category_source": rng.choice(["manual", "import", "classifier", None]),
                          "is_transfer": False}
                if payee == "VIR PEL":
                    values = {"is_transfer": rng.random() < 0.6}
            return Transaction(
                account_id=rng.choice(account_ids), date=date(2026, 1, 1) + timedelta(days=rng.randrange(40)),
                amount=rng.choice([-1, -1, 1]) * rng.choice([10.0, 50.0, 100.0]), raw_payee=label.lower(),
                payee=label, normalized_payee=None if rng.random() < 0.15 else normalize_payee(label), **values)

        session.add_all([operation(True) for _ in range(history)])
        session.add_all([operation(False) for _ in range(uncategorized)])
        for payee in ["CARREFOUR PARIS", "EDF LYON"]:
            for category_id in category_ids[:2]:
                session.add(PayeeMemory(normalized_payee=normalize_payee(payee), category_id=category_id,
                                        hit_count=rng.randint(1, 3)))
        for number, (pattern, target) in enumerate([
            ("amazon paris", {"category_id": category_ids[1]}),
            ("vir livret paris", {"transfer_account_id": account_ids[1]}),
            ("vir livret", {"transfer_account_id": account_ids[2]}),
            ("free", {"category_id": category_ids[3]}),
        ]):
            session.add(Rule(field="raw_payee", match_type="contient", pattern=pattern, priority=4 - number, **target))
        session.commit()


def _line_by_line(session: Session) -> None:
    """/rules/apply as it was: every line queries the database and every transfer commits."""
    rows = session.exec(select(Transaction).where(*uncategorized_conditions())).all()
    rules, closed = load_active_rules(session), closed_account_ids(session)
    model, thresholds = get_model(session), get_thresholds(session)
    pending = suggestions_service.pending_ids(session)
    to_suggest = []
    for row in rows:
        if row.is_transfer:
            continue
        payee = row.normalized_payee or normalize_payee(row.payee)
        item = MatchInput(row.account_id, payee, row.raw_payee, row.memo, row.amount)
        result = categorize_with_source(
            session, item, rules=applicable_rules(rules, row.account_id, closed), model=model, thresholds=thresholds)
        if result.transfer_account_id is not None:
            try:
                assign_transfer(session, row.id, result.transfer_account_id)
            except ServiceError:
                continue
        elif result.category_id is not None:
            row.category_id, row.category_source, row.normalized_payee = result.category_id, result.source, payee
            session.add(row)
            suggestions_service.discard_pending(session, row.id)
        elif result.suggested_category_id is not None and row.id not in pending:
            to_suggest.append(suggestions_service.classifier_item(
                row.id, result.suggested_category_id, result.suggested_confidence))
    session.commit()
    if to_suggest:
        suggestions_service.propose(session, to_suggest, source="classifier")


def _dump(session: Session) -> tuple:
    """Everything a run may change."""
    operations = [
        (t.id, t.category_id, t.category_source, t.is_transfer, t.linked_transaction_id,
         t.transfer_target_account_id, t.normalized_payee)
        for t in session.exec(select(Transaction).order_by(Transaction.id)).all()
    ]
    proposals = sorted((s["transaction_id"], s["category_id"], s["reason"]) for s in suggestions_service.list_pending(session))
    return operations, proposals


def _engine(tmp_path, name: str, seed: int):
    engine = create_engine(f"sqlite:///{tmp_path / name}")
    _generate(engine, seed)
    return engine


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_apply_gives_the_line_by_line_result(tmp_path, seed):
    reference, bulk = _engine(tmp_path, "reference.db", seed), _engine(tmp_path, "bulk.db", seed)
    with Session(reference) as session:
        _line_by_line(session)
        expected = _dump(session)
    with Session(bulk) as session:
        result = apply_rules_to_uncategorized(session)
    with Session(bulk) as session:
        assert _dump(session) == expected
    linked = sum(1 for operation in expected[0] if operation[4] is not None)
    assert result["updated"] > 30 and linked > 0 and expected[1]


def test_match_counts_are_those_of_each_rule_tested_on_each_operation(tmp_path):
    engine = _engine(tmp_path, "counts.db", 4)
    with Session(engine) as session:
        rules = rules_service.list_rules(session)
        items = [item for _, item in rules_service._eligible(session)]
        expected = {
            rule.id: sum(rule.transfer_account_id != item.account_id and rule_matches(rule, item) for item in items)
            for rule in rules
        }
        assert rules_service.rule_match_counts(session) == expected
        assert any(expected.values())


def _selects(engine, call) -> int:
    """Number of SELECT statements sent while call runs."""
    seen = []

    def count(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT"):
            seen.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    with Session(engine) as session:
        call(session)
    event.remove(engine, "before_cursor_execute", count)
    return len(seen)


def test_apply_does_not_query_once_per_line(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'plain.db'}")
    _generate(engine, 5, history=100, uncategorized=300)
    with Session(engine) as session:
        for rule in session.exec(select(Rule)).all():
            if rule.transfer_account_id is not None:
                session.delete(rule)
        session.commit()
    assert _selects(engine, apply_rules_to_uncategorized) < 25


def test_a_failure_in_the_middle_of_a_run_leaves_nothing_half_done(tmp_path, monkeypatch):
    """I-037 (5): one commit for the whole run."""
    from backend.routers import rules as router

    engine = _engine(tmp_path, "failure.db", 1)
    with Session(engine) as session:
        before = _dump(session)
    calls = []

    def fail_on_the_third(*args, **kwargs):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("disk full")
        return assign_transfer(*args, **kwargs)

    monkeypatch.setattr(router, "assign_transfer", fail_on_the_third)
    with Session(engine) as session, pytest.raises(RuntimeError):
        router.apply_rules_to_uncategorized(session)
    with Session(engine) as session:
        assert _dump(session) == before
