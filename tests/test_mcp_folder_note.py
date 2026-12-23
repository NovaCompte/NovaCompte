"""Claude is told which account folder is open: server instructions, tool answers and refusals."""

import asyncio

import pytest
from mcp.types import CallToolResult, TextContent

import backend.database as db_module
from backend import app_settings, server_mode
from backend.mcp import folder_note
from backend.mcp.server import mcp_server

NOTE = 'Dossier de comptes ouvert : "Comptes perso".'


@pytest.fixture
def db():
    """Create the schema of the isolated database."""
    db_module.init_db(db_module.engine)


@pytest.fixture
def listed(db) -> app_settings.Folder:
    """List the isolated data folder as "Comptes perso" and make it the data folder of the settings file."""
    app_settings.write_data_dir(db_module.DATA_ROOT)
    folder = app_settings.current_folder()
    return app_settings.rename_folder(folder.id, "Comptes perso")


def call(name: str, arguments: dict | None = None):
    """Call a tool through an in-memory MCP client."""
    from mcp import Client

    async def run():
        async with Client(mcp_server) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def test_every_tool_answer_ends_with_the_name_of_the_open_folder(listed):
    result = call("list_accounts")
    assert result.content[-1].text == NOTE


def test_the_structured_result_is_unchanged(db):
    before = call("list_accounts")
    app_settings.write_data_dir(db_module.DATA_ROOT)
    app_settings.rename_folder(app_settings.current_folder().id, "Comptes perso")
    after = call("list_accounts")
    assert after.structured_content == before.structured_content
    assert after.content[:-1] == before.content
    assert after.is_error == before.is_error


def test_a_failing_tool_still_names_the_folder_and_stays_an_error(listed):
    result = call("update_account", {"account_id": 987654, "name": "x"})
    assert result.is_error is True
    assert result.content[-1].text == NOTE


def test_the_note_follows_a_rename_without_a_restart(listed):
    app_settings.rename_folder(listed.id, "Association")
    assert call("list_accounts").content[-1].text == 'Dossier de comptes ouvert : "Association".'


def test_no_note_without_a_listed_folder_nor_in_server_mode(db, monkeypatch):
    before = call("list_accounts")
    assert folder_note.tool_note() is None
    assert folder_note.server_instructions() is None
    assert folder_note.with_folder("Message") == "Message"
    app_settings.write_data_dir(db_module.DATA_ROOT)
    app_settings.rename_folder(app_settings.current_folder().id, "Comptes perso")
    monkeypatch.setattr(server_mode, "enabled", lambda: True)
    after = call("list_accounts")
    assert after.content == before.content
    assert folder_note.folder_label() is None


def test_the_name_is_the_folder_of_the_running_process_not_the_next_one(listed, tmp_path):
    """Between a folder switch and the restart, the tools still serve the old folder: they must name it."""
    other = app_settings.add_folder(tmp_path / "Association", "Association")
    app_settings.open_folder(other.id)  # data_dir now points at the next folder
    assert folder_note.folder_label() == "Comptes perso"
    assert call("list_accounts").content[-1].text == NOTE


def test_no_name_when_the_running_folder_is_not_listed(db, tmp_path):
    """data_dir names a listed folder, but the process runs on an unlisted one: no name rather than a wrong one."""
    app_settings.write_data_dir(tmp_path / "Association")
    assert app_settings.current_folder() is not None
    assert folder_note.folder_label() is None


def test_instructions_name_the_folder(listed):
    assert 'dossier de comptes "Comptes perso"' in folder_note.server_instructions()


def test_refusals_name_the_folder(listed):
    assert folder_note.with_folder("NovaCompte est verrouillé : déverrouillez l'application") == (
        'NovaCompte est verrouillé : déverrouillez l\'application (dossier "Comptes perso")'
    )


def _run(middleware, result):
    async def call_next(ctx):
        return result

    class Ctx:
        method = "tools/call"

    return asyncio.run(middleware(Ctx(), call_next))


def test_the_middleware_handles_a_dictionary_result(listed):
    result = {"content": [{"type": "text", "text": "a"}], "structuredContent": {"k": 1}, "isError": True}
    out = _run(folder_note.FolderNoteMiddleware(), result)
    assert out["content"][-1] == {"type": "text", "text": NOTE}
    assert out["structuredContent"] == {"k": 1} and out["isError"] is True


def test_the_middleware_handles_a_model_result_and_other_methods(listed):
    model = CallToolResult(content=[TextContent(type="text", text="a")])
    out = _run(folder_note.FolderNoteMiddleware(), model)
    assert [c.text for c in out.content] == ["a", NOTE]

    async def call_next(ctx):
        return {"x": 1}

    class Ctx:
        method = "tools/list"

    assert asyncio.run(folder_note.FolderNoteMiddleware()(Ctx(), call_next)) == {"x": 1}
