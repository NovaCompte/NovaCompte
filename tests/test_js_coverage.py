"""The merge of the JavaScript coverage dumps (tests/e2e/js_coverage.py), without a browser."""

from tests.e2e.js_coverage import code_lines, covered_characters

SOURCE = "function a() {\n  one();\n  if (x) {\n    two();\n  }\n}\n// comment\nfunction b() {\n  three();\n}\na();\n"


def _dump(*functions):
    """A recorded script: (name, [(start text, end text, count)...]) per function, positions found in SOURCE."""
    def offset(text):
        return SOURCE.index(text) if text else 0

    return {"functions": [
        {"functionName": name, "ranges": [{"startOffset": offset(start), "endOffset": offset(end) if end else len(SOURCE),
                                           "count": count} for start, end, count in ranges]}
        for name, ranges in functions]}


FIRST = _dump(("", [("", "", 1)]), ("a", [("function a", "// comment", 1), ("{\n    two", "}\n// comment", 0)]),
              ("b", [("function b", "a();\n", 0)]))


def test_a_block_not_entered_and_a_function_never_called_are_not_covered():
    covered, called = covered_characters(SOURCE, [FIRST])
    assert not covered[SOURCE.index("two()")] and not covered[SOURCE.index("three()")]
    assert covered[SOURCE.index("one()")]
    assert {key[2]: value for key, value in called.items()} == {"": True, "a": True, "b": False}


def test_a_function_left_out_of_a_later_dump_does_not_count_as_run():
    """V8 only lists what ran since the last dump: the script around b must not paint b as run."""
    later = _dump(("", [("", "", 1)]))
    covered, _ = covered_characters(SOURCE, [FIRST, later])
    assert not covered[SOURCE.index("three()")]


def test_dumps_add_up_and_comments_are_not_lines_of_code():
    second = _dump(("b", [("function b", "a();\n", 1)]))
    covered, _ = covered_characters(SOURCE, [FIRST, second])
    # function a, one, if, function b, three, a(): two() stays uncovered; lone brackets are not counted.
    assert code_lines(SOURCE, covered) == (6, 7)
