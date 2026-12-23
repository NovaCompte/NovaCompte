"""mny_extract: a Money file read into memory through Java, with a stub standing in for the real Java.

The stub is a Python script that speaks the MnyExtract stream contract (password on the first stdin
line, "#TABLE name" then one JSON row per line on stdout, exit codes 3 and 4, an ECHEC line on stderr).
It is selected by the STUB_MODE environment variable and writes what it received to a witness file.
"""

import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from backend import database
from backend.security.state import security_state
from backend.services import mny_extract
from backend.services.errors import ValidationError
from backend.services.mny_extract import MnyRuntime, MoneyExtractError

STUB = r'''
import json, os, sys, time

mode = os.environ.get("STUB_MODE", "ok")
out = sys.stdout
password = None
if mode != "noread":  # "noread" never touches stdin
    password = sys.stdin.buffer.readline().decode("utf-8").rstrip("\n")
with open(os.environ["STUB_WITNESS"], "w", encoding="utf-8") as witness:
    json.dump({"password": password, "argv": sys.argv, "environ": dict(os.environ), "pid": os.getpid()}, witness)


def row(obj):
    out.write(json.dumps(obj) + "\n")
    out.flush()


if mode == "wrong":
    sys.exit(3)
if mode == "notmoney":
    sys.exit(4)
if mode == "crash":
    out.write("#TABLE ACCT\n")
    row({"partial": 1})
    sys.stderr.write("\tat com.example.Secret.read(Secret.java:42)\n")
    sys.stderr.write("ECHEC java.lang.IllegalStateException: boom\n")
    sys.exit(1)
if mode == "hang":
    time.sleep(60)
if mode == "slow":
    time.sleep(float(os.environ.get("STUB_SLEEP", "0.6")))
if mode == "huge":
    out.write("#TABLE ACCT\n")
    while True:
        row({"hacct": 1, "szFull": "x" * 100})
if mode == "deep":
    out.write("#TABLE ACCT\n" + "[" * 200000 + "\n")
    sys.exit(0)
if mode == "bigerr":
    for _ in range(5 * 1024):
        sys.stderr.write("x" * 1023 + "\n")
    sys.stderr.flush()
if mode == "noread":
    out.write("#TABLE ACCT\n")
    for index in range(6000):
        row({"hacct": index, "szFull": "x" * 100})
    out.write("#TABLE TRN\n")
    row({"htrn": 1})
    sys.stderr.write("OK\n")
    sys.exit(0)
if mode == "garbage":
    out.write("#TABLE ACCT\nthis is not json\n")
    sys.exit(0)
if mode == "array":
    out.write("#TABLE ACCT\n[1, 2]\n")
    sys.exit(0)
if mode == "unknown":
    out.write("#TABLE NOPE\n" + json.dumps({"a": 1}) + "\n")
    sys.exit(0)
out.write("#TABLE ACCT\n")
row({"hacct": 1, "szFull": "Compte"})
if mode != "no_trn":
    out.write("#TABLE TRN\n")
    row({"htrn": 10, "hacct": 1, "amt": 5.0})
    row({"hacct": 1})  # the empty row Money leaves behind: no htrn
if mode != "nook":
    sys.stderr.write("ACCT 1\nOK\n")
'''


@pytest.fixture
def work_tmp(tmp_path, monkeypatch) -> Path:
    """Point the system temp folder at an empty folder, so leftovers are easy to spot."""
    folder = tmp_path / "systmp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def witness(tmp_path, monkeypatch) -> Path:
    """The file where the stub writes what it received; read it with json.loads after a run."""
    path = tmp_path / "witness.json"
    monkeypatch.setenv("STUB_WITNESS", str(path))
    return path


