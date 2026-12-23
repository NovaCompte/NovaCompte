"""Tests for the key file and recovery key helpers."""

import base64
import hashlib
import json
import os

import pytest

from backend.security import keys
from backend.security.keys import (
    KEYFILE_NAME,
    InvalidRecoveryKey,
    KeyFileError,
    WrongPasswordError,
    format_recovery_key,
    generate_db_key,
    keyfile_path,
    parse_recovery_key,
    read_db_key,
    validate_password,
    write_keyfile,
)

FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
PASSWORD = "correct horse battery"


def test_generate_db_key_is_32_random_bytes():
    """Each generated key is 32 bytes and differs from the previous one."""
    first, second = generate_db_key(), generate_db_key()
    assert len(first) == 32
    assert first != second


def test_recovery_key_roundtrip():
    """Formatting then parsing a key returns the original bytes."""
    key = generate_db_key()
    assert parse_recovery_key(format_recovery_key(key)) == key


def test_recovery_key_format_is_14_groups_of_4():
    """The recovery key is 14 dash-separated groups of 4 uppercase Base32 characters."""
    text = format_recovery_key(generate_db_key())
    groups = text.split("-")
    assert len(groups) == 14
    assert all(len(group) == 4 for group in groups)
    assert text == text.upper()
    assert "=" not in text


def test_recovery_key_accepts_lowercase_spaces_and_no_dashes():
    """Case, spaces and dashes are ignored when parsing."""
    key = generate_db_key()
    text = format_recovery_key(key)
    assert parse_recovery_key(text.lower()) == key
    assert parse_recovery_key(text.replace("-", "")) == key
    assert parse_recovery_key("  " + text.replace("-", " ") + "  ") == key


def test_recovery_key_typo_raises_invalid_recovery_key():
    """Changing one character is detected by the checksum."""
    text = format_recovery_key(generate_db_key())
    index = 0
    replacement = "B" if text[index] != "B" else "C"
    typo = replacement + text[1:]
    with pytest.raises(InvalidRecoveryKey):
        parse_recovery_key(typo)


def _key_whose_recovery_text_has(letters: str) -> tuple[bytes, str]:
    """Return a deterministic database key whose recovery key contains every letter of letters, and that text."""
    for index in range(1000):
        key = hashlib.sha256(str(index).encode()).digest()
        text = format_recovery_key(key)
        if all(letter in text for letter in letters):
            return key, text
    raise AssertionError(f"no key found containing {letters}")


def test_recovery_key_accepts_zero_for_o_and_eight_for_b():
    """A hand-copied 0 instead of O and 8 instead of B is read as the letter (not in the Base32 alphabet otherwise)."""
    key, text = _key_whose_recovery_text_has("OB")

    copied = text.replace("O", "0").replace("B", "8")

    assert parse_recovery_key(copied) == key
    assert parse_recovery_key(copied.lower()) == key


def test_recovery_key_still_rejects_one():
    """The digit 1 is not mapped (it could stand for I or L): a key containing it is refused."""
    _, text = _key_whose_recovery_text_has("I")

    with pytest.raises(InvalidRecoveryKey):
        parse_recovery_key(text.replace("I", "1"))


@pytest.mark.parametrize("bad", ["", "ABCD-EFGH", "!" * 56, "A" * 55])
def test_recovery_key_malformed_raises(bad):
    """Wrong length or characters outside the Base32 alphabet are rejected."""
    with pytest.raises(InvalidRecoveryKey):
        parse_recovery_key(bad)


def test_keyfile_path(tmp_path):
    """The key file lives in the data directory under its fixed name."""
    assert keyfile_path(tmp_path) == tmp_path / KEYFILE_NAME


def test_keyfile_roundtrip(tmp_path):
    """The key written with a password is read back with the same password."""
    path = keyfile_path(tmp_path)
    key = generate_db_key()
    write_keyfile(path, key, PASSWORD, kdf_params=FAST_KDF)
    assert read_db_key(path, PASSWORD) == key
    assert not path.with_name(path.name + ".tmp").exists()


def test_keyfile_layout(tmp_path):
    """The JSON file has the documented structure."""
    path = keyfile_path(tmp_path)
    write_keyfile(path, generate_db_key(), PASSWORD, kdf_params=FAST_KDF)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["kdf"]["name"] == "argon2id"
    assert len(base64.b64decode(data["kdf"]["salt"])) == 16
    assert data["wrapped_key"]["alg"] == "AES-256-GCM"
    assert len(base64.b64decode(data["wrapped_key"]["nonce"])) == 12


def test_keyfile_default_kdf_params(tmp_path):
    """Without kdf_params the documented Argon2id costs are used."""
    path = keyfile_path(tmp_path)
    write_keyfile(path, generate_db_key(), PASSWORD)
    kdf = json.loads(path.read_text(encoding="utf-8"))["kdf"]
    assert (kdf["time_cost"], kdf["memory_cost"], kdf["parallelism"]) == (3, 65536, 4)


