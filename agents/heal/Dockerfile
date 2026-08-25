# =============================================================================
# Tryn-Heal — Phase 3 service image (Production Hardened)
# LangGraph healing agent with 8-stage graph, observer, fabric integration.
# Multi-stage build for minimal attack surface.
# =============================================================================

# ---- Build stage ------------------------------------------------------------
FROM python:3.12-slim AS builder

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        libpq-dev \
        libgomp1 \
        pkg-config \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first for better cache
COPY agents/heal/requirements.txt /app/requirements.txt

# Install Python deps to /app/.venv (virtual env)
RUN python -m venv /app/.venv \
    && /app/.venv/bin/pip install --no-cache-dir --upgrade pip \
    && /app/.venv/bin/pip install --no-cache-dir -r /app/requirements.txt

# Copy source code. The full agents/ tree (including agents/gate) ships, so
# Heal's cross-agent `from gate.embedding import ...` resolves against the
# real gate package on PYTHONPATH — no shim copy needed.
COPY agents /app/agents


# ---- Runtime stage ----------------------------------------------------------
FROM python:3.12-slim AS runtime

# System deps for psycopg2-binary (libpq) and onnxruntime (libgomp).
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
        libgomp1 \
        ca-certificates \
        curl \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Create non-root user
RUN groupadd -r tryn && useradd -r -g tryn -d /app -s /sbin/nologin tryn

WORKDIR /app

# Copy virtual env from builder
COPY --from=builder /app/.venv /app/.venv

# Copy source code from builder
COPY --from=builder /app/agents /app/agents

# Set PATH to use venv
ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH=/app/agents
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Drop privileges
USER tryn

EXPOSE 8001

# Healthcheck — uses /heal/health endpoint
HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=30s \
    CMD python -c "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8001/heal/health',timeout=3); exit(0 if r.status==200 else 1)"

# Run from /app/agents (on PYTHONPATH) so `heal` is a proper package and the
# entrypoint is `heal.main:app`. Imports are package-qualified
# (`from heal.services import ...`, cross-agent `from gate.embedding ...`).
WORKDIR /app/agents
# Single worker: the observer + fabric consumer run as background threads in
# the FastAPI startup event and assume one process. --log-level matches gate.
CMD ["uvicorn", "heal.main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1", "--log-level", "info"]