"""The "Dépenses et revenus" charts of frontend/js/charts.js, run with Node on pivot results."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

CHARTS_JS = Path(__file__).resolve().parent.parent / "frontend" / "js" / "charts.js"

# Chart and window.ui stubbed: only the data handed to Chart.js is read.
RUNNER_JS = """
const text = (sentence) => sentence;
global.window = { t: text, i18n: { locale: "fr-FR", decimalMark: "," }, ui: { chartTheme: () => ({ series: [] }), chartOptions: () => ({ scales: { x: {}, y: {} } }) } };
global.Chart = class { constructor(canvas, config) { this.config = config; } };
require(process.argv[1]);
const result = JSON.parse(require("fs").readFileSync(0, "utf8"));
const chart = window.charts.render(null, "bars", result, { columns: "month", section: "both" });
process.stdout.write(JSON.stringify(chart.config.data.datasets.map((set) => [set.label, set.data])));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_a_month_of_net_refunds_raises_the_balance():
    """Expenses arrive positive from the server; a month where refunds outweigh spending is
    negative there, and must raise the balance instead of counting as spending."""
    result = {
        "columns": [{"key": "2025-01", "label": "01/2025"}, {"key": "2025-02", "label": "02/2025"}],
        "sections": [
            {"key": "income", "column_totals": {"2025-01": 100.0, "2025-02": 100.0}},
            {"key": "expense", "column_totals": {"2025-01": 40.0, "2025-02": -50.0}},
        ],
    }
    completed = subprocess.run(
        ["node", "-e", RUNNER_JS, str(CHARTS_JS)],
        input=json.dumps(result), capture_output=True, text=True, encoding="utf-8", check=True,
    )
    datasets = dict(json.loads(completed.stdout))
    assert datasets["Solde"] == [60, 150]
    assert datasets["Dépenses"] == [-40, 50]
