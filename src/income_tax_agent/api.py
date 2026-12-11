"""HTTP API for the web page. The Next.js page calls it; later it runs on AWS Lambda.

    GET  /api/config             search defaults, indexes, model, questions left
    POST /api/ask                answer one question in a chat, streamed (see ask())
    GET  /api/chat/{thread_id}   every finished turn of a chat, to redraw it after a reload

Run locally:  uv run uvicorn income_tax_agent.api:app --reload
then try each endpoint at http://localhost:8000/docs.

The page makes up each chat's thread id (a random UUID) and keeps it in the browser, so a
reload finds the chat again. With DATABASE_URL set, chats and question limits are kept in
Postgres, so every server process (each Lambda instance) sees the same ones. Without it,
they are kept in this process's memory. A chat is saved as one small record per question
(chats.py); the graph itself keeps nothing between questions.
"""

import hashlib
import json
import logging
import math
import queue
import threading
import time
from functools import cache, wraps
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from income_tax_agent.chats import MemoryChats, PostgresChats, connect
from income_tax_agent.config import get_settings
from income_tax_agent.graph.build import build_graph
from income_tax_agent.index import available_indexes, index_label, load_chunks
from income_tax_agent.limits import PostgresQuestionLimits, QuestionLimits
from income_tax_agent.llm import (
    NotRetryable,
    QuotaExhausted,
    get_expand_llm,
    get_llm,
    record_llm_calls,
)
from income_tax_agent.retrieval.retriever import Retriever

log = logging.getLogger(__name__)

THREAD_ID = r"^[A-Za-z0-9-]{8,64}$"  # e.g. the browser's crypto.randomUUID()

_build_lock = threading.RLock()


def shared(f):
    """Build once, then reuse, also when requests arrive together. Requests run in threads and
    functools.cache alone lets two of them build at the same time: the page loads with two
    requests at once, and two threads opening the same Chroma index made Chroma fail."""
    cached = cache(f)

    @wraps(f)
    def get(*args):
        with _build_lock:  # re-entrant: chat_store() calls db()
            return cached(*args)

    get.cache_clear = cached.cache_clear  # for tests
    return get


@shared
def db():
    """The Postgres connections (DATABASE_URL), shared by the chats and the limits."""
    return connect(get_settings().database_url)


@shared
def chat_store():
    settings = get_settings()
    return PostgresChats(db(), settings.chat_keep_days) if settings.database_url else MemoryChats()


@shared
def question_limits():
    settings = get_settings()
    args = (settings.max_questions_per_visitor, settings.max_questions_total, settings.question_window_hours * 3600)
    return PostgresQuestionLimits(db(), *args) if settings.database_url else QuestionLimits(*args)


@shared
def pipeline(index_name: str):
    """The answer graph for one index and the answer model's name. Loaded on first use,
    shared by all requests."""
    settings = get_settings()
    llm = get_llm(settings, cache=False)  # answers vary; a cached bad one would stick for everyone
    graph = build_graph(Retriever(index_name, settings=settings), llm, get_expand_llm(settings))
    return graph, llm.model_name


@shared
def index_chunks(index_name: str) -> dict:
    """chunk_id -> chunk, to show saved sources. Only the chunks file: no search store, no
    model. Empty if the index is gone; its sources then show as none."""
    if index_name not in available_indexes(get_settings()):
        return {}
    return {c.chunk_id: c for c in load_chunks(index_name, get_settings())}


def visitor_id(request: Request) -> str:
    """A hash of the visitor's IP address (the limits store it, so not the IP itself).

    On AWS, CloudFront puts the IP it saw in CloudFront-Viewer-Address ("ip:port"); only
    CloudFront can reach the API there, so that header can be trusted. Elsewhere, behind some
    other proxy, the first X-Forwarded-For entry, which a client could fake; the cap for all
    visitors still holds. Locally, the connection's address."""
    viewer = request.headers.get("cloudfront-viewer-address", "").rpartition(":")[0]  # IPv6 has colons too
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = viewer or forwarded or (request.client.host if request.client else "local")
    return hashlib.sha256(ip.encode()).hexdigest()[:16]


