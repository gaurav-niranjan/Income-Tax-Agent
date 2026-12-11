# The API (src/income_tax_agent/api.py) as an AWS Lambda container image. AWS Lambda Web
# Adapter runs the FastAPI app as an ordinary web server; outside Lambda the same image just
# runs uvicorn, so it can be tested locally (docs/deploy-aws.md).
#
#   docker build --platform linux/arm64 -t income-tax-api .
#
# Lambda's filesystem is read-only except /tmp. So the models are baked in at build time, and
# the index is copied to /tmp at start: Chroma writes to its sqlite file when it opens it.
FROM public.ecr.aws/docker/library/python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.4 /uv /bin/uv
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH"

# Dependencies first: this layer is reused until uv.lock changes.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

# The embedding model and the reranker (~300 MB), downloaded once here, never at start.
ENV MODEL_CACHE_DIR=/app/models
RUN python -c "from income_tax_agent.embeddings import get_embeddings; \
from income_tax_agent.retrieval.rerank import get_reranker; get_embeddings(); get_reranker()" \
 && chmod -R a+rX /app/models  # Lambda runs as a non-root user; some cache files are root-only

COPY data/index ./data/index

ENV HF_HUB_OFFLINE=1 \
    INDEX_DIR=/tmp/index \
    LLM_CACHE_DIR=/tmp/llm-cache \
    HOME=/tmp \
    CORS_ORIGINS="" \
    AWS_LWA_PORT=8000 \
    AWS_LWA_ASYNC_INIT=true \
    AWS_LWA_INVOKE_MODE=response_stream
# AWS_LWA_INVOKE_MODE: answers stream as they're written. The Function URL's invoke mode
# must match: RESPONSE_STREAM (docs/deploy-aws.md, step 2).
# AWS_LWA_ASYNC_INIT: a cold start's imports can take longer than Lambda's 10 s init limit
# (it reads the image's files on demand). The adapter then finishes starting during the first
# request instead of Lambda failing the init and starting over.
CMD ["sh", "-c", "rm -rf /tmp/index && cp -r /app/data/index /tmp/index && exec uvicorn income_tax_agent.api:app --host 0.0.0.0 --port 8000"]
