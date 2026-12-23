"""Run a scenario on modules of frontend/js with Node and the minimal DOM of jsdom_mini.js.

A scenario is the body of an async JavaScript function. It has ``makeEnv`` and ``settle``
from jsdom_mini.js and ``js(name)`` (path of a frontend script), and returns a
JSON-serializable value, which :func:`run` gives back to the test.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

DOM_JS = Path(__file__).resolve().with_name("jsdom_mini.js")
JS_DIR = Path(__file__).resolve().parents[1] / "frontend" / "js"


def run(scenario: str):
    """Execute ``scenario`` in Node and return what it returns (skipped without Node)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    script = (
        f"const {{ makeEnv, settle }} = require({json.dumps(str(DOM_JS))});\n"
        f"const js = (name) => require('path').join({json.dumps(str(JS_DIR))}, name);\n"
        "(async () => {\n" + scenario + "\n})()"
        ".then((value) => process.stdout.write(JSON.stringify(value ?? null)))"
        ".catch((error) => { process.stderr.write(String(error.stack || error)); process.exit(1); });\n"
    )
    result = subprocess.run([node, "-"], check=False, input=script, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)
