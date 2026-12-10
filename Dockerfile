# Sentinel backend (FastAPI + local NLI + local embedder), for Render's free Docker web service.
#
# Three stages:
#   deps     the runtime virtualenv: the package and its deps, incl. FastAPI (no PyTorch, no onnx)
#   models   deps + the dev extra (onnx, for quantizing): builds the int8 NLI model and
#            downloads bge-small. Only the finished files leave this stage.
#   runtime  slim image: venv + source + data + models, non-root user, port from $PORT.
#
# Build:  docker build -t sentinel .
# Run:    docker run --rm -p 7860:7860 --env-file .env sentinel
# See docs/deploy.md.

ARG PYTHON=python:3.12-slim

# ---------------------------------------------------------------- deps
FROM ${PYTHON} AS deps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /app
# Editable install: the code finds data/ and models/ relative to its own source files
# (sentinel/factory.py, sentinel/audit/nli.py), so it must run from /app, not site-packages.
COPY pyproject.toml ./
COPY sentinel ./sentinel
RUN pip install -e .

# ---------------------------------------------------------------- models
FROM deps AS models
RUN pip install -e ".[dev]"
COPY scripts/export_nli.py ./scripts/export_nli.py
# Downloads the fp32 ONNX model, quantizes it to int8 and prints a quick self-check.
RUN python scripts/export_nli.py
ENV FASTEMBED_CACHE_PATH=/models/fastembed
RUN python -c "from fastembed import TextEmbedding; list(TextEmbedding('BAAI/bge-small-en-v1.5').embed(['warm up']))"

# ---------------------------------------------------------------- runtime
FROM ${PYTHON} AS runtime
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    HF_HUB_DISABLE_SYMLINKS_WARNING=1 \
    HF_HUB_OFFLINE=1 \
    LLM_CACHE_MODE=off \
    ONNX_THREADS=1 \
    ONNX_LOW_MEMORY=true \
    PORT=7860
# uid 1000: what Hugging Face Spaces expects, harmless elsewhere.
RUN useradd -m -u 1000 app
WORKDIR /app
COPY --from=deps /opt/venv /opt/venv
COPY --chown=app:app pyproject.toml ./
COPY --chown=app:app sentinel ./sentinel
COPY --chown=app:app data/institutions ./data/institutions
COPY --chown=app:app data/regulations ./data/regulations
COPY --chown=app:app data/routing ./data/routing
COPY --from=models --chown=app:app /app/models/nli/model_int8.onnx /app/models/nli/config.json /app/models/nli/tokenizer.json ./models/nli/
COPY --from=models --chown=app:app /models/fastembed ./.cache/fastembed
USER app
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"7860\")}/api/health', timeout=4)"
# One worker: two would load the models twice and not fit in 512 MB.
CMD ["sh", "-c", "exec uvicorn sentinel.api.app:app --host 0.0.0.0 --port ${PORT} --workers 1"]
