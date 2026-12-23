"""One MCP access token per client (C-183): storage, migration of the single token of before,
and the hashes that follow the computer (I-243)."""

import json

import pytest
from sqlmodel import Session

import backend.database as db_module
from backend import app_settings
from backend.models import Setting
from backend.security import mcp_token
from backend.security.mcp_token import (
    LEGACY_TOKEN_HASH_SETTING,
    MCP_TOKENS_SETTING,
    accepted_hashes,
    create_token,
    delete_token,
    hash_token,
    read_token_hashes,
    tokens_configured,
)


@pytest.fixture
def session():
    """A session on the temporary test database (conftest points the engine at it)."""
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as db_session:
        yield db_session


def write_legacy(session: Session, value: str) -> None:
    """Store the single token hash the way versions before C-183 did."""
    session.add(Setting(key=LEGACY_TOKEN_HASH_SETTING, value=value))
    session.commit()


def test_no_token_reads_as_an_empty_mapping(session):
    assert read_token_hashes() == {}


def test_legacy_hash_becomes_the_desktop_token(session):
    """After the update, the token pasted in the Claude Desktop extension keeps working."""
    write_legacy(session, "abc")

    assert read_token_hashes() == {"claude_desktop": "abc"}


def test_creating_a_code_token_keeps_the_desktop_one(session):
    write_legacy(session, "abc")

    token = create_token(session, "claude_code")

    hashes = read_token_hashes()
    assert hashes == {"claude_desktop": "abc", "claude_code": hash_token(token)}
    assert session.get(Setting, LEGACY_TOKEN_HASH_SETTING) is None
    stored = json.loads(session.get(Setting, MCP_TOKENS_SETTING).value)
    assert token not in json.dumps(stored)


def test_regenerating_one_client_leaves_the_other(session):
    desktop = create_token(session, "claude_desktop")
    first_code = create_token(session, "claude_code")

    second_code = create_token(session, "claude_code")

    assert second_code != first_code
    assert read_token_hashes() == {"claude_desktop": hash_token(desktop), "claude_code": hash_token(second_code)}


def test_create_token_defaults_to_claude_desktop(session):
    token = create_token(session)

    assert read_token_hashes() == {"claude_desktop": hash_token(token)}


def test_delete_token_removes_only_that_client(session):
    desktop = create_token(session, "claude_desktop")
    create_token(session, "claude_code")

    delete_token(session, "claude_code")

    assert read_token_hashes() == {"claude_desktop": hash_token(desktop)}


def test_unknown_client_is_refused(session):
    with pytest.raises(ValueError):
        create_token(session, "chatgpt")


# ---- The token follows the computer (I-243) ----

OLD = hash_token("old token")
NEW = hash_token("new token")


def write_database_hashes(session: Session, hashes: dict[str, str]) -> None:
    """Store the client -> hash mapping in the database, as a folder of an earlier version holds it."""
    setting = session.get(Setting, MCP_TOKENS_SETTING) or Setting(key=MCP_TOKENS_SETTING, value="")
    setting.value = json.dumps(hashes)
    session.add(setting)
    session.commit()


def stored_settings() -> dict:
    """Return the isolated settings file as written on disk ({} when there is none)."""
    path = app_settings.settings_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def database_hashes(session: Session) -> dict[str, str]:
    """Return the hashes stored in the database, read again from the disk."""
    session.expire_all()
    return read_token_hashes()


def test_without_machine_entry_the_database_hash_is_accepted(session):
    """Inheritance: a token that worked before the update keeps working."""
    write_database_hashes(session, {"claude_desktop": OLD})

    assert mcp_token.accepted_hashes() == [("claude_desktop", OLD)]


def test_copied_entry_accepts_the_machine_hash_and_the_database_hash(session):
    write_database_hashes(session, {"claude_desktop": OLD})
    app_settings.write_mcp_token("claude_desktop", NEW, "copied")

    assert mcp_token.accepted_hashes() == [("claude_desktop", NEW), ("claude_desktop", OLD)]


def test_copied_entry_equal_to_the_database_hash_is_listed_once(session):
    write_database_hashes(session, {"claude_desktop": OLD})
    app_settings.write_mcp_token("claude_desktop", OLD, "copied")

    assert mcp_token.accepted_hashes() == [("claude_desktop", OLD)]