def wait_text(seconds: float) -> str:
    hours, minutes = divmod(math.ceil(seconds / 60), 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def check_limits(visitor: str) -> int:
    """Questions this visitor has left. Raises 429 when they or all visitors together have none."""
    settings, limits = get_settings(), question_limits()
    mine, everyone = limits.left(visitor)
    if everyone <= 0:
        raise HTTPException(429, "The demo has reached its question limit for now. Please try again later.")
    if mine <= 0:
        wait = limits.free_again_in(visitor)
        raise HTTPException(
            429,
            f"This demo allows {settings.max_questions_per_visitor} questions per "
            f"{settings.question_window_hours:g} hours. You can ask again in {wait_text(wait)}.",
            headers={"Retry-After": str(math.ceil(wait))},
        )
    return mine


def error_response(e: Exception) -> tuple[int, str]:
    if isinstance(e, QuotaExhausted):
        return 503, "The AI model's usage credit is used up. Please try again later."
    if isinstance(e, NotRetryable):
        return 502, f"The AI model rejected the request: {e}"
    # Rate limits are retried with backoff first; if we still fail, the API is busy.
    return 503, "The AI service is busy right now. Please try again in a minute."


def record(state: dict, index_name: str) -> dict:
    """What is saved of one answered question. The sources are chunk ids only: their text is
    in the index files. A record is about 1 KB; with the text it would be about 14 KB."""
    cited = set(state["citations"])
    return {
        "question": state["question"],
        # Set when a follow-up was rewritten, so the reader sees what was actually searched.
        "standalone_question": (
            state["standalone_question"] if state["standalone_question"] != state["question"] else None
        ),
        "answer": state["answer"],
        "refused": state["refused"],
        "citations": state["citations"],
        # Cited but not retrieved: a sign the model used outside knowledge.
        "unsupported_citations": state["unsupported_citations"],
        "extra_queries": state.get("queries", [])[1:],  # [0] is the question itself
        "search": {key: state.get(key) for key in ("mode", "neighbours", "expand", "rerank")},
        "index": index_name,
        "sources": [
            {"chunk_id": h.chunk.chunk_id, "cited": bool(cited & set(h.chunk.sections)),
             "neighbour": h.neighbour_of is not None}
            for h in state["hits"]
        ],
    }


def shown(rec: dict) -> dict:
    """A saved record as the page shows it: each source with its text, from the index."""
    chunks = index_chunks(rec["index"])
    sources = [
        {"sections": c.sections, "section_titles": c.section_titles, "pages": c.pages, "text": c.text,
         "cited": s["cited"], "neighbour": s["neighbour"]}
        for s in rec["sources"]
        if (c := chunks.get(s["chunk_id"]))
    ]
    return {**rec, "sources": sources}


def debug_info(state: dict, steps: list[dict], calls: list[dict]) -> dict:
    """Dev mode only: timings, LLM calls (with prompts) and the ranked search results."""
    return {
        "total_ms": sum(s["ms"] for s in steps),
        "steps": steps,
        "llm_calls": calls,
        "errors": {k: state[k] for k in ("rewrite_error", "expand_error") if state.get(k)},
        "hits": [
            {"rank": h.rank, "score": round(h.score, 4), "chunk_id": h.chunk.chunk_id,
             "neighbour_of": h.neighbour_of}
            for h in state["hits"]
        ],
    }


class AskRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    thread_id: str = Field(pattern=THREAD_ID)
    # Search settings. Unset = the server's defaults (GET /api/config).
    mode: Literal["dense", "bm25", "hybrid"] | None = None
    neighbours: bool | None = None
    expand: bool | None = None
    rerank: bool | None = None
    index: str | None = None


app = FastAPI(title="Income-tax Act Q&A")
if origins := [o.strip() for o in get_settings().cors_origins.split(",") if o.strip()]:
    # x-amz-content-sha256: the page sends it for CloudFront (web/lib/api.ts).
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
                       allow_headers=["content-type", "x-amz-content-sha256"])


@app.get("/api/config")
def config(request: Request) -> dict:
    """What the page needs before the first question. Also loads the default index, so the
    first question doesn't wait for it."""
    settings = get_settings()
    _, model = pipeline(settings.index_name)
    return {
        "model": model,
        "dev_mode": settings.dev_mode,
        "defaults": {
            "mode": settings.answer_mode,
            "neighbours": settings.answer_neighbours,
            "expand": settings.expand_queries,
            "rerank": settings.rerank,
            "index": settings.index_name,
        },
        "indexes": [{"name": n, "label": index_label(n, settings)} for n in available_indexes(settings)],
        "limits": {
            "per_visitor": settings.max_questions_per_visitor,
            "window_hours": settings.question_window_hours,
            # None in dev mode: no limit.
            "questions_left": None if settings.dev_mode else question_limits().left(visitor_id(request))[0],
        },
    }


