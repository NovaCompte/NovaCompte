"""frontend/js/periods.js must give the same date ranges as backend/services/periods.py."""

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from backend.services.periods import resolve_period

PERIODS_JS = Path(__file__).resolve().parent.parent / "frontend" / "js" / "periods.js"
PERIODS = [
    "current_month",
    "previous_month",
    "current_quarter",
    "previous_quarter",
    "year",
    "previous_year",
    "last_12_months",
]
# Month ends, leap day, year start and end, quarter boundaries.
DAYS = [
    date(2026, 11, 15),
    date(2026, 1, 1),
    date(2026, 1, 31),
    date(2026, 3, 31),
    date(2026, 4, 1),
    date(2026, 12, 31),
    date(2024, 2, 29),
    date(2025, 3, 1),
    date(2027, 7, 4),
]

RUNNER_JS = """
globalThis.window = globalThis;
window.t = (sentence) => sentence;
const periods = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = cases.map(([period, y, m, d]) => periods.range(period, new Date(y, m - 1, d)));
process.stdout.write(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_js_ranges_match_python():
    cases = [(period, day) for period in PERIODS for day in DAYS]
    payload = json.dumps([[period, day.year, day.month, day.day] for period, day in cases])
    completed = subprocess.run(
        ["node", "-e", RUNNER_JS, str(PERIODS_JS)],
        input=payload, capture_output=True, text=True, check=True,
    )
    results = json.loads(completed.stdout)
    for (period, day), result in zip(cases, results):
        start, end = resolve_period(period, None, None, day, None)
        assert result == {"from": start.isoformat(), "to": end.isoformat()}, (period, day)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_unknown_period_gives_null():
    completed = subprocess.run(
        ["node", "-e", RUNNER_JS, str(PERIODS_JS)],
        input=json.dumps([["all", 2026, 11, 15], ["custom", 2026, 11, 15]]),
        capture_output=True, text=True, check=True,
    )
    assert json.loads(completed.stdout) == [None, None]
