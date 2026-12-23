"""stop.bat and stop.ps1: they stop a NovaCompte server of any version on the given port, and nothing else.

Each test starts a small Python process that listens on a free port with a command line that looks
like one way of running NovaCompte (or like another program), then runs the script on that port.
"""

import shutil
import socket
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
POWERSHELL = shutil.which("powershell")

pytestmark = pytest.mark.skipif(sys.platform != "win32" or POWERSHELL is None, reason="Windows scripts")

LISTENER = (
    "import socket, sys; server = socket.socket(); server.bind(('127.0.0.1', 0)); server.listen(); "
    "print(server.getsockname()[1], flush=True); sys.stdin.read()"
)
"""A process that listens on a free port, says which, and waits; its last argument only shapes its command line."""


def _listener(label: str) -> tuple[subprocess.Popen, int]:
    """Start a listening process whose command line ends with label; return it and its port."""
    process = subprocess.Popen(
        [sys.executable, "-c", LISTENER, label], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    return process, int(process.stdout.readline())


def _run_stop(script: str, port: int) -> subprocess.CompletedProcess:
    """Run stop.bat or stop.ps1 of the repository on port."""
    if script == "stop.ps1":
        command = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / script), "-Port", str(port)]
    else:
        command = ["cmd", "/c", str(ROOT / script), str(port)]
    return subprocess.run(command, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)


def _stop_listener(process: subprocess.Popen) -> None:
    """End a listener the script left running."""
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)
    for stream in (process.stdin, process.stdout):
        with closing(stream):
            pass


@pytest.mark.parametrize("script", ["stop.bat", "stop.ps1"])
@pytest.mark.parametrize(
    "command_line",
    ["backend.main:app", "-m backend.serve", r"C:\NovaCompte\launcher\newmoney_launcher.py"],
    ids=["uvicorn-before-2.1", "start-bat-2.1", "launcher"],
)
def test_stop_stops_new_money_whatever_its_version(script, command_line):
    process, port = _listener(command_line)
    try:
        result = _run_stop(script, port)
        assert result.returncode == 0, result.stdout + result.stderr
        assert process.wait(timeout=15) is not None
    finally:
        _stop_listener(process)


@pytest.mark.parametrize("script", ["stop.bat", "stop.ps1"])
def test_stop_leaves_another_program_alone(script):
    process, port = _listener("some-other-server")
    try:
        result = _run_stop(script, port)
        assert result.returncode == 1
        assert process.poll() is None
        with closing(socket.create_connection(("127.0.0.1", port), timeout=5)):
            pass
    finally:
        _stop_listener(process)
