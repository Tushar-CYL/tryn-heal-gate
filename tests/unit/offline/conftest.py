"""
Shared fixtures for Tryn-Offline unit tests (Phase 6).

We don't need live Docker — only mocks for httpx and yaml. We rewrite
the relevant env vars to localhost (matching the rest of the suite) so
that ``from config import SETTINGS`` works against sane defaults.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


# Host-side endpoints (mirror the docker-compose host port mappings).
HOST_ENV = {
    "PG_HOST": "127.0.0.1",
    "REDIS_HOST": "127.0.0.1",
    "QDRANT_HOST": "127.0.0.1",
    "ELASTICSEARCH_URL": "http://127.0.0.1:9200",
    "LITELLM_URL": "http://127.0.0.1:4000",
    "VAULT_URL": "http://127.0.0.1:8200",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4317",
    "REDPANDA_BROKER": "127.0.0.1:9092",
    # Phase 6 — default the provider label to ollama for offline tests.
    "LITELLM_PROVIDER": "ollama",
}
for _k, _v in HOST_ENV.items():
    os.environ.setdefault(_k, _v)


HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
GATE_DIR = REPO_ROOT / "agents" / "gate"
HEAL_DIR = REPO_ROOT / "agents" / "heal"
AGENTS_DIR = REPO_ROOT / "agents"


# We don't autouse-purge here — each test file imports the gate or heal
# modules it needs and re-resolves sys.path locally. That keeps the test
# suite honest without copying the heavy autouse pattern from gate/heal.


@pytest.fixture
def offline_provider():
    """Yield a string representing the active LLM provider (ollama)."""
    return "ollama"