@app.post("/api/ask")
def ask(body: AskRequest, request: Request) -> StreamingResponse:
    """Answer one question. Earlier turns of the same thread_id are used to read a follow-up.

    Problems found before answering (bad index, question limit) are ordinary HTTP errors.
    Then the reply streams, one JSON object per line, as the answer is worked out:

        {"type": "step", "step": "rewrite"}    a step finished: rewrite, expand, retrieve, ...
        {"type": "token", "text": "Under"}     a piece of the answer, as the model writes it
        {"type": "done", "turn": {...}}        the finished turn, as GET /api/chat shows it
        {"type": "error", "detail": "..."}     the AI service failed; nothing was saved

    The streamed tokens are the model's raw text. The turn in "done" is the cleaned answer
    (excerpt references removed), which replaces them.
    """
    settings = get_settings()
    index_name = body.index or settings.index_name
    if index_name not in available_indexes(settings):
        raise HTTPException(404, f"Unknown index: {index_name}")
    visitor = None if settings.dev_mode else visitor_id(request)  # dev mode: no limit
    left = check_limits(visitor) if visitor else None
    graph, _ = pipeline(index_name)
    chats = chat_store()
    inputs = {
        "question": body.question,
        # The earlier turns that a follow-up is read with (the rewrite step).
        "history": [{"question": t["question"], "answer": t["answer"]}
                    for t in chats.turns(body.thread_id, last=settings.history_turns)],
        "mode": body.mode or settings.answer_mode,
        "k": settings.answer_k,
        "neighbours": settings.answer_neighbours if body.neighbours is None else body.neighbours,
        "expand": settings.expand_queries if body.expand is None else body.expand,
        "rerank": settings.rerank if body.rerank is None else body.rerank,
    }
    # The answer is worked out in its own thread, which puts events on this queue. The LLM call
    # log (record_llm_calls) needs one thread for the whole run, and a reader who leaves early
    # doesn't stop it: the answer is still saved and counted.
    events: queue.Queue = queue.Queue()
    threading.Thread(target=answer, args=(graph, inputs, body.thread_id, index_name, visitor, left, events),
                     daemon=True).start()

    def lines():
        while (event := events.get()) is not None:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


def answer(graph, inputs: dict, thread_id: str, index_name: str, visitor: str | None, left: int | None,
           events: queue.Queue) -> None:
    """Run the graph, put its events on the queue, save the turn. Ends with None."""
    settings = get_settings()
    steps, last, state = [], time.perf_counter(), {}
    try:
        with record_llm_calls() as calls:
            # "values": the whole state after each step; the last one is the result.
            # "updates": once per finished step, so the time between them is that step's.
            # "messages": the tokens of every LangChain model call; only the answer's are sent.
            for mode, chunk in graph.stream(inputs, stream_mode=["values", "updates", "messages"]):
                if mode == "values":
                    state = chunk
                elif mode == "messages":
                    token, meta = chunk
                    if meta.get("langgraph_node") == "generate" and token.text:
                        events.put({"type": "token", "text": token.text})
                else:
                    step, now = next(iter(chunk)), time.perf_counter()
                    steps.append({"step": step, "ms": round((now - last) * 1000)})
                    last = now
                    for call in calls:
                        call.setdefault("step", step)  # calls made since the previous step
                    events.put({"type": "step", "step": step})
        rec = record(state, index_name)
        chat_store().add(thread_id, rec)
        out = shown(rec)
        if settings.dev_mode:
            out["debug"] = debug_info(state, steps, calls)
        if visitor:  # count answered questions only
            used = question_limits().record(visitor)
            # For the owner, in the server log (CloudWatch on Lambda).
            print(f"[usage] {used}/{settings.max_questions_total} questions in the last "
                  f"{settings.question_window_hours:g} hours (all visitors) · visitor {visitor[:8]}", flush=True)
            out["questions_left"] = left - 1
        events.put({"type": "done", "turn": out})
    except Exception as e:  # the AI service failed: say so plainly; the log has the details
        log.exception("Answering failed")
        status, detail = error_response(e)
        events.put({"type": "error", "status": status, "detail": detail})
    finally:
        events.put(None)


@app.get("/api/chat/{thread_id}")
def chat(thread_id: Annotated[str, Path(pattern=THREAD_ID)]) -> dict:
    """Every answered question of a chat, oldest first. An unknown thread_id gives no turns."""
    return {"turns": [shown(rec) for rec in chat_store().turns(thread_id)]}
