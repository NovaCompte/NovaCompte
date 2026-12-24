"""The Claude Code CLI wrapper that registers NovaCompte in Claude Code (C-183)."""

import subprocess
from pathlib import Path

import pytest

from backend import platforms
from backend.security import claude_cli

URL = "http://127.0.0.1:8000/mcp"
TOKEN = "tok-123"


class FakeProcess:
    """A started process: communicate() answers with its queued result (or raises it)."""

    def __init__(self, result, pid=4242):
        """result: (code, out, err), or an exception raised by communicate()."""
        self.result = result
        self.pid = pid
        self.returncode = None
        self.communicate_timeout = None
        self.stdout = None
        self.stderr = None

    def communicate(self, timeout=None):
        """Return (out, err) or raise the queued exception; remember the timeout asked for."""
        self.communicate_timeout = timeout
        if isinstance(self.result, BaseException):
            raise self.result
        self.returncode, out, err = self.result
        return out, err

    def kill(self):
        """Nothing to kill in a fake."""


class FakePopen:
    """Stand-in for subprocess.Popen: records each start and hands out queued processes."""

    def __init__(self, *results):
        """results: (code, out, err) tuples, exceptions raised by communicate(), or OSError to fail the start."""
        self.results = list(results)
        self.calls = []
        self.processes = []

    def __call__(self, args, **kwargs):
        """Record the start; raise an OSError result, else return the next fake process."""
        self.calls.append((args, kwargs))
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, OSError):
            raise result
        process = FakeProcess(result)
        self.processes.append(process)
        return process


@pytest.fixture
def killed(monkeypatch):
    """Pids whose whole process tree the wrapper asked to kill."""
    pids = []
    monkeypatch.setattr(claude_cli, "_kill_tree", lambda process: pids.append(process.pid))
    return pids


def test_add_server_runs_remove_then_add(monkeypatch, tmp_path):
    cli = tmp_path / "claude.exe"
    fake = FakePopen((1, "", "not found"), (0, "Added", ""))
    monkeypatch.setattr(claude_cli.subprocess, "Popen", fake)

    ok, _ = claude_cli.add_server(cli, URL, TOKEN)

    assert ok is True
    assert [call[0] for call in fake.calls] == [
        [str(cli), "mcp", "remove", "--scope", "user", "newmoney"],
        [str(cli), "mcp", "add", "--scope", "user", "--transport", "http", "newmoney", URL,
         "--header", f"Authorization: Bearer {TOKEN}"],
    ]
    for _, kwargs in fake.calls:
        assert not kwargs.get("shell")
        # The child must not wait on the server's own stdin.
        assert kwargs["stdin"] is subprocess.DEVNULL


def test_add_server_reports_failure_text(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_cli.subprocess, "Popen", FakePopen((0, "", ""), (1, "", "boom")))

    ok, detail = claude_cli.add_server(tmp_path / "claude.exe", URL, TOKEN)

    assert ok is False
    assert "boom" in detail
    assert TOKEN not in detail


def test_timeout_kills_the_whole_tree_and_does_not_wait(monkeypatch, tmp_path, killed):
    """With the npm claude.cmd shim, killing cmd.exe alone leaves node holding the pipes: the tree goes."""
    fake = FakePopen(subprocess.TimeoutExpired("claude", 10))
    monkeypatch.setattr(claude_cli.subprocess, "Popen", fake)

    ok, detail = claude_cli.remove_server(tmp_path / "claude.cmd")

    assert ok is False
    assert detail
    assert killed == [fake.processes[0].pid]


def test_remove_and_add_share_one_30_second_deadline(monkeypatch, tmp_path):
    """The whole connection waits 30 s at most, not 30 s for each command."""
    clock = {"now": 100.0}
    monkeypatch.setattr(claude_cli.time, "monotonic", lambda: clock["now"])
    fake = FakePopen((0, "", ""), (0, "Added", ""))

    def popen(args, **kwargs):
        process = fake(args, **kwargs)
        if "remove" in args:
            clock["now"] += 8  # the remove took 8 s
        return process

    monkeypatch.setattr(claude_cli.subprocess, "Popen", popen)

    claude_cli.add_server(tmp_path / "claude.exe", URL, TOKEN)

    remove_wait, add_wait = (process.communicate_timeout for process in fake.processes)
    assert remove_wait <= 10
    assert add_wait == pytest.approx(30 - 8)


def test_add_server_cli_cannot_start(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_cli.subprocess, "Popen", FakePopen(OSError("no such file")))

    ok, _ = claude_cli.add_server(tmp_path / "claude.exe", URL, TOKEN)

    assert ok is False


def test_remove_server(monkeypatch, tmp_path):
    fake = FakePopen((0, "Removed", ""))
    monkeypatch.setattr(claude_cli.subprocess, "Popen", fake)

    ok, _ = claude_cli.remove_server(tmp_path / "claude.exe")

    assert ok is True
    assert fake.calls[0][0][1:] == ["mcp", "remove", "--scope", "user", "newmoney"]


def test_find_claude_prefers_the_path(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: str(tmp_path / "on-path" / "claude.exe"))

    assert claude_cli.find_claude() == tmp_path / "on-path" / "claude.exe"


@pytest.mark.skipif(platforms.is_mac(), reason="the program of Windows; that of a Mac: tests/test_mac_page.py")
def test_find_claude_falls_back_to_local_bin(monkeypatch, tmp_path):
    local = tmp_path / ".local" / "bin"
    local.mkdir(parents=True)
    (local / "claude.exe").write_text("")
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: None)
    monkeypatch.setattr(claude_cli.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "nowhere"))

    assert claude_cli.find_claude() == local / "claude.exe"


def test_find_claude_none(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: None)
    monkeypatch.setattr(claude_cli.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "nowhere"))

    assert claude_cli.find_claude() is None
