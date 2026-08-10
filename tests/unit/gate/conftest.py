"""
Shared fixtures for Tryn-Gate tests.

All tests assume the full docker-compose stack is running. If the stack is
not up, pytest exits with a clear message (delegated to the Phase 1 conftest
in tests/unit/infra/conftest.py via the shared pytest_configure hook).

Path management for bare-name imports (``from services import audit``,
``from config import SETTINGS``, etc.) inside gate's source files is
handled by ``tests/unit/conftest.py`` — it swaps ``sys.path[0]`` per
item before each test module is imported. We only need to make sure the
gate directory is on sys.path for the qualified ``from gate.X`` imports
used inside the test modules themselves.

Gate tests run on the host against the docker-compose stack — Gate's
``config.py`` defaults to docker-internal hostnames (postgres, redis,
...). Those don't resolve on the host. We rewrite the relevant env vars
to 127.0.0.1 (using IPv4 also sidesteps the documented localhost/::1
hang on Docker Desktop for Windows — see the docker-ipv6-localhost-hangs
memory) BEFORE importing anything from ``agents.gate``, because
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
    "OPA_URL": "http://127.0.0.1:8181",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4317",
    "REDPANDA_BROKER": "127.0.0.1:9092",
    "KEYCLOAK_URL": "http://127.0.0.1:8080",
}
for _k, _v in HOST_ENV.items():
    os.environ.setdefault(_k, _v)


HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
AGENTS_DIR = REPO_ROOT / "agents"
GATE_DIR = REPO_ROOT / "agents" / "gate"
for p in (GATE_DIR, AGENTS_DIR):
    if str(p) not in sys.path:
        sys.path.append(str(p))


@pytest.fixture
def unique_id() -> str:
    """A unique identifier usable as a resource name, agent id, etc."""
    return f"test-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def reset_rate_limit():
    """Clear any rate-limit state for a test agent so tests don't hit caps."""
    from gate.services import redis_client
    yield
    # best-effort cleanup
    try:
        client = redis_client._c()
        for k in client.scan_iter(match="tryn:ratelimit:*"):
            client.delete(k)
    except Exception:
        pass


@pytest.fixture
def cleanup_agent():
    """Test decorator that registers an agent to be cleaned up after the test."""
    from gate.services import postgres, qdrant

    created: list[str] = []
    yield created
    for aid in created:
        try:
            with postgres.cursor() as cur:
                cur.execute("DELETE FROM agents WHERE id = %s", (aid,))
        except Exception:
            pass
        try:
            qdrant.get_client().delete(
                collection_name="agent_purposes",
                points_selector={"filter": {"must": [{"key": "agent_id", "match": {"value": aid}}]}},
            )
            qdrant.get_client().delete(
                collection_name="agent_baselines",
                points_selector={"filter": {"must": [{"key": "agent_id", "match": {"value": aid}}]}},
            )
        except Exception:
            pass


@pytest.fixture
def cleanup_audit():
    """Test decorator that registers audit request_ids to be cleaned up."""
    from gate.services import postgres

    request_ids: list[str] = []
    yield request_ids
    if not request_ids:
        return
    try:
        with postgres.cursor() as cur:
            cur.execute(
                "DELETE FROM gate_audit_log WHERE request_id = ANY(%s::uuid[])",
                (request_ids,),
            )
    except Exception:
        pass


@pytest.fixture
def cleanup_redis():
    """Clear any test-created redis keys after the test."""
    from gate.services import redis_client
    yield
    try:
        client = redis_client._c()
        for k in client.scan_iter(match="tryn:collusion:*"):
            client.delete(k)
        for k in client.scan_iter(match="tryn:approval:*"):
            client.delete(k)
    except Exception:
        pass
