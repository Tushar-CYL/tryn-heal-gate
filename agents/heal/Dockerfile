FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# System deps for psycopg2-binary (libpq) and onnxruntime (libgomp).
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Build context is the repo root (see infra/docker-compose.yml).
# We COPY agents/heal/* into /app/agents/heal/ so the absolute imports
# `from agents.heal.X` (used by the fabric publishers/consumers and the
# tests) resolve correctly. The bare-name imports inside heal's source
# (``from config import SETTINGS``, ``from gate.embedding import encode``,
# etc.) are resolved by also putting /app/agents/heal on PYTHONPATH, which
# mirrors how the test conftest runs heal on the host.
COPY agents/heal/requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt
# Copy the whole agents/ tree first so agents/__init__.py and the
# per-agent __init__.py files land at /app/agents/{gate,heal}/ — that
# makes `agents.heal.X` importable as a real package inside the image.
# The Phase 8 fabric files use absolute imports `from agents.heal.config
# import SETTINGS` so they can survive Docker's top-level `fabric`
# loading pattern.
COPY agents /app/agents
# Embed the Gate modules Heal reuses (config + embedding encoder) under
# /app/agents/heal/gate/ so the existing `from gate.X import ...` style
# imports inside agents/heal/agent.py resolve cleanly.
COPY agents/gate/config.py /app/agents/heal/gate/config.py
COPY agents/gate/embedding /app/agents/heal/gate/embedding

ENV PYTHONPATH=/app:/app/agents/heal:/app/agents

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8001/heal/health',timeout=3); exit(0 if r.status==200 else 1)"

# Run uvicorn from /app/agents/heal so the entrypoint module name is
# just `main` (matching the bare-name import style used throughout
# agents/heal/), not `agents.heal.main` which would require heal to be
# fully importable as a package and break the flat layout.
WORKDIR /app/agents/heal
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
