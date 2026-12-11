"""Chats and question limits saved in Postgres, with fake models. Needs a database, else
skipped (CI starts one):
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
"""

import hashlib
import os
import time
import uuid

import pytest
from helpers import make_page

from income_tax_agent import api
from income_tax_agent.config import Settings
from income_tax_agent.embeddings import FakeEmbeddings
from income_tax_agent.graph.build import build_graph, postgres_checkpointer
from income_tax_agent.index import build_index
from income_tax_agent.ingest.chunkers.fixed import FixedSizeChunker
from income_tax_agent.limits import PostgresQuestionLimits
from income_tax_agent.llm import FakeLLM
from income_tax_agent.retrieval.retriever import Hit, Retriever

URL = os.environ.get("TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
# How api.visitor_id stores the test client (its address is "testclient").
TEST_CLIENT_VISITOR = hashlib.sha256(b"testclient").hexdigest()[:16]


@needs_db
def test_chat_survives_a_restart(tmp_path):
    settings = Settings(index_dir=tmp_path, _env_file=None)
    body = "    Deduction in respect of health insurance premia.\n    2. (1) A deduction of Rs. 25,000 is allowed."
    out = build_index(FixedSizeChunker(200, 20), FakeEmbeddings(), settings, pages=[make_page(1, body)])
    retriever = Retriever(out.name, FakeEmbeddings(), settings)
    thread, other = uuid.uuid4().hex, uuid.uuid4().hex

    def config(thread_id):
        return {"configurable": {"thread_id": thread_id}}

    def ask(saver, question, thread_id):
        graph = build_graph(retriever, FakeLLM(), checkpointer=saver, history_turns=3)
        return graph.invoke({"question": question, "mode": "bm25", "k": 2}, config=config(thread_id))

    before = postgres_checkpointer(URL)
    ask(before, "health insurance deduction", thread)
    before.conn.close()  # the "restart": a new saver with its own connections

    after = postgres_checkpointer(URL)  # setup() again: must be harmless
    try:
        saved = build_graph(retriever, FakeLLM(), checkpointer=after).get_state(config(thread)).values
        assert saved["history"][0]["question"] == "health insurance deduction"
        assert saved["hits"] and all(isinstance(h, Hit) for h in saved["hits"])  # dataclasses load back

        # FakeLLM's rewrite puts the previous question in front of the follow-up.
        assert ask(after, "and the limit?", thread)["standalone_question"] == "health insurance deduction and the limit?"
        assert ask(after, "and the limit?", other)["standalone_question"] == "and the limit?"
    finally:
        after.delete_thread(thread)
        after.delete_thread(other)
        after.conn.close()


@needs_db
def test_limits_shared_between_servers():
    """Two servers (each Lambda instance is one) count the same questions."""
    one, two = postgres_checkpointer(URL), postgres_checkpointer(URL)
    visitor, other = uuid.uuid4().hex, uuid.uuid4().hex
    try:
        a = PostgresQuestionLimits(one.conn, per_visitor=2, total=1000, window_s=3600)
        b = PostgresQuestionLimits(two.conn, per_visitor=2, total=1000, window_s=3600)  # table exists: harmless
        assert a.left(visitor)[0] == 2 and a.free_again_in(visitor) == 0
        everyone = a.left(visitor)[1]
        a.record(visitor)
        b.record(visitor)
        assert a.left(visitor) == (0, everyone - 2)
        assert b.left(other) == (2, everyone - 2)  # other visitors keep theirs
        assert 3590 < b.free_again_in(visitor) <= 3600
        assert a.left(visitor, now=time.time() + 3601)[0] == 2  # the window has passed
    finally:
        with one.conn.connection() as conn:
            conn.execute("DELETE FROM questions_asked WHERE visitor = ANY(%s)", ([visitor, other],))
        one.conn.close()
        two.conn.close()


@needs_db
def test_api_reloads_a_chat_from_postgres(client, monkeypatch):
    """The API's whole path with Postgres: follow-up, reload after a restart, the limit."""
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("MAX_QUESTIONS_PER_VISITOR", "1000")
    thread = uuid.uuid4().hex
    try:
        for f in (api.get_settings, api.chat_memory, api.question_limits, api.pipeline):
            f.cache_clear()
        body = {"thread_id": thread, "mode": "bm25"}
        client.post("/api/ask", json={**body, "question": "health insurance deduction"})
        left = client.post("/api/ask", json={**body, "question": "and the limit?"}).json()["questions_left"]
        api.chat_memory().conn.close()
        for f in (api.chat_memory, api.question_limits, api.pipeline):  # the "restart"
            f.cache_clear()

        turns = client.get(f"/api/chat/{thread}").json()["turns"]
        assert [t["standalone_question"] for t in turns] == [None, "health insurance deduction and the limit?"]
        assert turns[0]["sources"] and turns[1]["answer"].startswith("Fake answer")
        assert client.get("/api/config").json()["limits"]["questions_left"] == left
    finally:
        api.chat_memory().delete_thread(thread)
        with api.chat_memory().conn.connection() as conn:
            conn.execute("DELETE FROM questions_asked WHERE visitor = %s", (TEST_CLIENT_VISITOR,))
        api.chat_memory().conn.close()
