"""MnyExtract stream mode (password on stdin, tables on stdout) and its folder mode, run with the real Java.

Skipped when NEWMONEY_MNY_RUNTIME (a folder holding jdk/ and lib/) is not set. The fixture is an
unencrypted Access file made by tests/java/MakeAccessFixture.java.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from backend.services.mny_rebuild import TABLE_NAMES

JAVA = "java.exe" if os.name == "nt" else "java"

ROOT = Path(__file__).resolve().parent.parent
EXTRACT = ROOT / "tools" / "mny" / "MnyExtract.java"
MAKER = ROOT / "tests" / "java" / "MakeAccessFixture.java"


@pytest.fixture(scope="session")
def runtime() -> Path:
    """The Java runtime folder from NEWMONEY_MNY_RUNTIME, or skip."""
    value = os.environ.get("NEWMONEY_MNY_RUNTIME")
    if not value or not (Path(value) / "jdk" / "bin" / JAVA).exists():
        pytest.skip(f"NEWMONEY_MNY_RUNTIME is not set to a runtime with jdk/bin/{JAVA}")
    return Path(value)


def _java(runtime: Path, source: Path, *args: str, stdin: bytes = b"", env: dict | None = None):
    """Run a single-file Java program with the runtime JDK and the Jackcess jars on the class path."""
    return subprocess.run(
        [str(runtime / "jdk" / "bin" / JAVA), "-cp", str(runtime / "lib" / "*"), str(source), *map(str, args)],
        input=stdin, capture_output=True, timeout=180, env=env,
    )


def _stream(runtime: Path, path: Path, password: str) -> subprocess.CompletedProcess:
    """Run MnyExtract in stream mode, the password on the first line of stdin (UTF-8)."""
    return _java(runtime, EXTRACT, path, "--stream", stdin=(password + "\n").encode("utf-8"))


def _make(runtime: Path, path: Path, *flags: str) -> Path:
    """Build an Access fixture at path with MakeAccessFixture (flags such as --no-trn) and return path."""
    result = _java(runtime, MAKER, path, *flags)
    assert result.returncode == 0, result.stderr.decode()
    return path


@pytest.fixture(scope="session")
def access_file(runtime, tmp_path_factory) -> Path:
    """An Access file with 2 ACCT rows and 3 TRN rows."""
    return _make(runtime, tmp_path_factory.mktemp("fixture") / "ok.mny")


@pytest.fixture(scope="session")
def access_file_without_trn(runtime, tmp_path_factory) -> Path:
    """An Access file with ACCT only."""
    return _make(runtime, tmp_path_factory.mktemp("fixture-no-trn") / "no-trn.mny", "--no-trn")


def test_stream_writes_tables_to_stdout_and_counts_to_stderr(runtime, access_file):
    result = _stream(runtime, access_file, "")
    assert result.returncode == 0, result.stderr.decode()
    lines = result.stdout.decode("utf-8").splitlines()
    assert lines[0] == "#TABLE ACCT" and lines.count("#TABLE TRN") == 1
    assert all(isinstance(json.loads(line), dict) for line in lines if not line.startswith("#TABLE "))
    err = result.stderr.decode()
    assert err.splitlines()[-1] == "OK" and "ACCT: 2" in err and "TRN: 3" in err and "CAT: absent" in err
    rows = [json.loads(line) for line in lines if not line.startswith("#TABLE ")]
    assert {"hacct": 1, "szFull": "Compte courant é"} in rows
    assert any(row.get("szId") == "Tab\there" and row["amt"] == -3 for row in rows)


def test_stream_refuses_a_file_that_is_not_a_database(runtime, tmp_path):
    bogus = tmp_path / "photo.mny"
    bogus.write_bytes(b"not a database")
    result = _stream(runtime, bogus, "secret-é")
    assert result.returncode == 4 and result.stdout == b""
    assert result.stderr.decode().startswith("ECHEC ") and "secret" not in result.stderr.decode()
    assert "\tat " not in result.stderr.decode()


def test_stream_requires_the_mandatory_tables(runtime, access_file_without_trn):
    result = _stream(runtime, access_file_without_trn, "")
    assert result.returncode == 4
    assert result.stderr.decode().startswith("ECHEC ")


def test_stream_without_a_file_is_a_usage_error(runtime):
    result = _java(runtime, EXTRACT)
    assert result.returncode == 2


def test_folder_mode_still_reads_the_password_from_the_environment(runtime, access_file, tmp_path):
    out_dir = tmp_path / "out"
    env = {**os.environ, "MNY_PASSWORD": ""}
    result = _java(runtime, EXTRACT, access_file, out_dir, env=env)
    assert result.returncode == 0, result.stderr.decode()
    assert len((out_dir / "ACCT.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert len((out_dir / "TRN.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    assert "ACCT: 2" in result.stdout.decode()


def test_the_list_of_tables_is_the_same():
    """A table missing from the Java list would never be extracted, or be refused by the import."""
    java = EXTRACT.read_text(encoding="utf-8")
    in_java = re.findall(r'"(\w+)"', re.search(r"String\[\] TABLES = \{(.*?)\}", java, re.S).group(1))
    assert tuple(in_java) == TABLE_NAMES
