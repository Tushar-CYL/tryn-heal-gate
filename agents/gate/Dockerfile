# =============================================================================
# Tryn-Gate — Phase 2 service image (Production Hardened)
# FastAPI + LangGraph agent for access request mediation.
# Multi-stage build for minimal attack surface.
# =============================================================================

# ---- Build stage ------------------------------------------------------------
FROM python:3.12-slim AS builder

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        libpq-dev \
        pkg-config \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first for better cache
COPY agents/gate/requirements.txt /app/requirements.txt

# Install Python deps to /app/.venv (virtual env)
RUN python -m venv /app/.venv \
    && /app/.venv/bin/pip install --no-cache-dir --upgrade pip \
    && /app/.venv/bin/pip install --no-cache-dir -r /app/requirements.txt

# Download embedding model (BAAI/bge-m3) — best effort
ARG HUGGINGFACE_MODEL=BAAI/bge-m3
RUN /app/.venv/bin/python -c "from huggingface_hub import snapshot_download; \
        snapshot_download(repo_id='${HUGGINGFACE_MODEL}', local_dir='/app/models/hf-bge-m3')" \
    2>/dev/null || echo "huggingface download skipped (offline build) — hash encoder will be used"

# Copy source code
COPY agents /app/agents


# ---- Runtime stage ----------------------------------------------------------
FROM python:3.12-slim AS runtime

# System deps for psycopg2-binary (libpq), confluent-kafka (librdkafka via
# wheel — wheel has no system deps), and onnxruntime.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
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
COPY --from=builder /app/models /app/models

# Set PATH to use venv
ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH=/app/agents
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Drop privileges
USER tryn

EXPOSE 8000

# Healthcheck — uses /gate/health endpoint
HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=30s \
    CMD curl -fs http://localhost:8000/gate/health || exit 1

# Run from /app/agents (on PYTHONPATH) so `gate` is a proper package and the
# entrypoint is `gate.main:app`. Imports throughout the code are now
# package-qualified (`from gate.services import ...`), so there is no bare-name
# collision with the heal package.
WORKDIR /app/agents
CMD ["uvicorn", "gate.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--log-level", "info"]