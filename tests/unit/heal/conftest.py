"""
Shared fixtures for Tryn-Heal tests.

Path management for bare-name imports inside heal's source files is
handled by ``tests/unit/conftest.py`` — it swaps ``sys.path[0]`` per
item so ``from services import ...`` and ``from config import SETTINGS``
resolve to heal's copy when heal tests are loaded, and to gate's when
gate tests are loaded. We only need to make sure HEAL_DIR is on sys.path
for the qualified ``from heal.X`` imports used inside the test modules.

Heal tests run on the host against the docker-compose stack — Heal's
``config.py`` defaults to docker-internal hostnames (postgres, redis,
...). Those don't resolve on the host. We rewrite the relevant env vars
to 127.0.0.1 (using IPv4 also sidesteps the documented localhost/::1
hang on Docker Desktop for Windows — see the docker-ipv6-localhost-hangs
memory) BEFORE importing anything from ``agents.heal``, because
``Settings`` is a frozen dataclass populated at import time.
"""

from __future__ import annotations

import os
import sys
import uuid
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
}
for _k, _v in HOST_ENV.items():
    os.environ.setdefault(_k, _v)


HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
HEAL_DIR = REPO_ROOT / "agents" / "heal"
GATE_DIR = REPO_ROOT / "agents" / "gate"
AGENTS_DIR = REPO_ROOT / "agents"
for p in (HEAL_DIR, GATE_DIR, AGENTS_DIR):
    if str(p) not in sys.path:
        sys.path.append(str(p))


@pytest.fixture
def unique_id() -> str:
    return f"heal-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def cleanup_component():
    """Yield a list; tests append component_ids to delete afterwards."""
    from services import postgres as _pg
    ids: list[str] = []
    yield ids
    for cid in ids:
        try:
            with _pg.cursor() as cur:
                cur.execute("DELETE FROM pipeline_components WHERE component_id = %s", (cid,))
        except Exception:
            pass


@pytest.fixture
def cleanup_queue():
    """Drop any Redis isolation queues created during the test."""
    from services import redis_client as _r
    yield
    try:
        client = _r._c()
        for k in client.scan_iter(match="tryn:queue:*"):
            client.delete(k)
        client.delete(_r.GRAPH_KEY)
    except Exception:
        pass


@pytest.fixture
def cleanup_healing_records():
    """Yield a list; tests append healing_ids to delete afterwards."""
    from services import postgres as _pg
    ids: list[str] = []
    yield ids
    for hid in ids:
        try:
            with _pg.cursor() as cur:
                cur.execute("DELETE FROM healing_records WHERE healing_id = %s", (hid,))
        except Exception:
            pass
