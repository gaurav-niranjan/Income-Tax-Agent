"""Saved chats: one record per answered question, with only what can't be rebuilt.

A record holds the question, the answer, what was searched and cited, and the sources as
chunk ids. The chunk text is in the index files, so the API looks it up when a chat is shown
again (api.py). Follow-ups need only the last few questions and answers, read back from here.

- MemoryChats keeps them in this process: lost on restart. For local runs and tests.
- PostgresChats keeps them in one Postgres table, shared by every server process, and
  deletes chats older than `keep_days`.
"""

import threading
from collections import defaultdict

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


def connect(url: str) -> ConnectionPool:
    """A small pool of Postgres connections, shared by the chats and the question limits.
    Small, because each Lambda instance answers one request at a time."""
    return ConnectionPool(
        url,
        min_size=1,
        max_size=4,
        open=True,
        check=ConnectionPool.check_connection,  # test a connection before use: Neon closes idle ones
        # prepare_threshold=0: Neon's pooled URL can't keep prepared statements.
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )


def _last(records: list[dict], last: int | None) -> list[dict]:
    return records if last is None else records[-last:] if last > 0 else []


class MemoryChats:
    def __init__(self):
        self._chats: dict[str, list[dict]] = defaultdict(list)
        self._lock = threading.Lock()  # requests run in threads

    def add(self, thread_id: str, record: dict) -> None:
        with self._lock:
            self._chats[thread_id].append(record)

    def turns(self, thread_id: str, last: int | None = None) -> list[dict]:
        """The chat's records, oldest first; only the `last` few if given."""
        with self._lock:
            return list(_last(self._chats.get(thread_id, []), last))


class PostgresChats:
    """Creates its table if needed. `pool` comes from connect()."""

    def __init__(self, pool: ConnectionPool, keep_days: int):
        self.pool, self.keep_days = pool, keep_days
        with pool.connection() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS chat_turns ("
                "id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "
                "thread_id TEXT NOT NULL, "
                "asked_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
                "turn JSONB NOT NULL)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS chat_turns_thread_idx ON chat_turns (thread_id, id)")
            conn.execute("CREATE INDEX IF NOT EXISTS chat_turns_asked_at_idx ON chat_turns (asked_at)")

    def add(self, thread_id: str, record: dict) -> None:
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO chat_turns (thread_id, turn) VALUES (%s, %s)", (thread_id, Jsonb(record)))
            # Cheap with the index, so done on every insert instead of a scheduled job.
            conn.execute("DELETE FROM chat_turns WHERE asked_at < now() - make_interval(days => %s)",
                         (self.keep_days,))

    def turns(self, thread_id: str, last: int | None = None) -> list[dict]:
        """The chat's records, oldest first; only the `last` few if given."""
        if last is not None and last <= 0:
            return []
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT turn FROM (SELECT id, turn FROM chat_turns WHERE thread_id = %s "
                "ORDER BY id DESC LIMIT %s) t ORDER BY id",
                (thread_id, last),  # LIMIT NULL = no limit
            ).fetchall()
        return [row["turn"] for row in rows]
