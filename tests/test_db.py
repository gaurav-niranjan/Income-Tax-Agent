"""Chats saved in Postgres, with fake models. Needs a database, else skipped (CI starts one):
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
"""

import os
import uuid

import pytest
from helpers import make_page

from income_tax_agent.config import Settings
from income_tax_agent.embeddings import FakeEmbeddings
from income_tax_agent.graph.build import build_graph, postgres_checkpointer
from income_tax_agent.index import build_index
from income_tax_agent.ingest.chunkers.fixed import FixedSizeChunker
from income_tax_agent.llm import FakeLLM
from income_tax_agent.retrieval.retriever import Hit, Retriever

URL = os.environ.get("TEST_DATABASE_URL", "")


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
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
