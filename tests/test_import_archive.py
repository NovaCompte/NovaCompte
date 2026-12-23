"""C-270: no bank statement stays in clear on disk once its use is over.

The cached analysis disappears at commit, cancel, lock and server start; the copy kept in the
imports folder is encrypted; the older clear copies can be purged from Options.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import database
from backend.main import app
from backend.security import keys
from backend.security.state import security_state
from backend.services import data_folder, import_archive, import_dispatch
from tests.security_helpers import TEST_KEY
from tests.test_imports_api import (  # noqa: F401 (fixtures)
    SAMPLE,
    SAMPLE_BANK_QIF,
    SAMPLE_OFX,
    account_id,
    client,
)


def _cache(tmp_path: Path) -> Path:
    """The cache folder the client fixture of test_imports_api points the importers to."""
    return tmp_path / "import_cache"


def _analyze(client: TestClient, account_id: int, name: str, content: bytes) -> str:
    """Analyze a file and return its token."""
    response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": (name, content, "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


@pytest.mark.parametrize(
    "name,content",
    [("releve.qif", SAMPLE_BANK_QIF), ("releve.ofx", SAMPLE_OFX), ("money.qif", SAMPLE)],
    ids=["bank-qif", "ofx", "money-qif"],
)
def test_the_archived_copy_is_encrypted_and_the_cache_is_empty(client, account_id, tmp_path, name, content):
    token = _analyze(client, account_id, name, content)

    assert client.post("/imports/commit", json={"token": token}).status_code == 200

    (archived,) = (tmp_path / "imports").iterdir()
    assert archived.name.endswith(f"_{name}.enc")
    stored = archived.read_bytes()
    assert content[:40] not in stored
    assert import_archive.is_encrypted(archived)
    assert import_archive.decrypt(stored, TEST_KEY) == content
    assert list(_cache(tmp_path).iterdir()) == []


def test_a_copy_that_cannot_be_archived_does_not_stay_in_the_cache(client, account_id, tmp_path):
    (tmp_path / "imports").write_text("a file where the folder should be")
    token = _analyze(client, account_id, "releve.qif", SAMPLE_BANK_QIF)

    assert client.post("/imports/commit", json={"token": token}).status_code == 200

    assert list(_cache(tmp_path).iterdir()) == []


def _leftover() -> Path:
    """A cached statement left by an abandoned analysis, a few seconds old."""
    folder = database.DATA_DIR / "import_cache"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{'a' * 32}.ofx"
    path.write_bytes(b"OFXHEADER:100")
    return path


def test_locking_removes_the_cached_statements():
    path = _leftover()

    security_state.lock()

    assert not path.exists()


def test_starting_the_server_removes_the_cached_statements():
    security_state.lock()
    path = _leftover()

    with TestClient(app):
        pass

    assert not path.exists()


def test_a_cached_file_that_cannot_be_removed_does_not_stop_the_others(monkeypatch):
    path = _leftover()
    held = path.with_name(f"{'b' * 32}.ofx")
    held.write_bytes(b"x")
    real_unlink = Path.unlink

    def unlink(self, missing_ok=False):
        if self == held:
            raise PermissionError("held by another program")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)

    assert import_dispatch.purge_stale_analyses(max_age_seconds=None) == 1
    assert not path.exists() and held.exists()


def test_the_folder_notice_counts_the_clear_copies_only(tmp_path):
    imports = tmp_path / "imports"
    imports.mkdir()
    (imports / "new.qif.enc").write_bytes(import_archive.encrypt(SAMPLE_BANK_QIF, TEST_KEY))
    assert data_folder.plaintext_notice(tmp_path) is None

    (imports / "old.qif").write_bytes(SAMPLE_BANK_QIF)
    assert "1 relevé(s)" in data_folder.plaintext_notice(tmp_path)


def test_a_damaged_or_foreign_copy_is_refused():
    blob = import_archive.encrypt(b"content", TEST_KEY)
    for bad, key in [(blob[:-1], TEST_KEY), (blob, bytes(32)), (b"!Type:Bank", TEST_KEY)]:
        with pytest.raises(ValueError):
            import_archive.decrypt(bad, key)


def test_options_lists_and_purges_the_clear_copies_of_the_imports_folder():
    imports = database.IMPORTS_DIR
    (imports / "sub").mkdir(parents=True, exist_ok=True)
    (imports / "old.qif").write_bytes(SAMPLE_BANK_QIF)
    (imports / "sub" / "older.ofx").write_bytes(b"OFXHEADER:100")
    (imports / "new.qif.enc").write_bytes(import_archive.encrypt(SAMPLE_BANK_QIF, TEST_KEY))
    client = TestClient(app)
    client.cookies.set("nm_session", security_state.create_session())

    listed = client.get("/security/plaintext-backups").json()["filenames"]
    assert listed == ["imports/old.qif", "imports/sub/older.ofx"]

    for bad in ["imports/new.qif.enc", "imports/../data/newmoney.db", "imports/missing.qif"]:
        refused = client.post("/security/purge-plaintext-backups", json={"filenames": [listed[0], bad]})
        assert refused.status_code == 400, bad
    assert (imports / "old.qif").exists(), "one bad name refuses the whole request"

    response = client.post("/security/purge-plaintext-backups", json={"filenames": listed})

    assert response.json() == {"deleted": listed}
    assert [p.name for p in imports.rglob("*") if p.is_file()] == ["new.qif.enc"]


def test_the_script_gives_the_original_file_back_with_the_recovery_key(tmp_path, monkeypatch, capsys):
    from scripts import decrypt_import

    copy, output = tmp_path / "releve.qif.enc", tmp_path / "releve.qif"
    copy.write_bytes(import_archive.encrypt(SAMPLE_BANK_QIF, TEST_KEY))
    monkeypatch.setattr(decrypt_import.getpass, "getpass", lambda prompt: keys.format_recovery_key(TEST_KEY))

    assert decrypt_import.main([str(copy), str(output)]) == 0
    assert output.read_bytes() == SAMPLE_BANK_QIF
    output.write_bytes(b"mine")
    assert decrypt_import.main([str(copy), str(output)]) == 1, "an existing file is never overwritten"
    assert output.read_bytes() == b"mine"


def _decrypt(client: TestClient, name: str, content: bytes):
    """Give an encrypted copy to the route and return the answer."""
    return client.post("/imports/decrypt", files={"file": (name, content, "application/octet-stream")})


def _session_client() -> TestClient:
    """A client with a session on the unlocked base."""
    client = TestClient(app)
    client.cookies.set("nm_session", security_state.create_session())
    return client


def test_the_application_gives_the_original_file_of_a_copy_back():
    copy = import_archive.encrypt(SAMPLE_BANK_QIF, TEST_KEY)

    response = _decrypt(_session_client(), "20261222_101500_relevé août.qif.enc", copy)

    assert response.status_code == 200
    assert response.content == SAMPLE_BANK_QIF
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == (
        "attachment; filename*=UTF-8''20261222_101500_relev%C3%A9%20ao%C3%BBt.qif"
    )


@pytest.mark.parametrize(
    "content,said",
    [
        (SAMPLE_BANK_QIF, "n'est pas une copie chiffrée"),
        (import_archive.encrypt(b"x", bytes(32)), "clé d'une autre base"),
        (b"", "n'est pas une copie chiffrée"),
    ],
    ids=["clear-file", "other-base", "empty"],
)
def test_a_file_that_cannot_be_given_back_is_refused_in_french(content, said):
    response = _decrypt(_session_client(), "a.qif.enc", content)

    assert response.status_code == 422
    assert said in response.json()["detail"]


def test_a_copy_above_the_maximum_size_is_refused(monkeypatch):
    monkeypatch.setattr(import_dispatch, "MAX_IMPORT_BYTES", 10)
    client = _session_client()

    assert _decrypt(client, "a.enc", import_archive.encrypt(b"x" * 10, TEST_KEY)).status_code == 200
    assert _decrypt(client, "a.enc", import_archive.encrypt(b"x" * 11, TEST_KEY)).status_code == 413


def test_a_locked_application_gives_nothing_back():
    client = _session_client()
    security_state.lock()

    assert _decrypt(client, "a.enc", import_archive.encrypt(b"x", TEST_KEY)).status_code in (401, 423)
