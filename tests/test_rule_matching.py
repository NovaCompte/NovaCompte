import json
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, Rule
from backend.services import categorizer
from backend.services.categorizer import (
    MatchInput,
    apply_rules,
    first_matching_rule,
    load_active_rules,
    rule_matches,
)


@pytest.fixture
def session(tmp_path: Path) -> Session:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def account_id(session: Session) -> int:
    account = Account(
        name="Compte", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


@pytest.fixture
def other_account_id(session: Session) -> int:
    account = Account(
        name="Autre", type="courant", opening_balance=0.0, opening_date=date(2024, 1, 1)
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


@pytest.fixture
def cats(session: Session) -> dict[str, int]:
    ids = {}
    for name in ("Recharge", "Entretien", "Autre", "Global"):
        category = Category(name=name, kind="depense")
        session.add(category)
        session.commit()
        session.refresh(category)
        ids[name] = category.id
    return ids


def _item(account_id=1, payee="TESLA", raw="TESLA FR 12/03", memo=None, amount=None):
    return MatchInput(
        account_id=account_id,
        normalized_payee=payee,
        raw_payee=raw,
        memo=memo,
        amount=amount,
    )


def _add(session: Session, **values) -> Rule:
    rule = Rule(**values)
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


def _extra(*conditions: tuple[str, str, str]) -> str:
    return json.dumps(
        [{"field": f, "match_type": m, "pattern": p} for f, m, p in conditions]
    )


def test_tesla_payee_and_memo_conditions(session, account_id, cats):
    _add(
        session,
        field="payee",
        match_type="contient",
        pattern="TESLA",
        category_id=cats["Recharge"],
        extra_conditions=_extra(("memo", "contient", "ABONNEMENT")),
    )
    rules = load_active_rules(session)
    assert first_matching_rule(
        rules, _item(account_id, memo="ABONNEMENT PREMIUM")
    ) is not None
    assert first_matching_rule(rules, _item(account_id, memo="SUPERCHARGER")) is None


def test_more_conditions_wins_at_same_priority(session, account_id, cats):
    # The less specific rule has the lower id, so only the condition count
    # (not id order) can make the second one win.
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"],
    )
    specific = _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Entretien"],
        extra_conditions=_extra(("memo", "contient", "ABONNEMENT")),
    )
    result = apply_rules(session, account_id, "TESLA", "ABONNEMENT PREMIUM")
    assert result == specific.category_id == cats["Entretien"]
    # Without the memo, only the generic rule applies.
    assert apply_rules(session, account_id, "TESLA", "SUPERCHARGER") == cats["Recharge"]


def test_account_rule_beats_higher_priority_global(session, account_id, cats):
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Global"], priority=100,
    )
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"], priority=0, scope_account_id=account_id,
    )
    assert apply_rules(session, account_id, "TESLA", None) == cats["Recharge"]


def test_account_scope_other_account_not_applied(session, account_id, other_account_id, cats):
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"], scope_account_id=other_account_id,
    )
    assert apply_rules(session, account_id, "TESLA", None) is None
    assert apply_rules(session, other_account_id, "TESLA", None) == cats["Recharge"]


def test_commence_match_type(session, account_id, cats):
    rule = Rule(
        field="payee", match_type="commence", pattern="tes", category_id=cats["Recharge"]
    )
    assert rule_matches(rule, _item(account_id, payee="TESLA SUPERCHARGER"))
    assert not rule_matches(rule, _item(account_id, payee="MY TESLA"))


def test_raw_payee_field(cats):
    rule = Rule(
        field="raw_payee", match_type="contient", pattern="FR 12", category_id=cats["Recharge"]
    )
    assert rule_matches(rule, _item(raw="TESLA FR 12/03"))
    assert not rule_matches(rule, _item(raw=None))
    assert not rule_matches(rule, _item(raw="OTHER"))


def test_direction_and_amount_bounds(cats):
    expense = Rule(
        field="payee", match_type="contient", pattern="TESLA", category_id=cats["Recharge"],
        direction="expense", amount_min=10.0, amount_max=50.0,
    )
    assert rule_matches(expense, _item(amount=-10.0))
    assert rule_matches(expense, _item(amount=-50.0))
    assert rule_matches(expense, _item(amount=-25.5))
    assert not rule_matches(expense, _item(amount=-9.99))
    assert not rule_matches(expense, _item(amount=-50.01))
    assert not rule_matches(expense, _item(amount=25.0))
    assert not rule_matches(expense, _item(amount=0.0))

    income = Rule(
        field="payee", match_type="contient", pattern="TESLA", category_id=cats["Recharge"],
        direction="income",
    )
    assert rule_matches(income, _item(amount=0.01))
    assert not rule_matches(income, _item(amount=-0.01))

    # direction "any" bounds apply to the absolute amount, either sign.
    either = Rule(
        field="payee", match_type="contient", pattern="TESLA", category_id=cats["Recharge"],
        amount_min=10.0,
    )
    assert rule_matches(either, _item(amount=-12.0))
    assert rule_matches(either, _item(amount=12.0))
    assert not rule_matches(either, _item(amount=5.0))


def test_amount_constraint_without_amount_no_match(cats):
    for kwargs in (
        {"direction": "expense"},
        {"direction": "income"},
        {"amount_min": 1.0},
        {"amount_max": 100.0},
    ):
        rule = Rule(
            field="payee", match_type="contient", pattern="TESLA",
            category_id=cats["Recharge"], **kwargs,
        )
        assert not rule_matches(rule, _item(amount=None))
    unconstrained = Rule(
        field="payee", match_type="contient", pattern="TESLA", category_id=cats["Recharge"]
    )
    assert rule_matches(unconstrained, _item(amount=None))


