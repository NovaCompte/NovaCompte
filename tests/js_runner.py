"""Run a JavaScript scenario in Node against the real frontend modules (see tests/frontend_dom.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
JS = TESTS.parent / "frontend" / "js"


def run_scenario(scenario: str):
    """Run the body of an async JavaScript function and return the value it returns, via JSON.

    The body sees makePage, flush, deferred (tests/frontend_dom.js) and JS, the folder of the
    modules (load them with page.load(`${JS}/name.js`)). Skipped when Node is not installed.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    script = (
        f"const {{ makePage, flush, deferred }} = require({json.dumps((TESTS / 'frontend_dom.js').as_posix())});\n"
        f"const JS = {json.dumps(JS.as_posix())};\n"
        f"(async () => {{ {scenario} }})().then((out) => process.stdout.write(JSON.stringify(out)))"
        ".catch((error) => { console.error(error); process.exit(1); });\n"
    )
    done = subprocess.run([node, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)