def test_created_entry_ignores_the_database_hash(session):
    write_database_hashes(session, {"claude_desktop": OLD})
    app_settings.write_mcp_token("claude_desktop", NEW, "created")

    assert mcp_token.accepted_hashes() == [("claude_desktop", NEW)]


def test_deleted_token_is_refused_everywhere(session):
    write_database_hashes(session, {"claude_desktop": OLD, "claude_code": NEW})
    app_settings.write_mcp_token("claude_desktop", None, "created")

    assert mcp_token.accepted_hashes() == [("claude_code", NEW)]


def open_folder_from_the_update() -> None:
    """Make the open folder (DATA_ROOT) one of the version 1 migration: a folder known before the update."""
    settings = app_settings.settings_path()
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"version": 1, "data_dir": str(db_module.DATA_ROOT)}), encoding="utf-8")
    app_settings.read_folders()


def test_adopt_copies_only_where_the_machine_has_no_entry(session):
    open_folder_from_the_update()
    write_database_hashes(session, {"claude_desktop": OLD, "claude_code": OLD})
    app_settings.write_mcp_token("claude_code", NEW, "created")

    mcp_token.adopt_database_tokens()

    assert app_settings.read_mcp_tokens() == {
        "claude_desktop": {"hash": OLD, "source": "copied"},
        "claude_code": {"hash": NEW, "source": "created"},
    }


def test_adopt_copies_nothing_from_a_folder_added_after_the_update(session, tmp_path):
    """The open folder was listed later (opened from elsewhere): its token stays its own, the file is unchanged."""
    settings = app_settings.settings_path()
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"version": 1, "data_dir": str(tmp_path / "Perso")}), encoding="utf-8")
    app_settings.add_folder(db_module.DATA_ROOT, "Importé")
    write_database_hashes(session, {"claude_desktop": OLD})
    before = settings.read_bytes()

    mcp_token.adopt_database_tokens()

    assert settings.read_bytes() == before
    assert mcp_token.accepted_hashes() == [("claude_desktop", OLD)]  # still valid in its own folder


def test_adopt_never_overwrites_a_copied_entry(session):
    open_folder_from_the_update()
    write_database_hashes(session, {"claude_desktop": OLD})
    app_settings.write_mcp_token("claude_desktop", NEW, "copied")

    mcp_token.adopt_database_tokens()

    assert app_settings.read_mcp_tokens() == {"claude_desktop": {"hash": NEW, "source": "copied"}}


def test_adopt_swallows_a_locked_database_and_an_unwritable_file(session, monkeypatch, caplog):
    """The unlock must succeed even when the copy cannot be made: the errors are only logged."""
    open_folder_from_the_update()
    write_database_hashes(session, {"claude_desktop": OLD})

    def unwritable(content):
        raise OSError("fichier verrouillé")

    monkeypatch.setattr(app_settings, "_write_settings", unwritable)
    mcp_token.adopt_database_tokens()
    monkeypatch.setattr(db_module, "engine", None)
    mcp_token.adopt_database_tokens()

    assert app_settings.read_mcp_tokens() == {}
    assert len([r for r in caplog.records if r.name == mcp_token.__name__]) == 2


def test_create_token_writes_the_machine_entry_as_created_and_the_database(session):
    write_database_hashes(session, {"claude_desktop": OLD})

    token = create_token(session, "claude_desktop")

    assert app_settings.read_mcp_tokens() == {"claude_desktop": {"hash": hash_token(token), "source": "created"}}
    assert database_hashes(session) == {"claude_desktop": hash_token(token)}
    assert token not in app_settings.settings_path().read_text(encoding="utf-8")


def test_create_token_changes_nothing_when_the_settings_file_cannot_be_written(session, monkeypatch):
    write_database_hashes(session, {"claude_desktop": OLD})

    def unwritable(content):
        raise OSError("fichier verrouillé")

    monkeypatch.setattr(app_settings, "_write_settings", unwritable)
    with pytest.raises(OSError):
        create_token(session, "claude_desktop")

    assert database_hashes(session) == {"claude_desktop": OLD}
    assert mcp_token.accepted_hashes() == [("claude_desktop", OLD)]