@pytest.fixture
def started(monkeypatch) -> list:
    """The Popen objects started through mny_extract, to check afterwards that none is still running."""
    processes = []

    class Recording(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            processes.append(self)

    monkeypatch.setattr(mny_extract.subprocess, "Popen", Recording)
    return processes


@pytest.fixture
def extract(tmp_path, monkeypatch, work_tmp, witness, started):
    """extract(password, mode, data): run extract_tables against the stub and return the tables."""
    stub = tmp_path / "stub.py"
    stub.write_text(STUB, encoding="utf-8")
    runtime = MnyRuntime(Path(sys.executable), "cp", "Main")
    monkeypatch.setattr(mny_extract, "find_runtime", lambda: runtime)
    # the base interpreter, not the venv launcher: killing a launcher would leave the stub running
    monkeypatch.setattr(
        mny_extract, "_command", lambda rt, copy: [sys._base_executable, str(stub), str(copy), "--stream"]
    )

    def run(password: str = "secret", mode: str = "ok", data: bytes = b"MNYDATA"):
        """Run extract_tables on data with password, the stub behaving as mode says (see STUB); return the tables."""
        monkeypatch.setenv("STUB_MODE", mode)
        return mny_extract.extract_tables(io.BytesIO(data), password)

    return run


def _witness(path: Path) -> dict:
    """What the stub received (password read from stdin, argv, environment, pid), read back from the witness file."""
    return json.loads(path.read_text(encoding="utf-8"))


def test_tables_come_back_in_memory_and_trn_rows_without_htrn_are_dropped(extract):
    tables = extract()
    assert tables == {"ACCT": [{"hacct": 1, "szFull": "Compte"}], "TRN": [{"htrn": 10, "hacct": 1, "amt": 5.0}]}


def test_password_goes_through_stdin_only(extract, witness):
    extract(password='mot de passe "é ü"')
    seen = _witness(witness)
    assert seen["password"] == 'mot de passe "é ü"'
    assert all("mot de passe" not in arg for arg in seen["argv"])
    assert all("mot de passe" not in value for value in seen["environ"].values())
    assert "MNY_PASSWORD" not in seen["environ"]


def test_mny_password_variable_is_not_passed_on(extract, witness, monkeypatch):
    monkeypatch.setenv("MNY_PASSWORD", "leaked")
    extract()
    assert "MNY_PASSWORD" not in _witness(witness)["environ"]


def test_empty_password_is_sent_as_an_empty_line(extract, witness):
    extract(password="")
    assert _witness(witness)["password"] == ""


def test_the_copy_of_the_file_is_what_java_receives(extract, witness, work_tmp):
    extract()
    copy = Path(_witness(witness)["argv"][1])
    assert copy.parent.parent == work_tmp
    assert copy.parent.name.startswith(mny_extract.WORK_PREFIX)


@pytest.mark.parametrize(
    ("mode", "error", "message"),
    [
        ("wrong", ValidationError, mny_extract.WRONG_PASSWORD_MESSAGE),
        ("notmoney", ValidationError, mny_extract.NOT_MONEY_MESSAGE),
        ("crash", MoneyExtractError, mny_extract.EXTRACT_FAILED_MESSAGE),
    ],
)
def test_exit_codes_give_their_message(extract, mode, error, message):
    with pytest.raises(error) as caught:
        extract(mode=mode)
    assert caught.value.message == message


def test_status_codes_of_the_errors():
    assert ValidationError.status_code == 422
    assert MoneyExtractError.status_code == 500


def test_java_output_is_never_logged_beyond_the_echec_line(extract, caplog):
    with caplog.at_level(logging.DEBUG), pytest.raises(MoneyExtractError):
        extract(password="very-secret-word", mode="crash")
    assert "Secret.java" not in caplog.text
    assert "partial" not in caplog.text
    assert "very-secret-word" not in caplog.text
    assert "ECHEC java.lang.IllegalStateException: boom" in caplog.text


@pytest.mark.parametrize("mode", ["ok", "wrong", "crash", "garbage"])
def test_copy_is_removed_after_success_and_failure(extract, work_tmp, mode):
    try:
        extract(mode=mode)
    except (ValidationError, MoneyExtractError):
        pass
    assert list(work_tmp.glob("newmoney-mny-*")) == []


def _pid_alive(pid: int) -> bool:
    """Tell whether a process with this pid is still running (never signals it)."""
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _extraction_threads() -> list[str]:
    """Names of the live helper threads started by mny_extract."""
    return [thread.name for thread in threading.enumerate() if thread.name.startswith("mny-")]


def test_timeout_kills_the_process_and_removes_the_copy(extract, monkeypatch, work_tmp, started, witness):
    monkeypatch.setattr(mny_extract, "EXTRACT_TIMEOUT_SECONDS", 1)
    with pytest.raises(MoneyExtractError) as caught:
        extract(mode="hang")
    assert caught.value.message == mny_extract.EXTRACT_FAILED_MESSAGE
    assert len(started) == 1
    assert started[0].poll() is not None
    assert not _pid_alive(_witness(witness)["pid"])
    assert list(work_tmp.glob("newmoney-mny-*")) == []


def test_output_over_the_cap_is_refused(extract, monkeypatch, started):
    monkeypatch.setattr(mny_extract, "MAX_OUTPUT_BYTES", 10_000)
    with pytest.raises(ValidationError) as caught:
        extract(mode="huge")
    assert caught.value.message == mny_extract.TOO_LARGE_MESSAGE
    assert started[0].poll() is not None


def test_upload_over_the_cap_is_refused(extract, monkeypatch, work_tmp, started):
    monkeypatch.setattr(mny_extract, "MAX_MNY_BYTES", 10)
    with pytest.raises(ValidationError) as caught:
        extract(data=b"x" * 100)
    assert caught.value.message == mny_extract.TOO_LARGE_MESSAGE
    assert started == []  # Java is never started on a refused upload
    assert list(work_tmp.glob("newmoney-mny-*")) == []


@pytest.mark.parametrize("mode", ["garbage", "array", "unknown"])
def test_unknown_table_or_non_object_line_is_refused(extract, mode):
    with pytest.raises(ValidationError) as caught:
        extract(mode=mode)
    assert caught.value.message == mny_extract.NOT_MONEY_MESSAGE


def test_missing_mandatory_table_is_refused(extract):
    # "no_trn" writes the ACCT table only
    with pytest.raises(ValidationError) as caught:
        extract(mode="no_trn")
    assert caught.value.message == mny_extract.NOT_MONEY_MESSAGE


def test_no_runtime_raises_no_java(monkeypatch):
    monkeypatch.setattr(mny_extract, "find_runtime", lambda: None)
    with pytest.raises(MoneyExtractError) as caught:
        mny_extract.extract_tables(io.BytesIO(b"x"), "")
    assert caught.value.message == mny_extract.NO_JAVA_MESSAGE


def test_nothing_is_written_in_the_data_folder(extract):
    root = Path(database.DATA_ROOT)
    before = {path.relative_to(root) for path in root.rglob("*")}
    extract()
    assert {path.relative_to(root) for path in root.rglob("*")} == before


def test_idle_lock_is_pushed_back_while_java_runs(extract, monkeypatch):
    calls = []
    monkeypatch.setattr(security_state, "touch", lambda: calls.append(1))
    monkeypatch.setattr(mny_extract, "TOUCH_INTERVAL_SECONDS", 0.1)
    extract(mode="slow")
    assert len(calls) > 1


def test_no_thread_is_left_behind(extract):
    extract()
    assert _extraction_threads() == []


def test_sweep_removes_only_newmoney_mny_folders(work_tmp):
    (work_tmp / "newmoney-mny-abc").mkdir()
    (work_tmp / "newmoney-mny-abc" / "money.mny").write_bytes(b"x")
    (work_tmp / "other-folder").mkdir()
    (work_tmp / "newmoney-mny-file.txt").write_text("not a folder")
    mny_extract.sweep_leftover_copies()
    assert not (work_tmp / "newmoney-mny-abc").exists()
    assert (work_tmp / "other-folder").is_dir()
    assert (work_tmp / "newmoney-mny-file.txt").is_file()


def test_sweep_leaves_the_folder_of_a_running_extraction(work_tmp, monkeypatch):
    (work_tmp / "newmoney-mny-live").mkdir()
    monkeypatch.setattr(mny_extract, "_active_extractions", 1)
    mny_extract.sweep_leftover_copies()
    assert (work_tmp / "newmoney-mny-live").is_dir()


def _make_runtime(folder: Path, kind: str, jar: bool = False) -> None:
    """Create a fake runtime folder: <kind>/bin/java, lib/x.jar and optionally MnyExtract.jar."""
    java = folder / kind / "bin" / ("java.exe" if sys.platform == "win32" else "java")
    java.parent.mkdir(parents=True)
    java.write_bytes(b"")
    (folder / "lib").mkdir()
    (folder / "lib" / "x.jar").write_bytes(b"")
    if jar:
        (folder / "MnyExtract.jar").write_bytes(b"")


def test_find_runtime_order_and_layouts(tmp_path, monkeypatch):
    app = tmp_path / "app"
    source = app / "tools" / "mny" / "MnyExtract.java"
    source.parent.mkdir(parents=True)
    source.write_text("class MnyExtract {}", encoding="utf-8")
    monkeypatch.setattr(mny_extract, "APP_ROOT", app)
    monkeypatch.delenv(mny_extract.RUNTIME_ENV, raising=False)
    assert mny_extract.find_runtime() is None

    _make_runtime(app / "tools" / "mny" / ".runtime", "jdk")  # a JDK without the jar runs the source
    found = mny_extract.find_runtime()
    assert found.main == str(source)
    assert found.java.parent.parent.name == "jdk"
    assert found.class_path.endswith("*")

    _make_runtime(app / "money", "jre", jar=True)  # <app>/money wins over tools/mny/.runtime
    found = mny_extract.find_runtime()
    assert found.main == "MnyExtract"
    assert found.java.parent.parent.name == "jre"
    assert found.class_path.endswith(str(app / "money" / "MnyExtract.jar"))

    env_folder = tmp_path / "env-runtime"
    _make_runtime(env_folder, "jdk", jar=True)  # the environment variable wins over everything
    monkeypatch.setenv(mny_extract.RUNTIME_ENV, str(env_folder))
    assert mny_extract.find_runtime().java.is_relative_to(env_folder)

    monkeypatch.setenv(mny_extract.RUNTIME_ENV, str(tmp_path / "does-not-exist"))  # falls through
    assert mny_extract.find_runtime().java.is_relative_to(app / "money")


def test_a_jre_without_the_jar_is_not_a_runtime(tmp_path, monkeypatch):
    app = tmp_path / "app"
    monkeypatch.setattr(mny_extract, "APP_ROOT", app)
    monkeypatch.delenv(mny_extract.RUNTIME_ENV, raising=False)
    _make_runtime(app / "money", "jre")
    assert mny_extract.find_runtime() is None


def test_command_line_has_no_password_slot(tmp_path):
    runtime = MnyRuntime(Path("java"), "lib/*", "MnyExtract")
    assert mny_extract._command(runtime, tmp_path / "m.mny") == [
        "java", "-cp", "lib/*", "MnyExtract", str(tmp_path / "m.mny"), "--stream",
    ]


def test_rebuild_still_exposes_the_shared_names():
    from backend.services import mny_rebuild

    assert mny_rebuild.TABLE_NAMES is mny_extract.TABLE_NAMES
    assert mny_rebuild.REQUIRED_TABLES is mny_extract.REQUIRED_TABLES


@pytest.mark.parametrize("password", ["ligne\ndeux", "ligne\rdeux", "ab\ud800c", "x" * 1025])
def test_unusable_password_is_refused_before_java_starts(extract, started, password):
    with pytest.raises(ValidationError) as caught:
        extract(password=password)
    assert caught.value.message == mny_extract.PASSWORD_REFUSED_MESSAGE
    assert started == []
    assert password not in caught.value.message


def test_password_of_the_maximum_length_is_accepted(extract, witness):
    extract(password="é" * mny_extract.MAX_PASSWORD_CHARS)
    assert len(_witness(witness)["password"]) == mny_extract.MAX_PASSWORD_CHARS


def test_child_that_never_reads_stdin_does_not_deadlock(extract, monkeypatch):
    monkeypatch.setattr(mny_extract, "MAX_PASSWORD_CHARS", 3_000_000)  # a password bigger than the pipe buffer
    monkeypatch.setattr(mny_extract, "EXTRACT_TIMEOUT_SECONDS", 10)
    started_at = time.monotonic()
    tables = extract(password="p" * 2_000_000, mode="noread")
    assert len(tables["ACCT"]) == 6000
    assert time.monotonic() - started_at < 8


def test_large_stderr_is_drained(extract, monkeypatch):
    monkeypatch.setattr(mny_extract, "EXTRACT_TIMEOUT_SECONDS", 10)
    assert "ACCT" in extract(mode="bigerr")


def test_exception_while_reading_kills_java_at_once(extract, monkeypatch, started):
    monkeypatch.setattr(mny_extract, "EXTRACT_TIMEOUT_SECONDS", 10)

    def boom(stream, kill):
        raise RuntimeError("reader bug")

    monkeypatch.setattr(mny_extract, "_read_tables", boom)
    started_at = time.monotonic()
    with pytest.raises(RuntimeError):
        extract(mode="hang")
    assert time.monotonic() - started_at < 6  # not the 10 s timeout
    assert started[0].poll() is not None
    assert not _pid_alive(started[0].pid)  # the base interpreter runs the stub directly: no launcher in between
    assert _extraction_threads() == []


def test_too_deeply_nested_row_is_refused_as_invalid(extract):
    with pytest.raises(ValidationError) as caught:
        extract(mode="deep")
    assert caught.value.message == mny_extract.NOT_MONEY_MESSAGE


def test_run_without_the_ok_line_is_a_failure(extract):
    with pytest.raises(MoneyExtractError) as caught:
        extract(mode="nook")
    assert caught.value.message == mny_extract.EXTRACT_FAILED_MESSAGE


def test_work_folder_that_cannot_be_created_is_a_clean_failure(extract, monkeypatch, work_tmp):
    def refuse(*args, **kwargs):
        raise PermissionError("no temp")

    monkeypatch.setattr(tempfile, "mkdtemp", refuse)
    with pytest.raises(MoneyExtractError) as caught:
        extract()
    assert caught.value.message == mny_extract.EXTRACT_FAILED_MESSAGE
    assert mny_extract._active_extractions == 0


def test_work_folder_is_counted_before_it_exists(extract, monkeypatch):
    """An unlock in another tab between the creation of the work folder and its counting would sweep it."""
    seen = []
    real_mkdtemp = tempfile.mkdtemp

    def watch(*args, **kwargs):
        seen.append(mny_extract._active_extractions)
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", watch)
    extract()
    assert seen == [1]
    assert mny_extract._active_extractions == 0


def test_touch_that_raises_does_not_stop_the_extraction(extract, monkeypatch):
    calls = []

    def failing_touch():
        calls.append(1)
        raise RuntimeError("state gone")

    monkeypatch.setattr(security_state, "touch", failing_touch)
    monkeypatch.setattr(mny_extract, "TOUCH_INTERVAL_SECONDS", 0.1)
    extract(mode="slow")
    assert len(calls) > 1
