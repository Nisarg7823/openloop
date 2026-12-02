"""The on-disk checkpointer the CLI uses. Tests use ``InMemorySaver`` directly instead -
this module exists for the one thing ``SqliteSaver.from_conn_string`` can't give us:
passing our own ``serde`` (see ``graph/serde.py``) into the constructor.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

from openloop.graph.serde import make_serializer


@contextmanager
def sqlite_checkpointer(path: Path) -> Iterator[SqliteSaver]:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    try:
        saver = SqliteSaver(conn, serde=make_serializer())
        saver.setup()
        yield saver
    finally:
        conn.close()
