"""Which lines of frontend/js the browser tests really run (V8 coverage, read through Playwright).

pytest-cov only sees Python, and many tests of the interface only look for a text in a source
file: this is the only measure of what is executed. In three steps:

    set NOVACOMPTE_JS_COVERAGE=<empty folder>
    python -m pytest tests/e2e
    python -m tests.e2e.js_coverage <same folder>

The tests write one JSON file per page load (conftest.py calls watch); the last step merges
them into a table: share of the code lines run, functions called, and the longest functions never
called with their line. Works with pytest-xdist: each worker writes its own files.
"""

import json
import os
import sys
import uuid
from pathlib import Path

FOLDER_ENV = "NOVACOMPTE_JS_COVERAGE"
JS_FOLDER = Path(__file__).resolve().parents[2] / "frontend" / "js"
JS_URL = "/static/js/"
LONGEST_SHOWN = 8


def watch(page) -> None:
    """Record the coverage of page until its context closes; does nothing unless NOVACOMPTE_JS_COVERAGE names a folder.

    A page load throws the counters of the previous one away, so they are written before each
    goto and reload, and before the context closes.
    """
    folder = os.environ.get(FOLDER_ENV)
    if not folder:
        return
    session = page.context.new_cdp_session(page)
    session.send("Profiler.enable")
    session.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})

    def before(target, name: str) -> None:
        original = getattr(target, name)

        def dump_then_call(*args, **kwargs):
            scripts = session.send("Profiler.takePreciseCoverage")["result"]
            kept = [script for script in scripts if JS_URL in script["url"]]
            Path(folder, f"{uuid.uuid4().hex}.json").write_text(json.dumps(kept), encoding="utf-8")
            return original(*args, **kwargs)

        setattr(target, name, dump_then_call)

    before(page, "goto")
    before(page, "reload")
    before(page.context, "close")


def _functions(script: dict) -> dict[tuple, list]:
    """Return {(start, -end, name): block ranges} of a recorded script: sorted keys put an outer function first."""
    return {(f["ranges"][0]["startOffset"], -f["ranges"][0]["endOffset"], f["functionName"]): f["ranges"]
            for f in script["functions"]}


def covered_characters(source: str, dumps: list[dict]) -> tuple[bytearray, dict[tuple, bool]]:
    """Merge the dumps of one script: a 0/1 byte per character run at least once, and {function: called}.

    A function missing from a dump has not run since the previous one (V8 leaves it out), so it
    is painted as not run there, over the outer function that contains it.
    """
    called: dict[tuple, bool] = {}
    for dump in dumps:
        for key, ranges in _functions(dump).items():
            called[key] = called.get(key, False) or ranges[0]["count"] > 0
    covered = bytearray(len(source))
    for dump in dumps:
        listed = _functions(dump)
        painted = bytearray(len(source))
        for key in sorted(called):
            for block in listed.get(key, [{"startOffset": key[0], "endOffset": -key[1], "count": 0}]):
                start, end = block["startOffset"], min(block["endOffset"], len(source))
                painted[start:end] = bytes([block["count"] > 0]) * (end - start)
        covered = bytearray(a | b for a, b in zip(covered, painted, strict=True))
    return covered, called


def code_lines(source: str, covered: bytearray) -> tuple[int, int]:
    """Return (lines run, lines of code), without blank lines, comments and lone brackets."""
    run = total = position = 0
    in_comment = False
    for line in source.split("\n"):
        text, start = line.strip(), position + len(line) - len(line.lstrip())
        position += len(line) + 1
        if in_comment or text.startswith("/*"):
            in_comment = "*/" not in text
        elif len(text) >= 3 and not text.startswith("//"):
            total += 1
            run += covered[start]
    return run, total


def report(folder: Path) -> str:
    """Return the table of every file of frontend/js, one line per file and the total."""
    scripts: dict[str, dict[str, dict]] = {}
    for path in folder.glob("*.json"):
        for script in json.loads(path.read_text(encoding="utf-8")):
            name = script["url"].split(JS_URL)[1].split("?")[0]
            # Most page loads run the same code: each distinct dump is merged once.
            scripts.setdefault(name, {})[json.dumps(script["functions"])] = script
    lines, all_run, all_lines = [], 0, 0
    for path in sorted(JS_FOLDER.glob("*.js")):
        source = path.read_bytes().decode("utf-8")  # V8 counts the \r too: no newline translation
        covered, called = covered_characters(source, list(scripts.get(path.name, {}).values()))
        run, total = code_lines(source, covered)
        all_run, all_lines = all_run + run, all_lines + total
        named = {key: was_called for key, was_called in called.items() if key[2]}
        never = sorted((key for key, was_called in named.items() if not was_called), key=lambda key: key[1] + key[0])
        shown = ", ".join(f"{key[2]}:{source.count(chr(10), 0, key[0]) + 1}" for key in never[:LONGEST_SHOWN])
        lines.append(f"{path.name:24}{run:5}/{total:5}{100 * run // max(total, 1):5} %  "
                     f"{sum(named.values()):3}/{len(named):3} fonctions  {shown}")
    lines.append(f"{'TOTAL':24}{all_run:5}/{all_lines:5}{100 * all_run // max(all_lines, 1):5} %")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(report(Path(sys.argv[1])))
