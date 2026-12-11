"""Chats and question limits saved in Postgres, with fake models. Needs a database, else
skipped (CI starts one):
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
"""

import hashlib
import os
import time
import uuid

import pytest
from helpers import answered

from income_tax_agent import api
from income_tax_agent.chats import PostgresChats, connect
from income_tax_agent.limits import PostgresQuestionLimits

URL = os.environ.get("TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
# How api.visitor_id stores the test client (its address is "testclient").
TEST_CLIENT_VISITOR = hashlib.sha256(b"testclient").hexdigest()[:16]


def delete(pool, table: str, column: str, values: list[str]) -> None:
    with pool.connection() as conn:
        conn.execute(f"DELETE FROM {table} WHERE {column} = ANY(%s)", (values,))


@needs_db
def test_chats_in_postgres():
    """Two servers (each Lambda instance is one) see the same chats; old chats are deleted."""
    one, two = connect(URL), connect(URL)
    thread, other, old = uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex
    try:
        a = PostgresChats(one, keep_days=30)
        b = PostgresChats(two, keep_days=30)  # the table exists already: harmless
        for n in range(4):
            a.add(thread, {"question": f"q{n}", "sources": [{"chunk_id": "x:000001", "cited": True}]})
        assert [t["question"] for t in b.turns(thread)] == ["q0", "q1", "q2", "q3"]
        assert [t["question"] for t in b.turns(thread, last=2)] == ["q2", "q3"]  # oldest first
        assert b.turns(thread, last=0) == [] and b.turns(other) == []
        assert b.turns(thread)[0]["sources"] == [{"chunk_id": "x:000001", "cited": True}]  # JSON back as is

        with one.connection() as conn:  # a chat from 31 days ago
            conn.execute("INSERT INTO chat_turns (thread_id, asked_at, turn) "
                         "VALUES (%s, now() - interval '31 days', '{}')", (old,))
        a.add(thread, {"question": "q4"})  # any insert deletes the old ones
        assert b.turns(old) == [] and len(b.turns(thread)) == 5
    finally:
        delete(one, "chat_turns", "thread_id", [thread, other, old])
        one.close()
        two.close()


@needs_db
def test_limits_shared_between_servers():
    """Two servers count the same questions."""
    one, two = connect(URL), connect(URL)
    visitor, other = uuid.uuid4().hex, uuid.uuid4().hex
    try:
        a = PostgresQuestionLimits(one, per_visitor=2, total=1000, window_s=3600)
        b = PostgresQuestionLimits(two, per_visitor=2, total=1000, window_s=3600)  # table exists: harmless
        assert a.left(visitor)[0] == 2 and a.free_again_in(visitor) == 0
        everyone = a.left(visitor)[1]
        a.record(visitor)
        b.record(visitor)
        assert a.left(visitor) == (0, everyone - 2)
        assert b.left(other) == (2, everyone - 2)  # other visitors keep theirs
        assert 3590 < b.free_again_in(visitor) <= 3600
        assert a.left(visitor, now=time.time() + 3601)[0] == 2  # the window has passed
    finally:
        delete(one, "questions_asked", "visitor", [visitor, other])
        one.close()
        two.close()


@needs_db
def test_api_reloads_a_chat_from_postgres(client, monkeypatch):
    """The API's whole path with Postgres: follow-up, reload after a restart, the limit."""
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("MAX_QUESTIONS_PER_VISITOR", "1000")
    thread = uuid.uuid4().hex
    restart = (api.db, api.chat_store, api.question_limits, api.pipeline, api.index_chunks)
    try:
        for f in (api.get_settings, *restart):
            f.cache_clear()
        body = {"thread_id": thread, "mode": "bm25"}
        answered(client.post("/api/ask", json={**body, "question": "health insurance deduction"}))
        left = answered(client.post("/api/ask", json={**body, "question": "and the limit?"}))["questions_left"]
        api.db().close()
        for f in restart:  # the "restart": new connections, nothing cached
            f.cache_clear()

        turns = client.get(f"/api/chat/{thread}").json()["turns"]
        assert [t["standalone_question"] for t in turns] == [None, "health insurance deduction and the limit?"]
        assert turns[0]["sources"][0]["text"] and turns[1]["answer"].startswith("Fake answer")
        assert client.get("/api/config").json()["limits"]["questions_left"] == left
    finally:
        delete(api.db(), "chat_turns", "thread_id", [thread])
        delete(api.db(), "questions_asked", "visitor", [TEST_CLIENT_VISITOR])
        api.db().close()
