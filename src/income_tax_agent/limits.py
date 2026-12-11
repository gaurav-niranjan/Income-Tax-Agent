"""Question limits for the public app, so a page reload doesn't reset them.

Two limits over a sliding window: one per visitor (by IP address) and one for all visitors
together, which protects the shared API credit.

- QuestionLimits keeps them in server memory: one server process only, and a restart resets
  them. Fine for the Streamlit app and for local runs.
- PostgresQuestionLimits keeps them in Postgres: shared by every server process (each Lambda
  instance is one) and kept across restarts.
"""

import threading
import time
from collections import defaultdict, deque


class QuestionLimits:
    def __init__(self, per_visitor: int, total: int, window_s: float):
        self.per_visitor, self.total, self.window_s = per_visitor, total, window_s
        self._visitors: dict[str, deque[float]] = defaultdict(deque)  # visitor -> question times
        self._all: deque[float] = deque()
        self._lock = threading.Lock()  # each browser session runs in its own thread

    def _forget_old(self, now: float) -> None:
        cutoff = now - self.window_s
        for times in (self._all, *self._visitors.values()):
            while times and times[0] <= cutoff:
                times.popleft()
        for visitor in [v for v, times in self._visitors.items() if not times]:
            del self._visitors[visitor]

    def left(self, visitor: str, now: float | None = None) -> tuple[int, int]:
        """Questions left in the window: (for this visitor, for all visitors together)."""
        now = time.time() if now is None else now
        with self._lock:
            self._forget_old(now)
            return self.per_visitor - len(self._visitors.get(visitor, ())), self.total - len(self._all)

    def free_again_in(self, visitor: str, now: float | None = None) -> float:
        """Seconds until this visitor's oldest question leaves the window (0 if they have none)."""
        now = time.time() if now is None else now
        with self._lock:
            times = self._visitors.get(visitor)
            return max(0.0, times[0] + self.window_s - now) if times else 0.0

    def record(self, visitor: str, now: float | None = None) -> int:
        """Count one answered question. Returns how many all visitors have used in the window."""
        now = time.time() if now is None else now
        with self._lock:
            self._visitors[visitor].append(now)
            self._all.append(now)
            return len(self._all)


class PostgresQuestionLimits:
    """The same limits in a Postgres table, one row per answered question. Creates the table
    if needed. `pool` is a psycopg ConnectionPool whose rows are dicts (the chat store's)."""

    def __init__(self, pool, per_visitor: int, total: int, window_s: float):
        self.pool, self.per_visitor, self.total, self.window_s = pool, per_visitor, total, window_s
        with pool.connection() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS questions_asked "
                "(visitor TEXT NOT NULL, asked_at TIMESTAMPTZ NOT NULL)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS questions_asked_at_idx ON questions_asked (asked_at)")

    def _query(self, sql: str, *params) -> dict:
        with self.pool.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def left(self, visitor: str, now: float | None = None) -> tuple[int, int]:
        """Questions left in the window: (for this visitor, for all visitors together)."""
        now = time.time() if now is None else now
        row = self._query(
            "SELECT count(*) FILTER (WHERE visitor = %s) AS mine, count(*) AS everyone "
            "FROM questions_asked WHERE asked_at > to_timestamp(%s)",
            visitor, now - self.window_s,
        )
        return self.per_visitor - row["mine"], self.total - row["everyone"]

    def free_again_in(self, visitor: str, now: float | None = None) -> float:
        """Seconds until this visitor's oldest question leaves the window (0 if they have none)."""
        now = time.time() if now is None else now
        row = self._query(
            "SELECT extract(epoch FROM min(asked_at)) AS oldest FROM questions_asked "
            "WHERE visitor = %s AND asked_at > to_timestamp(%s)",
            visitor, now - self.window_s,
        )
        return max(0.0, float(row["oldest"]) + self.window_s - now) if row["oldest"] is not None else 0.0

    def record(self, visitor: str, now: float | None = None) -> int:
        """Count one answered question. Returns how many all visitors have used in the window."""
        now = time.time() if now is None else now
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO questions_asked VALUES (%s, to_timestamp(%s))", (visitor, now))
            # Rows that left the window are never needed again.
            conn.execute("DELETE FROM questions_asked WHERE asked_at <= to_timestamp(%s)", (now - self.window_s,))
            return conn.execute(
                "SELECT count(*) AS n FROM questions_asked WHERE asked_at > to_timestamp(%s)",
                (now - self.window_s,),
            ).fetchone()["n"]
