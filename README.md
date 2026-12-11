<div align="center">

# 📘 Income Tax Agent

**Ask India's Income-tax Act in plain English. Get answers that cite the law.**

An AI agent that searches the Income-tax Act, 2025 (as amended by the Finance Act, 2026)<br>
and answers **only** from the sections it finds, citing each one, like `[Section 202]`.

**[Try it live →](https://d1lpzl9fu8o5oe.cloudfront.net)**

<br>

![Next.js](https://img.shields.io/badge/frontend-Next.js_16-000000?logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/UI-React_19-149ECA?logo=react&logoColor=white)
![TypeScript](https://img.shields.io/badge/lang-TypeScript-3178C6?logo=typescript&logoColor=white)
<br>
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/agent-LangGraph-1C3C3C?logo=langchain&logoColor=white)
![DeepSeek](https://img.shields.io/badge/LLM-DeepSeek-4D6BFE)
![Chroma](https://img.shields.io/badge/vectors-Chroma-FF6446)
![Postgres](https://img.shields.io/badge/chats-Postgres_(Neon)-4169E1?logo=postgresql&logoColor=white)
<br>
![AWS Lambda](https://img.shields.io/badge/backend-AWS_Lambda-FF9900)
![CloudFront](https://img.shields.io/badge/CDN-CloudFront-8C4FFF)
![S3](https://img.shields.io/badge/static-S3-569A31)
![Docker](https://img.shields.io/badge/container-Docker-2496ED?logo=docker&logoColor=white)

</div>

> [!NOTE]
> Not tax advice. Questions are sent to the DeepSeek API, so don't type personal details.

---

## ✨ What it does

You ask a question about income tax in India. The agent finds the sections of the Act that
answer it, and writes an answer from those sections only:

> *"What is the deduction for health insurance premium?"* → up to Rs. 25,000, and
> Rs. 50,000 for senior citizens **[Section 126]**, with the text of Section 126 shown alongside.

- **Cites its sources.** Every claim points to a section. The sources panel shows the exact
  text the answer came from, and flags any citation that wasn't among it.
- **Says "I don't know".** If the Act doesn't cover the question (GST, say), it says so
  instead of guessing.
- **Understands follow-ups.** "And for senior citizens?" is read in light of the chat so far.
- **Streams the answer.** You see each step (searching, reranking, thinking), then the answer
  word by word.
- **Remembers the chat.** Reload the page and the chat is still there. "New chat" starts
  another.

---

## 🏗️ Infrastructure

The page is a static site, the API is a serverless function, and one CloudFront address
serves both. Nothing runs (or costs) while nobody is asking.

```mermaid
flowchart LR
    U["🧑 Browser"] -->|HTTPS| CF["CloudFront<br/>one domain"]
    CF -->|"/*"| S3["S3 bucket<br/>Next.js static export"]
    CF -->|"/api/*"| URL["Lambda Function URL<br/>streams responses"]
    URL --> L["AWS Lambda · arm64<br/>container image from ECR"]
    subgraph L2 ["Inside the Lambda image"]
        API["FastAPI + LangGraph"] --- IDX["Chroma index<br/>+ local models"]
    end
    L --> L2
    API -->|answer, rewrites| DS["DeepSeek API"]
    API -->|chats, question limits| PG[("Neon Postgres<br/>eu-central-1")]
```

| Piece | Role | Why this choice |
|---|---|---|
| **CloudFront** | One HTTPS address for the page and the API; caches the page near visitors | The page calls `/api/…` on its own domain, so no CORS. Origin access control locks both S3 and the Function URL so only this distribution can reach them |
| **S3** | Holds the Next.js static export (`web/out/`) | The page is plain HTML/JS: no server to run |
| **Lambda Function URL** | The API's HTTPS entry point, behind CloudFront | API Gateway stops requests at 30 s; a Function URL allows up to 15 min and streams the response |
| **AWS Lambda** (container image, Graviton) | Runs the FastAPI app via [Lambda Web Adapter](https://github.com/awslabs/aws-lambda-web-adapter) | Scales to zero. The image (~1.3 GB) holds the code, both search indexes and the embedding and reranker models, so nothing is downloaded at start |
| **ECR** | Stores the container image | Lambda's 250 MB zip limit is too small for the models; images can be 10 GB |
| **Neon Postgres** | Saved chats and question limits | Every Lambda instance sees the same chats and counts. One ~1 KB row per answered question; chats are deleted after 30 days |
| **DeepSeek API** | The language model | Answers, follow-up rewrites, search-query rewrites |

**How it holds up:**

- **Cost:** pay per use. Lambda's free tier covers thousands of questions a month, and the
  app caps questions at 20 per visitor and 150 in total per 24 hours, which also caps the
  DeepSeek bill.
- **Security:** the API can't be called around CloudFront, so the per-visitor limit uses
  CloudFront's own record of the visitor's IP, which can't be faked. Only a hash of the IP is
  stored.
- **Trade-off:** the reranker runs on Lambda's 1–2 vCPUs and takes 15–20 s per question
  (about 2 s on a laptop). The page says so, and it can be switched off for a ~4 s answer.

Step-by-step deployment guide, including the pitfalls hit on the way:
**[docs/deploy-aws.md](docs/deploy-aws.md)**.

---

## 🧠 How it answers

Each question runs through a small [LangGraph](https://www.langchain.com/langgraph) graph:

```mermaid
flowchart LR
    Q(["question"]) --> RW["rewrite<br/>follow-up → standalone"]
    RW --> EX["expand<br/>+3 queries in the Act's wording"]
    EX --> RT["retrieve<br/>dense search → rerank → neighbours"]
    RT -->|sections found| GEN["generate<br/>answer with citations"]
    RT -->|nothing found| NF["not found"]
```

1. **Rewrite.** If the chat has earlier turns, the model turns "And for senior citizens?" into
   a question that stands on its own. The first question of a chat skips this.
2. **Expand.** The model writes 3 extra search queries in the Act's own wording: "12 lakh"
   becomes "Rs. 1200000", "TDS" becomes "tax deducted at source".
3. **Retrieve.** Each query takes its top 10 chunks by meaning (bge-base embeddings in
   Chroma). A small local cross-encoder reranks the pool, and the top 5 go on with their
   neighbouring chunks from the same section.
4. **Generate.** DeepSeek answers from those excerpts only, citing sections. Citations that
   point outside the excerpts are flagged as a sign of outside knowledge.

**Before any of that, the PDF is cleaned and split the way the Act is split.** The 674-page
PDF loses its page headers, footers and amendment footnotes (which quote repealed law).
Chunks never cross a section; they break at sub-sections, one per definition, and at table
rows with the column headings repeated.

<details>
<summary><b>How the reranker scores a chunk</b></summary>

<br>

Dense search is fast but rough: the question and each chunk become vectors separately and are
never read together. The reranker reads the question and one chunk together and scores how
well the chunk answers it. It only scores the ~35 chunks the 4 searches found.

- The question is scored against each chunk, and so is each of the 3 rewrites.
- A chunk's final score = its score against the question + **half** of its best score
  against any rewrite.
- Why both: the question keeps the user's key words ("non-resident *Indian*"), and the
  rewrites bring the Act's wording ("Rs. 200000"). Either one alone lost a question in the eval.
- Why the best rewrite, not the average: usually only one of the three matches the Act's
  wording, and an average would water it down.
- Why half: the question counts twice as much, so a rewrite can lift a chunk but not take over.
  0.5 is the only value tried; tuning it on 26 questions would risk overfitting.

Example: *"Can I accept 3 lakh in cash when I sell my car?"* The answer is Section 186 (no cash
receipts of Rs. 2 lakh or more). One rewrite reads like the Act: "No person shall receive an
amount of Rs. 200000 or more in cash in relation to transfer of any asset".

| Chunk | vs question | Best rewrite | Final score |
|---|---|---|---|
| Section 186 (right) | -11.03 | +5.75 | -11.03 + 0.5 × 5.75 = **-8.15** |
| Section 70 (wrong) | -8.53 | -2.73 | -8.53 + 0.5 × -2.73 = **-9.89** |

By the question alone, Section 186 ranks 9th: "3 lakh" and "car" share no words with the Act's
"Rs. 200000" and "transfer of any asset". With the rewrite's score added, it ranks first.

</details>

<details>
<summary><b>How chat memory works</b></summary>

<br>

- The page makes up a chat id and keeps it in the browser. The API saves one small row per
  answered question in Postgres: the question, the answer, what was searched and cited, and
  the sources as chunk ids. Their text is already in the index, so it's looked up when a chat
  is shown again.
- For a follow-up, the rewrite step gets the last 3 questions and answers (each answer cut to
  600 characters, enough to know what "it" or "that" means).
- The answer step never sees past turns, so every answer comes from the Act, not from an
  earlier answer.
- The graph keeps nothing between questions: the API passes the history in.

</details>

---

## 📊 Results

Every design choice was measured on **30 dev questions** written from the Act (26 it should
answer, 4 it should refuse) plus **10 held-out questions** written later. **hit@1** = the
right section comes first; **hit@5** = it's in the top 5; **MRR** = mean of 1/rank (1.00 =
always first).

| Setup (structured chunks) | Dev hit@1 | Dev hit@5 | Dev MRR | Held-out hit@1 | Held-out MRR |
|---|---|---|---|---|---|
| Dense search only | 16/26 | 24/26 | 0.74 | 6/10 | 0.72 |
| + query expansion | 20/26 | 25/26 | 0.85 | 8/10 | 0.85 |
| + reranker (question only) | 22/26 | 25/26 | 0.90 | 8/10 | 0.84 |
| **+ reranker also scores the rewrites (the app)** | **24/26** | **26/26** | **0.96** | **9/10** | **0.93** |

- **Query expansion is the biggest single gain:** +4 dev and +2 held-out questions ranked first.
- **The reranker needs the rewrites.** Scored against the question alone it adds nothing on
  held-out; with the rewrite scores it adds +2 dev and +1 held-out.
- **Removing amendment footnotes matters.** With them kept, 2 of 6 trap questions were answered
  with repealed law, e.g. "0.5% of turnover" for a missed audit, which today is a fee of
  Rs. 75,000. With them removed, 0 of 6.
- **Smaller was better:** the 80 MB MiniLM reranker beat models up to 12x its size.

The held-out questions were written after the expansion prompt was frozen. The reranker's
scoring rule was chosen partly on a held-out question, so its held-out score is a little
optimistic. Full configs, per-question ranks and the alternatives that lost:
[eval/results](eval/results/README.md).

<details>
<summary><b>More experiments: fixed chunks, hybrid search, reranker models, chapter headings, footnotes</b></summary>

<br>

**Fixed 1,000-character chunks (how the app started)**

| What changed | Dev hit@1 | Dev hit@5 | Dev MRR | Held-out hit@1 | Held-out hit@5 | Held-out MRR |
|---|---|---|---|---|---|---|
| Baseline, dense | 14/26 | 20/26 | 0.64 | 2/10 | 6/10 | 0.36 |
| + section title in each chunk | 16/26 | 22/26 | 0.70 | 5/10 | 8/10 | 0.62 |
| + query expansion, + neighbours | 20/26 | 24/26 | 0.83 | 8/10 | 9/10 | 0.83 |
| + hybrid search (dense + BM25) | 19/26 | 24/26 | 0.83 | 8/10 | 10/10 | 0.88 |

Structured chunks alone rank as many questions first as fixed chunks with titles (16/26), but
find more in the top 5 (24 vs 22) and do better on held-out (6 vs 5). With the full setup,
structured chunks ranked 32 of 33 dev and held-out questions first, fixed chunks 26.

**Dense vs hybrid with the full setup:** hybrid scored 23/26 dev and 8/10 held-out at hit@1,
one question worse on each, so the app uses dense.

**Neighbour chunks** (the chunks before and after each hit, same section) don't change
retrieval scores on structured chunks, but give the answer model the rest of a sub-section
or table.

**Reranker models** (structured chunks, hybrid + expansion + neighbours, 20 candidates per
query, scored against the question only, on the 23-question dev set of the time):

| Reranker | Size | Dev hit@1 | Dev hit@5 | Dev MRR | Held-out hit@1 | Held-out hit@5 | Held-out MRR |
|---|---|---|---|---|---|---|---|
| **`ms-marco-MiniLM-L-6-v2` (chosen)** | 80 MB | **20/23** | **23/23** | **0.93** | **8/10** | 9/10 | **0.83** |
| `ms-marco-MiniLM-L-12-v2` | 120 MB | 16/23 | 23/23 | 0.85 | 8/10 | 9/10 | 0.83 |
| `jina-reranker-v1-turbo-en` | 150 MB | 16/23 | 21/23 | 0.80 | 6/10 | 9/10 | 0.72 |
| `bge-reranker-base` | 1 GB | 19/23 | 23/23 | 0.90 | 4/10 | 10/10 | 0.64 |

**Tried and rejected: chapter headings on chunks.** Adding "Chapter XIII > Part E > Section 214"
to each chunk's search text helped vague section titles but blurred neighbours: every section
in Part C "New tax regime" then matched "new tax regime", and the slab-rate question dropped
from rank 3 to 10.

**Amendment footnotes.** The PDF has 163, and 81 quote old, repealed wording. Six trap
questions ([eval/traps.jsonl](eval/traps.jsonl)) are each tied to a footnote whose old text
gives a different answer from today's law (fixed chunks, dense search, both sides):

| | Answers stating repealed law | Correct | Dev hit@5 | Held-out hit@5 |
|---|---|---|---|---|
| Footnotes kept | **2/6** | 3/6 | 18/26 | 7/10 |
| Footnotes removed | **0/6** | 2/6 | 20/26 | 6/10 |

Retrieval scores can't see the harm; the answers do. Kept footnotes also break citations: a
line like `295. Sub. by ...` looks like the start of Section 295. Full write-up:
[eval/experiments/footnotes](eval/experiments/footnotes/README.md).

**Answer quality** (first answer eval, older setup, 18 questions, graded by a second model):
15/18 correct or partly correct, 17/18 faithful to the retrieved text.

</details>

---

## 🧰 Tech stack

| Layer | Tools |
|---|---|
| **Frontend** | Next.js 16 (static export), React 19, TypeScript, react-markdown; streams answers with `fetch` + NDJSON |
| **API** | FastAPI on uvicorn; streaming responses; Pydantic validation |
| **Agent** | LangGraph (rewrite → expand → retrieve → generate), DeepSeek via `langchain-deepseek` |
| **Search** | Chroma vector store, `bge-base-en-v1.5` embeddings and `ms-marco-MiniLM-L-6-v2` reranker (both ONNX via fastembed, run locally), BM25 for comparison |
| **Data** | Neon Postgres via psycopg (chats, question limits); PDF parsing with pdfplumber |
| **Infra** | AWS Lambda (container, Graviton) + Lambda Web Adapter, ECR, S3, CloudFront with origin access control |
| **Quality** | pytest with fake models (no keys needed), Postgres tests, GitHub Actions CI for API and web |

---

## 🚀 Run it locally

You need [uv](https://docs.astral.sh/uv/) and Node.js 20.9+. The search indexes are in the
repo, so you don't need the PDF.

```bash
uv sync
cp .env.example .env        # add LLM_API_KEY (DeepSeek) and the model names

uv run uvicorn income_tax_agent.api:app --reload   # the API on :8000 (docs at /docs)
cd web && npm install && npm run dev               # the page on http://localhost:3000
```

The first start downloads the embedding model (~210 MB) and the reranker (~80 MB). Without
`DATABASE_URL`, chats are kept in memory. With `DEV_MODE=1`, each answer also shows timings,
token counts and prompts. You can also ask from the command line:
`uv run python scripts/ask.py "What is the standard deduction?"`

The original Streamlit app still runs with `uv run streamlit run app/streamlit_app.py`; the
Next.js page replaces it.

<details>
<summary><b>API reference</b></summary>

<br>

| Endpoint | What it does |
|---|---|
| `GET /api/config` | Search defaults, indexes, model name, questions left for this visitor |
| `POST /api/ask` | Answers `{"question", "thread_id"}` (optional: `mode`, `neighbours`, `expand`, `rerank`, `index`). Streams one JSON event per line: each finished step, the answer's tokens, then the finished turn with sources and citations |
| `GET /api/chat/{thread_id}` | Every answered question of a chat, oldest first |

Refusals before answering come back as `{"detail": "..."}`: 422 for a bad request, 429 when a
question limit is reached (with `Retry-After`). An AI failure mid-answer ends the stream with
an `error` event.

</details>

<details>
<summary><b>Rebuild the index from the PDF</b></summary>

<br>

Put the Act PDF in `data/raw/` (118 MB, too big for Git), then:

```bash
uv run python -m income_tax_agent.ingest.extract                # PDF -> pages.jsonl (~3 min, once)
uv run python -m income_tax_agent.index --chunker structured    # the app's index
uv run python -m income_tax_agent.index --header                # fixed chunks + section titles
```

The page's "How the Act is split" picker compares the two on the same question.

</details>

<details>
<summary><b>Evaluate</b></summary>

<br>

```bash
uv run python eval/run_eval.py --modes dense bm25 hybrid                     # retrieval metrics, no LLM
uv run python eval/run_eval.py --modes dense --expand --neighbours --rerank  # the app's setup
uv run python eval/run_eval.py --judge                                       # answers + LLM judge
uv run python eval/run_eval.py --judge --questions eval/traps.jsonl          # + "states old law" rate
uv run python eval/compare.py diff <run> <run>                               # what changed between runs
```

Runs are saved per run; the key ones are listed in [eval/results](eval/results/README.md).

</details>

<details>
<summary><b>Tests</b></summary>

<br>

```bash
uv run pytest
```

The tests use fake embeddings and a fake LLM, so they need no keys or downloads. The Postgres
tests ([tests/test_db.py](tests/test_db.py)) run when `TEST_DATABASE_URL` is set; CI starts a
Postgres for them. What each test guards against: [tests/README.md](tests/README.md).

</details>

---

## 📁 Project layout

```
src/income_tax_agent/
  api.py            FastAPI app: config, streamed answers, chat history
  graph/            LangGraph pipeline: rewrite → expand → retrieve → generate
  retrieval/        dense, BM25, fusion, reranker
  ingest/           PDF → clean text → sections → chunks
  index.py          build / load the Chroma indexes
  chats.py          saved chats (Postgres or memory)
  limits.py         per-visitor and total question limits
  llm.py            DeepSeek client with retries and a disk cache
web/                Next.js page (static export for S3)
data/index/         the two built indexes (committed)
eval/               questions, eval runner, results, experiment write-ups
tests/              pytest suite (fake models, optional Postgres)
Dockerfile          the Lambda container image
docs/deploy-aws.md  the AWS deployment guide
app/                the original Streamlit app (being retired)
```