def test_memo_condition_without_memo_no_match(cats):
    rule = Rule(
        field="payee", match_type="contient", pattern="TESLA", category_id=cats["Recharge"],
        extra_conditions=_extra(("memo", "contient", "ABO")),
    )
    assert not rule_matches(rule, _item(memo=None))
    assert not rule_matches(rule, _item(memo=""))
    assert rule_matches(rule, _item(memo="abo premium"))


def test_invalid_regex_in_db_no_match(session, account_id, cats):
    _add(
        session, field="payee", match_type="regex", pattern="(",
        category_id=cats["Recharge"],
    )
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Entretien"], priority=-1,
        extra_conditions=_extra(("memo", "regex", "[")),
    )
    assert apply_rules(session, account_id, "TESLA", "ABO") is None


def test_proposed_and_disabled_rules_ignored(session, account_id, cats):
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"], status="proposed", enabled=False,
    )
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"], status="disabled", enabled=False,
    )
    # enabled=False with the default status ("active") is still inactive.
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"], enabled=False,
    )
    # status != active with enabled True is inactive too.
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"], status="proposed", enabled=True,
    )
    assert load_active_rules(session) == []
    assert apply_rules(session, account_id, "TESLA", None) is None


def test_apply_rules_legacy_signature_still_works(session, account_id, cats):
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"],
    )
    assert apply_rules(session, account_id, "TESLA", None) == cats["Recharge"]
    assert apply_rules(session, account_id, "TESLA", "x", amount=-5.0, raw_payee="T") == cats[
        "Recharge"
    ]


def test_blank_pattern_never_matches(cats):
    blank_main = Rule(
        field="payee", match_type="contient", pattern="   ", category_id=cats["Recharge"]
    )
    assert not rule_matches(blank_main, _item())
    blank_extra = Rule(
        field="payee", match_type="contient", pattern="TESLA", category_id=cats["Recharge"],
        extra_conditions=_extra(("memo", "contient", " ")),
    )
    assert not rule_matches(blank_extra, _item(memo="anything"))
    blank_exact = Rule(
        field="payee", match_type="exact", pattern="", category_id=cats["Recharge"]
    )
    assert not rule_matches(blank_exact, _item(payee=""))


def test_malformed_extra_conditions_json_no_match(cats):
    for raw in ("not json", "{}", '["x"]', '[{"field": "memo"}]', "null"):
        rule = Rule(
            field="payee", match_type="contient", pattern="TESLA",
            category_id=cats["Recharge"], extra_conditions=raw,
        )
        assert not rule_matches(rule, _item(memo="ABO")), raw


def test_extra_conditions_parsed_once_and_refreshed_on_change(cats, monkeypatch):
    rule = Rule(
        field="payee", match_type="contient", pattern="TESLA", category_id=cats["Recharge"],
        extra_conditions=_extra(("memo", "contient", "ABO")),
    )
    calls = []
    real_loads = json.loads

    def counting_loads(text, *args, **kwargs):
        calls.append(text)
        return real_loads(text, *args, **kwargs)

    monkeypatch.setattr(categorizer.json, "loads", counting_loads)
    for _ in range(5):
        assert rule_matches(rule, _item(memo="ABO"))
    assert len(calls) == 1

    rule.extra_conditions = _extra(("memo", "contient", "ZZZ"))
    assert not rule_matches(rule, _item(memo="ABO"))
    assert len(calls) == 2


def test_tie_breaks_on_id(session, account_id, cats):
    first = _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Recharge"],
    )
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Entretien"],
    )
    rules = load_active_rules(session)
    assert rules[0].id == first.id


DANGEROUS_PATTERNS = [r"^([A-Z ]+)+!", r"(a*)*b", r"(\w+)+$", r"((a)+)+", r"(?:a+){2,}x", r"(a{2,})+"]
SAFE_PATTERNS = [r"^AMAZON", r"TESLA.*ABO", r"(CB|CARTE) \d+", r"[+*]+", r"\(a+\)+", r"(a)+", r"^(?:CB|CARTE)\s\d{2,4}$"]


@pytest.mark.parametrize("pattern", DANGEROUS_PATTERNS)
def test_regex_complexity_flags_nested_quantifiers(pattern):
    assert categorizer.regex_complexity_error(pattern) == "complex"


@pytest.mark.parametrize("pattern", SAFE_PATTERNS)
def test_regex_complexity_accepts_safe_patterns(pattern):
    assert categorizer.regex_complexity_error(pattern) is None


def test_regex_complexity_flags_long_patterns():
    assert categorizer.regex_complexity_error("A" * 200) is None
    assert categorizer.regex_complexity_error("A" * 201) == "too_long"


def test_dangerous_regex_in_db_does_not_match_and_returns_quickly(session, account_id, cats):
    import time

    _add(
        session, field="payee", match_type="regex", pattern=r"^([A-Z ]+)+!",
        category_id=cats["Recharge"],
    )
    _add(
        session, field="payee", match_type="contient", pattern="TESLA",
        category_id=cats["Entretien"], priority=-1,
        extra_conditions=_extra(("memo", "regex", r"(a*)*b")),
    )
    started = time.perf_counter()
    assert apply_rules(session, account_id, "A" * 40 + " PAYEE", "a" * 40) is None
    assert apply_rules(session, account_id, "TESLA", "a" * 40) is None
    assert time.perf_counter() - started < 1.0
