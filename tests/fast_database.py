"""Make the scratch databases of the tests skip the wait for the physical disk. Importing it is enough.

A commit normally waits until the disk has really written it, about 15 ms: it protects the data
from a power cut only. The suite makes tens of thousands of commits, and with several processes
they queue on the same disk, for pauses of ten seconds and more that also broke the time limits
of the browser tests. SQLite behaves the same otherwise: transactions, locks and rollbacks are
untouched. Only connections opened by a SQLAlchemy engine are concerned, never the product code.
"""

from sqlalchemy import event
from sqlalchemy.engine import Engine


@event.listens_for(Engine, "connect")
def _skip_disk_wait(connection, _record) -> None:
    """Turn the disk wait off on each new connection."""
    connection.execute("PRAGMA synchronous = OFF")
