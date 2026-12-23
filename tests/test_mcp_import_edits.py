"""import_commit: the per-line corrections are checked like the Import page's, and a token commits once."""

import asyncio

from mcp import Client
from sqlmodel import Session, select

from backend.mcp.server import mcp_server
from backend.models import Transaction
from tests.test_mcp_tools_write import call, db, fails, make_account, make_category, ok  # noqa: F401


def analyze(tmp_path, account_id: int, count: int = 1) -> str:
    """Write a bank QIF of count lines and analyze it; return the token."""
    path = tmp_path / "releve.qif"
    records = "".join(f"D09/04/2026\nT-{100 + i},00\nPBOUTIQUE {i}\n^\n" for i in range(count))
    path.write_text("!Type:Bank\n" + records, encoding="utf-8")
    return ok("import_analyze", {"file_path": str(path), "account_id": account_id})["token"]


def stored(session: Session) -> list[Transaction]:
    session.expire_all()
    return list(session.exec(select(Transaction)).all())


def test_edits_with_a_misspelled_or_mistyped_field_import_nothing(db, tmp_path):
    """"categoryid" was dropped in silence and the file imported without the category asked for."""
    account = make_account(db)
    token = analyze(tmp_path, account.id)

    assert "categoryid" in fails("import_commit", {"token": token, "edits": [{"position": 0, "categoryid": 1}]})
    assert "memo" in fails("import_commit", {"token": token, "edits": [{"position": 0, "memo": 5}]})
    assert stored(db) == []


def test_valid_edits_are_applied(db, tmp_path):
    account = make_account(db)
    category = make_category(db, "Courses")
    token = analyze(tmp_path, account.id)

    ok("import_commit", {"token": token, "edits": [{"position": 0, "category_id": category.id, "memo": "m"}]})

    assert [(t.category_id, t.memo) for t in stored(db)] == [(category.id, "m")]


def test_concurrent_commits_of_one_token_import_the_file_once(db, tmp_path):
    """A retried call used to import the file again, then report an unknown token."""
    account = make_account(db)
    token = analyze(tmp_path, account.id, count=200)

    async def run():
        async with Client(mcp_server) as client:
            return await asyncio.gather(*[client.call_tool("import_commit", {"token": token}) for _ in range(3)])

    results = asyncio.run(run())

    assert sorted(result.is_error for result in results) == [False, True, True]
    assert len(stored(db)) == 200
