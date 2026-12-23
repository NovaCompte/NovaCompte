"""Rule regexes never block the server: bounded matching with the same answers as re (C-008)."""

import random
import re
import time

import pytest

from backend.services import safe_regex
from backend.services.categorizer import MatchInput, rule_matches
from backend.models import Rule

# Patterns that double or cube their running time with each character under backtracking.
CATASTROPHIC = [
    (r"(a|a)+$", "a" * 60 + "!"),
    (r"(a|aa)+b", "a" * 80),
    (r"(a?a?)+$", "a" * 60 + "!"),
    (r"(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)"
     r"(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)(?:a|a|a|a)X", "a" * 60),
    (r".*a.*a.*a.*a.*a.*a.*b", "a" * 200),
    (r"a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?a?aaaaaaaaaaaaaaaaaaaaaaaaa", "a" * 24),
    (r"(?=(a|a)+$)a", "a" * 60 + "!"),
]


def _item(payee: str) -> MatchInput:
    return MatchInput(account_id=1, normalized_payee=payee, raw_payee=None, memo=None, amount=-1.0)


def _rule(pattern: str) -> Rule:
    return Rule(field="payee", match_type="regex", pattern=pattern, category_id=1)


@pytest.mark.parametrize("pattern, value", CATASTROPHIC)
def test_a_catastrophic_pattern_is_evaluated_in_bounded_time(pattern, value):
    start = time.perf_counter()
    rule_matches(_rule(pattern), _item(value))
    assert time.perf_counter() - start < 1.0


ORDINARY = [
    r"AMAZON", r"^VIR\s+.*SALAIRE", r"^(?!.*REMBOURSEMENT).*AMAZON", r"(EDF|ENGIE|TOTAL ?ENERGIES)",
    r"\bSNCF\b.*\b(TGV|TER)\b", r"CB \d{2}/\d{2}/\d{2,4} .*", r"PRLV SEPA .{0,40}(FREE|ORANGE|SFR)",
    r"(?i)loyer .* (janvier|f[ée]vrier|mars)$", r"[^A-Z]+FNAC\Z", r"(?<=CARTE )X?LECLERC(?! DRIVE)",
    r"(\w+) \1", r"N[O°]\s*[0-9]+\s*-\s*\S+.*\S+", r"(?:PAYPAL \*)?(NETFLIX|SPOTIFY|DEEZER)(\.COM)?",
]


@pytest.mark.parametrize("pattern", ORDINARY)
def test_an_ordinary_pattern_is_accepted(pattern):
    assert safe_regex.problem(pattern) is None


@pytest.mark.parametrize("pattern", [r"(\w+)\s.*\s.*\1", r"(a|a)(a|a)(a|a)(a|a)(a|a)(b)\6+x+",
                                     r"(?>a|ab)(c|c)*(d|d)*"])
def test_a_pattern_without_a_time_bound_is_reported(pattern):
    assert safe_regex.problem(pattern) == "unsupported"
    assert safe_regex.search(pattern, "aaaa") is False


def test_the_bounded_engine_answers_like_re():
    """Random patterns and values: the simulation must agree with re on every one of them."""
    rng = random.Random(8)
    atoms = ["a", "b", "A", " ", ".", r"\w", r"\d", r"\s", "[ab]", "[^a]", r"\b", r"\B", "^", "$", r"\Z", "é"]

    def build(depth: int) -> str:
        parts = []
        for _ in range(rng.randint(1, 4)):
            choice = rng.random()
            if depth < 2 and choice < 0.25:
                kind = rng.choice(["(", "(?:", "(?=", "(?!", "(?i:", "(?-i:"])
                body = build(depth + 1)
                if rng.random() < 0.5:
                    body += "|" + build(depth + 1)
                piece = f"{kind}{body})"
            else:
                piece = rng.choice(atoms)
            if piece not in (r"\b", r"\B", "^", "$", r"\Z") and not piece.startswith(("(?=", "(?!")):
                if rng.random() < 0.3:
                    piece += rng.choice(["*", "+", "?", "{2}", "{1,3}", "*?", "{2,}"])
            parts.append(piece)
        return "".join(parts)

    compared = 0
    for _ in range(3000):
        pattern = rng.choice(["", "(?m)", "(?s)"]) + build(0)
        try:
            reference = re.compile(pattern, re.IGNORECASE)
        except re.error:
            continue
        program = safe_regex.Program.build(pattern)
        if program is None:
            continue
        for _ in range(8):
            value = "".join(rng.choice("abAB é1\n_") for _ in range(rng.randint(0, 9)))
            assert program.search(value) == (reference.search(value) is not None), (pattern, value)
            compared += 1
    assert compared > 10000


def test_lookbehind_and_ordinary_rules_answer_like_re():
    values = ["CARTE LECLERC", "CARTE XLECLERC DRIVE", "LECLERC", "VIR  MAI SALAIRE", "Loyer de mars",
              "12 FNAC", "PRLV SEPA FREE MOBILE", "AMAZON REMBOURSEMENT", "amazon prime", "EDF EDF", ""]
    for pattern in ORDINARY:
        program = safe_regex.Program.build(pattern)
        for value in values:
            expected = re.search(pattern, value, re.IGNORECASE) is not None
            assert safe_regex.search(pattern, value) == expected, (pattern, value)
            if program is not None:
                assert program.search(value) == expected, (pattern, value)


def test_a_stored_rule_that_is_never_applied_says_so():
    """Refused patterns stored earlier match nothing: the rule must not stop silently."""
    from backend.services import rules_service

    stored = _rule(r"(\w+)\s.*\s.*\1")
    stored.extra_conditions = "[]"
    assert rule_matches(stored, _item("a b c a")) is False
    assert "jamais appliquée" in rules_service.rule_read(stored)["problem"]
    assert rules_service.rule_read(_rule(r"(a|a)+$"))["problem"] is None


def test_two_wide_repeats_stay_bounded_on_a_long_memo():
    """The fast path for short labels must not be taken on a very long text."""
    start = time.perf_counter()
    assert safe_regex.search(r"a.*a.*b", "a" * 20000) is False
    assert safe_regex.search(r"a.*a.*b", "a" * 20000 + "b") is True
    assert time.perf_counter() - start < 2.0
