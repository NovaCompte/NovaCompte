"""Database sessions for MCP tool calls."""

from contextlib import contextmanager
from typing import Iterator

from sqlmodel import Session

from backend import database


@contextmanager
def tool_session() -> Iterator[Session]:
    """Open a short Session for one MCP tool call.

    database.engine is looked up at call time so tests can swap the engine. Raises
    DatabaseLocked when the application is locked (no engine). The session counts as active
    (database.track_session) until the tool call is done with it.
    """
    with database.track_session():
        active_engine = database.engine
        if active_engine is None:
            raise database.DatabaseLocked()
        with Session(active_engine) as session:
            yield session
