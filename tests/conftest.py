import os

import pytest
from fastapi.testclient import TestClient
from helpers import make_page

# Loaded before the test modules import config.py: keeps test runs out of LangSmith.
os.environ["LANGSMITH_TRACING"] = "false"

# Imported after the line above, because config.py reads it on import.
from income_tax_agent import api  # noqa: E402
from income_tax_agent.config import Settings, get_settings  # noqa: E402
from income_tax_agent.embeddings import FakeEmbeddings  # noqa: E402
from income_tax_agent.index import build_index  # noqa: E402
from income_tax_agent.ingest.chunkers.fixed import FixedSizeChunker  # noqa: E402

BODY = """    Short title, extent and commencement.
    1. (1) This Act may be called the Income-tax Act, 2025.
    Deduction in respect of health insurance premia.
    2. (1) A deduction of Rs. 25,000 is allowed for health insurance premium."""
CACHES = (get_settings, api.db, api.chat_store, api.question_limits, api.pipeline, api.index_chunks)


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The API (api.py) with fake models, a tiny index and a cap of 2 questions per visitor.
    Chats and limits in memory; set DATABASE_URL and clear api's caches for Postgres."""
    out = build_index(FixedSizeChunker(200, 20), FakeEmbeddings(), Settings(index_dir=tmp_path, _env_file=None),
                      pages=[make_page(1, BODY)])
    monkeypatch.setenv("FAKE_MODELS", "1")
    monkeypatch.setenv("INDEX_DIR", str(tmp_path))
    monkeypatch.setenv("INDEX_NAME", out.name)
    monkeypatch.setenv("MAX_QUESTIONS_PER_VISITOR", "2")
    monkeypatch.setenv("DEV_MODE", "0")  # the local .env may turn it on, which lifts the cap
    monkeypatch.setenv("DATABASE_URL", "")  # chats in memory; Postgres is tested in test_db.py
    for f in CACHES:
        f.cache_clear()
    yield TestClient(api.app)
    for f in CACHES:
        f.cache_clear()
