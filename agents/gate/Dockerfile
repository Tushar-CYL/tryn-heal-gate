# =============================================================================
# Tryn-Gate — Phase 2 service image
# FastAPI + LangGraph agent for access request mediation.
# =============================================================================

FROM python:3.12-slim AS base

# System deps for psycopg2-binary (libpq), confluent-kafka (librdkafka via
# wheel — wheel has no system deps), and onnxruntime.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl libpq5 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Build context is the repo root (see infra/docker-compose.yml).
# We COPY agents/gate/* into /app/agents/gate/ so the absolute imports
# `from agents.gate.X` (used by the fabric publishers/consumers) resolve
# correctly. The bare-name imports inside gate's source (``from middleware``,
# ``from config``, ``from routers``) are resolved by also putting
# /app/agents/gate on PYTHONPATH, mirroring how the test conftest runs
# gate on the host.
COPY agents/gate/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
# Copy the whole agents/ tree first so agents/__init__.py and the
# per-agent __init__.py files land at /app/agents/{gate,heal}/ — that
# makes `agents.gate.X` importable as a real package inside the image.
# The Phase 8 fabric files use absolute imports `from agents.gate.config
# import SETTINGS` so they can survive Docker's top-level `fabric`
# loading pattern.
COPY agents /app/agents

ENV PYTHONPATH=/app:/app/agents/gate:/app/agents

# Best-effort BAAI/bge-m3 download — falls back to the hash encoder if offline.
# The OnnxEncoder checks for the file at startup; absence is non-fatal.
ARG HUGGINGFACE_MODEL=BAAI/bge-m3
RUN python -c "from huggingface_hub import snapshot_download; \
        snapshot_download(repo_id='${HUGGINGFACE_MODEL}', local_dir='/app/models/hf-bge-m3')" \
    2>/dev/null || echo "huggingface download skipped (offline build) — hash encoder will be used"

EXPOSE 8000

# Healthcheck uses /gate/health — the conftest already requires this.
HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=20s \
    CMD curl -fs http://localhost:8000/gate/health || exit 1

# Run uvicorn from /app/agents/gate so the entrypoint module name is
# just `main` (matching the bare-name import style used throughout
# agents/gate/), not `agents.gate.main` which would require gate to be
# fully importable as a package and break the flat layout.
WORKDIR /app/agents/gate
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--log-level", "info"]