def test_keyfile_wrong_password_raises(tmp_path):
    """A wrong password fails GCM authentication."""
    path = keyfile_path(tmp_path)
    write_keyfile(path, generate_db_key(), PASSWORD, kdf_params=FAST_KDF)
    with pytest.raises(WrongPasswordError):
        read_db_key(path, "another password!")


def test_keyfile_contains_no_key_material(tmp_path):
    """The file holds neither the key (hex or Base64) nor the password."""
    path = keyfile_path(tmp_path)
    key = generate_db_key()
    write_keyfile(path, key, PASSWORD, kdf_params=FAST_KDF)
    content = path.read_text(encoding="utf-8")
    assert key.hex() not in content
    assert base64.b64encode(key).decode() not in content
    assert PASSWORD not in content


def test_keyfile_rewrite_keeps_db_key(tmp_path):
    """Rewriting with a new password keeps the same database key."""
    path = keyfile_path(tmp_path)
    key = generate_db_key()
    write_keyfile(path, key, PASSWORD, kdf_params=FAST_KDF)
    write_keyfile(path, key, "a brand new password", kdf_params=FAST_KDF)
    assert read_db_key(path, "a brand new password") == key
    with pytest.raises(WrongPasswordError):
        read_db_key(path, PASSWORD)


def test_keyfile_write_flushes_to_disk_before_replacing(tmp_path, monkeypatch):
    """The temporary file is fsynced before os.replace puts it in place."""
    path = keyfile_path(tmp_path)
    events = []
    real_fsync, real_replace = os.fsync, os.replace

    def recording_fsync(fd):
        """Record the fsync, then run it."""
        events.append("fsync")
        real_fsync(fd)

    def recording_replace(source, target):
        """Record the replacement, then run it."""
        events.append("replace")
        real_replace(source, target)

    monkeypatch.setattr(keys.os, "fsync", recording_fsync)
    monkeypatch.setattr(keys.os, "replace", recording_replace)

    write_keyfile(path, generate_db_key(), PASSWORD, kdf_params=FAST_KDF)

    assert events == ["fsync", "replace"]


def test_keyfile_write_failure_leaves_no_tmp_and_the_old_file_intact(tmp_path, monkeypatch):
    """When os.replace fails, the .tmp file is removed and the previous key file still opens with its password."""
    path = keyfile_path(tmp_path)
    key = generate_db_key()
    write_keyfile(path, key, PASSWORD, kdf_params=FAST_KDF)
    before = path.read_bytes()

    def failing_replace(source, target):
        """Simulate a replacement refused by the system (file locked by another program)."""
        raise PermissionError("file in use")

    monkeypatch.setattr(keys.os, "replace", failing_replace)

    with pytest.raises(PermissionError):
        write_keyfile(path, generate_db_key(), "a brand new password", kdf_params=FAST_KDF)

    assert not path.with_name(path.name + ".tmp").exists()
    assert path.read_bytes() == before
    assert read_db_key(path, PASSWORD) == key


def test_keyfile_unreadable_raises_key_file_error(tmp_path):
    """Garbage JSON and unknown versions raise KeyFileError."""
    path = keyfile_path(tmp_path)
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(KeyFileError):
        read_db_key(path, PASSWORD)
    write_keyfile(path, generate_db_key(), PASSWORD, kdf_params=FAST_KDF)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = 99
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(KeyFileError):
        read_db_key(path, PASSWORD)


def test_keyfile_invalid_kdf_params_raise_key_file_error(tmp_path):
    """Corrupted KDF parameters are reported as KeyFileError."""
    path = keyfile_path(tmp_path)
    write_keyfile(path, generate_db_key(), PASSWORD, kdf_params=FAST_KDF)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["kdf"]["time_cost"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(KeyFileError):
        read_db_key(path, PASSWORD)


def test_keyfile_missing_raises_key_file_error(tmp_path):
    """A missing file is reported as KeyFileError."""
    with pytest.raises(KeyFileError):
        read_db_key(keyfile_path(tmp_path), PASSWORD)


def test_validate_password_min_12():
    """Passwords shorter than 12 characters are rejected, 12 is accepted."""
    with pytest.raises(ValueError, match="au moins 12 caractères"):
        validate_password("a" * 11)
    validate_password("a" * 12)


def test_keyfile_is_readable_tells_a_well_formed_key_file_without_the_password(tmp_path):
    """keyfile_is_readable parses like read_db_key but derives nothing: the deletion dialog needs it before any password."""
    path = tmp_path / KEYFILE_NAME
    assert keys.keyfile_is_readable(path) is False
    write_keyfile(path, generate_db_key(), PASSWORD, kdf_params=FAST_KDF)
    assert keys.keyfile_is_readable(path) is True
    for broken in ("pas du json", "[1, 2]", json.dumps({"version": 99}), json.dumps({"version": 1, "kdf": {}})):
        path.write_text(broken, encoding="utf-8")
        assert keys.keyfile_is_readable(path) is False, broken
