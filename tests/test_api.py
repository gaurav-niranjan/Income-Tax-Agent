"""The HTTP API with fake models and a tiny index (no keys, no downloads, no database).
The `client` fixture is in conftest.py; test_db.py runs it with Postgres."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from income_tax_agent import api
from income_tax_agent.config import get_settings
from income_tax_agent.llm import FakeLLM, QuotaExhausted


def ask(client, question: str, thread_id: str, **search):
    return client.post("/api/ask", json={"question": question, "thread_id": thread_id, **search})


def test_config_gives_defaults_and_questions_left(client):
    r = client.get("/api/config")
    assert r.status_code == 200
    data = r.json()
    assert data["model"] == "fake"
    assert data["defaults"]["index"] == data["indexes"][0]["name"]
    assert data["limits"]["questions_left"] == 2


def test_answer_with_sources(client):
    r = ask(client, "health insurance premium deduction", uuid.uuid4().hex, mode="bm25")
    assert r.status_code == 200
    data = r.json()
    assert data["answer"].startswith("Fake answer") and not data["refused"]
    assert data["citations"] and data["unsupported_citations"] == []
    assert any(s["cited"] for s in data["sources"])
    assert data["search"]["mode"] == "bm25"
    assert data["questions_left"] == 1
    assert "debug" not in data  # dev mode only


def test_follow_up_and_reload_chat(client):
    thread, other = uuid.uuid4().hex, uuid.uuid4().hex
    ask(client, "health insurance deduction", thread)
    # FakeLLM's rewrite puts the previous question in front of the follow-up.
    follow_up = ask(client, "and the limit?", thread).json()
    assert follow_up["standalone_question"] == "health insurance deduction and the limit?"

    turns = client.get(f"/api/chat/{thread}").json()["turns"]
    assert [t["question"] for t in turns] == ["health insurance deduction", "and the limit?"]
    assert turns[1] == {k: v for k, v in follow_up.items() if k != "questions_left"}
    assert turns[1]["sources"] and turns[1]["sources"][0]["text"]  # text filled in from the index
    assert client.get(f"/api/chat/{other}").json() == {"turns": []}


def test_saved_record_is_small(client):
    """Only what can't be rebuilt is saved: sources as chunk ids, not their text."""
    thread = uuid.uuid4().hex
    shown = ask(client, "health insurance deduction", thread).json()
    [saved] = api.chat_store().turns(thread)
    assert saved["sources"] and all(s.keys() == {"chunk_id", "cited", "neighbour"} for s in saved["sources"])
    assert {k: v for k, v in saved.items() if k != "sources"} == {
        k: v for k, v in shown.items() if k not in ("sources", "questions_left")}


def test_visitor_limit(client):
    thread = uuid.uuid4().hex
    assert ask(client, "health insurance", thread).status_code == 200
    assert ask(client, "health insurance", thread).status_code == 200
    r = ask(client, "health insurance", thread)
    assert r.status_code == 429
    assert "2 questions per 24 hours" in r.json()["detail"]
    assert int(r.headers["Retry-After"]) > 0
    # Another visitor (a different IP behind the proxy) still has questions.
    other = client.post("/api/ask", json={"question": "health insurance", "thread_id": thread},
                        headers={"X-Forwarded-For": "203.0.113.7"})
    assert other.status_code == 200


def test_visitor_ip_from_cloudfront(client):
    """Behind CloudFront the visitor is CloudFront-Viewer-Address, not the faked X-Forwarded-For."""
    def visitor(**headers):
        return api.visitor_id(type("R", (), {"headers": headers, "client": None})())

    real = visitor(**{"cloudfront-viewer-address": "198.51.100.7:51234", "x-forwarded-for": "203.0.113.1"})
    assert real == visitor(**{"cloudfront-viewer-address": "198.51.100.7:40000"})  # the port doesn't matter
    assert real != visitor(**{"cloudfront-viewer-address": "198.51.100.8:51234"})
    assert visitor(**{"cloudfront-viewer-address": "2001:db8::1:443"}) == visitor(**{"x-forwarded-for": "2001:db8::1"})


def test_ai_failure_is_a_plain_error_and_not_counted(client, monkeypatch):
    def fail(self, system, user):
        raise QuotaExhausted("no credit")

    monkeypatch.setattr(FakeLLM, "complete", fail)
    r = ask(client, "health insurance", uuid.uuid4().hex, expand=False)
    assert r.status_code == 503
    assert "credit is used up" in r.json()["detail"]
    assert client.get("/api/config").json()["limits"]["questions_left"] == 2


@pytest.mark.parametrize("body", [
    {"question": "   ", "thread_id": "a" * 32},  # blank question
    {"question": "x" * 501, "thread_id": "a" * 32},  # too long
    {"question": "tax", "thread_id": "../etc"},  # not a thread id
    {"question": "tax", "thread_id": "a" * 32, "mode": "magic"},
])
def test_bad_requests_are_rejected(client, body):
    assert client.post("/api/ask", json=body).status_code == 422


def test_unknown_index(client):
    assert ask(client, "tax", uuid.uuid4().hex, index="nope").status_code == 404


def test_requests_arriving_together_build_the_pipeline_once(client):
    """The page loads with two requests at once. Both used to open the same Chroma index at the
    same time, which made Chroma fail (500)."""
    with ThreadPoolExecutor(8) as pool:
        built = list(pool.map(lambda _: api.pipeline(get_settings().index_name), range(8)))
    assert all(b is built[0] for b in built)