def test_delete_token_writes_a_null_created_entry(session):
    write_database_hashes(session, {"claude_desktop": OLD, "claude_code": NEW})

    delete_token(session, "claude_desktop")

    assert app_settings.read_mcp_tokens() == {"claude_desktop": {"hash": None, "source": "created"}}
    assert database_hashes(session) == {"claude_code": NEW}
    assert mcp_token.accepted_hashes() == [("claude_code", NEW)]


def test_server_mode_reads_and_writes_the_database_only(session, monkeypatch):
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    write_database_hashes(session, {"claude_desktop": OLD})
    settings = app_settings.settings_path()
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"version": 2, "mcp_tokens": {"claude_desktop": {"hash": NEW, "source": "created"}}}),
                        encoding="utf-8")
    assert mcp_token.accepted_hashes() == [("claude_desktop", OLD)]  # the file is not read

    settings.unlink()
    token = create_token(session, "claude_code")
    mcp_token.adopt_database_tokens()
    delete_token(session, "claude_desktop")

    assert "mcp_tokens" not in stored_settings()
    assert mcp_token.accepted_hashes() == [("claude_code", hash_token(token))]


def test_tokens_configured_reflects_what_the_guard_accepts(session):
    """A new folder (empty database) with a hash on the computer shows the token as configured."""
    app_settings.write_mcp_token("claude_desktop", NEW, "copied")
    assert mcp_token.tokens_configured() == {"claude_code": False, "claude_desktop": True, "other_assistant": False}

    write_database_hashes(session, {"claude_code": OLD})
    app_settings.write_mcp_token("claude_desktop", None, "created")
    assert mcp_token.tokens_configured() == {"claude_code": True, "claude_desktop": False, "other_assistant": False}


def test_accepted_hashes_raises_database_locked_when_locked(session, monkeypatch):
    app_settings.write_mcp_token("claude_desktop", NEW, "created")
    monkeypatch.setattr(db_module, "engine", None)

    with pytest.raises(db_module.DatabaseLocked):
        mcp_token.accepted_hashes()


@pytest.mark.parametrize("raw", ['{"version": 2, "mcp_tokens": "x"}', '{"version": 2, "mcp_tokens": {"claude_desktop": 7}}', "{not json"])
def test_an_unusable_settings_file_falls_back_on_the_database(session, raw):
    write_database_hashes(session, {"claude_desktop": OLD})
    settings = app_settings.settings_path()
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(raw, encoding="utf-8")

    assert mcp_token.accepted_hashes() == [("claude_desktop", OLD)]


def test_adopt_leaves_a_damaged_settings_file_untouched(session):
    """A file that is not JSON may still hold data_dir, the folders and a created entry: no rewrite."""
    write_database_hashes(session, {"claude_desktop": OLD})
    settings = app_settings.settings_path()
    settings.parent.mkdir(parents=True, exist_ok=True)
    damaged = b'{"data_dir": "C:/Comptes perso", "mcp_tokens": {"claude_desktop": {"hash": "' + NEW.encode() + b'", "source": "created"}'
    settings.write_bytes(damaged)

    mcp_token.adopt_database_tokens()

    assert settings.read_bytes() == damaged


def test_adopt_with_nothing_to_copy_does_not_rewrite_the_file(session, monkeypatch):
    write_database_hashes(session, {"claude_desktop": OLD})
    app_settings.write_mcp_token("claude_desktop", NEW, "created")
    before = app_settings.settings_path().read_bytes()
    writes = []
    monkeypatch.setattr(app_settings, "_write_settings", lambda content: writes.append(content))

    mcp_token.adopt_database_tokens()

    assert writes == [] and app_settings.settings_path().read_bytes() == before


# ---- Another assistant than Claude (I-242) ----


def test_the_other_assistant_has_its_own_token(session):
    """Creating, then deleting, the token of the other assistants never touches the Claude ones."""
    desktop = create_token(session, "claude_desktop")
    code = create_token(session, "claude_code")

    other = create_token(session, "other_assistant")

    assert accepted_hashes() == [
        ("claude_code", hash_token(code)),
        ("claude_desktop", hash_token(desktop)),
        ("other_assistant", hash_token(other)),
    ]

    delete_token(session, "other_assistant")

    assert accepted_hashes() == [("claude_code", hash_token(code)), ("claude_desktop", hash_token(desktop))]
    assert tokens_configured() == {"claude_code": True, "claude_desktop": True, "other_assistant": False}
