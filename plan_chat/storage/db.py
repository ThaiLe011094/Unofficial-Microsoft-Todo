import sqlite3
import threading
from pathlib import Path

_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# Columns added after the first release. Applied with ALTER TABLE so an existing local
# database keeps its data (pulled tasks, chat history) instead of being recreated.
_ADDED_COLUMNS = [
    ("lists", "wellknown_list_name", "TEXT"),
    ("tasks", "importance", "TEXT NOT NULL DEFAULT 'normal'"),
    ("tasks", "completed_at", "TEXT"),
]


class LockedConnection(sqlite3.Connection):
    """A connection shared by the UI thread and worker threads. Every store wraps its
    statements in `lock` so statements and commits from different threads never
    interleave on the same connection."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lock = threading.RLock()

    def close(self) -> None:
        with self.lock:  # never close under a statement another thread is running
            super().close()


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, declaration in _ADDED_COLUMNS:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
    conn.commit()


def get_connection(db_path: Path | str) -> LockedConnection:
    conn = sqlite3.connect(db_path, check_same_thread=False, factory=LockedConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_SCHEMA_PATH.read_text())
    _migrate(conn)
    return conn
