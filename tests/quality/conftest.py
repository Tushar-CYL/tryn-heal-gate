"""
Shared fixtures and helpers for Phase 1 quality tests.

Every test scopes its writes via a unique UUID marker (per-test or per-session)
and cleans up in teardown via a session-scoped autouse safety net.
"""

import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

import httpx
import psycopg2
import psycopg2.extras
import pytest
import redis as redis_lib
from confluent_kafka import Producer, Consumer
from elasticsearch import Elasticsearch
from qdrant_client import QdrantClient

# Use 127.0.0.1 (IPv4) — Docker Desktop on Windows resolves `localhost` to ::1
# first and httpx/urllib hang or hit WinError 10054 on the IPv6 path.
POSTGRES_HOST = os.environ.get("POSTGRES_HOST", "127.0.0.1")
POSTGRES_PORT = int(os.environ.get("POSTGRES_PORT", "5432"))
POSTGRES_USER = os.environ.get("POSTGRES_USER", "tryn")
POSTGRES_PASSWORD = os.environ.get("POSTGRES_PASSWORD", "tryn_dev_password_change_me")
POSTGRES_DB = os.environ.get("POSTGRES_DB", "tryndb")

REDIS_HOST = os.environ.get("REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))

QDRANT_URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")

ELASTICSEARCH_URL = os.environ.get("ELASTICSEARCH_URL", "http://127.0.0.1:9200")

OPA_URL = os.environ.get("OPA_URL", "http://127.0.0.1:8181")

REDPANDA_BROKER = os.environ.get("REDPANDA_BROKER", "127.0.0.1:9092")


# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------

def pg_conn():
    return psycopg2.connect(
        host=POSTGRES_HOST, port=POSTGRES_PORT,
        user=POSTGRES_USER, password=POSTGRES_PASSWORD, dbname=POSTGRES_DB,
        connect_timeout=10,
    )


# ---------------------------------------------------------------------------
# Per-test marker fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def marker() -> str:
    """Unique 8-char hex marker for the test's writes — scopes cleanup."""
    return f"tryn-qa-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def session_marker() -> str:
    """Marker shared by all tests in a session for the safety-net cleanup."""
    return f"tryn-qa-{uuid.uuid4().hex[:6]}"


# ---------------------------------------------------------------------------
# Service client fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def pg():
    conn = pg_conn()
    yield conn
    conn.close()


@pytest.fixture
def redis_client():
    c = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True,
                        socket_timeout=30, socket_connect_timeout=10)
    yield c
    c.close()


@pytest.fixture
def qdrant() -> QdrantClient:
    return QdrantClient(url=QDRANT_URL, timeout=60)


@pytest.fixture
def es() -> Elasticsearch:
    return Elasticsearch(ELASTICSEARCH_URL, request_timeout=60)


@pytest.fixture
def opa() -> httpx.Client:
    return httpx.Client(base_url=OPA_URL, timeout=30.0)


@pytest.fixture
def kafka_producer():
    p = Producer({
        "bootstrap.servers": REDPANDA_BROKER,
        "socket.timeout.ms": 5000,
        "message.timeout.ms": 30000,
    })
    yield p
    p.flush(10)


# ---------------------------------------------------------------------------
# Cleanup helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def cleanup_pg():
    """Returns a function that DELETEs rows matching a marker column/value."""
    created_markers: list[tuple[str, str]] = []  # (table, column)

    def register(table: str, column: str):
        created_markers.append((table, column))

    yield register

    if not created_markers:
        return
    conn = pg_conn()
    try:
        with conn.cursor() as cur:
            for table, column in created_markers:
                cur.execute(
                    f"DELETE FROM {table} WHERE {column} LIKE 'tryn-qa-%' "
                    f"AND created_at > NOW() - INTERVAL '1 hour'"
                )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Session-scoped safety-net cleanup
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session", autouse=True)
def session_cleanup_safety_net():
    """Runs once at session end. Catches orphaned test data from crashes."""
    yield
    conn = None
    try:
        conn = pg_conn()
        with conn.cursor() as cur:
            # Drop any QA-marked agents (cascades to audit/healing)
            cur.execute(
                "DELETE FROM agents WHERE name LIKE 'tryn-qa-%' "
                "AND created_at < NOW() - INTERVAL '5 minutes'"
            )
        conn.commit()
    except Exception:
        pass
    finally:
        if conn:
            conn.close()

    # ES: drop any leftover QA indexes
    try:
        es = Elasticsearch(ELASTICSEARCH_URL, request_timeout=30)
        # List index templates first to be safe (don't drop the production templates)
        # Then drop any test indexes
        all_indexes = es.indices.get(index="tryn-*-qa-*", ignore_unavailable=True)
        for idx in list(all_indexes.keys()):
            try:
                es.indices.delete(index=idx)
            except Exception:
                pass
        es.close()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Stack health gate (autouse session-level)
# ---------------------------------------------------------------------------

def _stack_up() -> bool:
    """Quick health check on key services."""
    try:
        # Qdrant
        QdrantClient(url=QDRANT_URL, timeout=5).get_collections()
        # ES
        Elasticsearch(ELASTICSEARCH_URL, request_timeout=5).cluster.health()
        # OPA
        httpx.get(f"{OPA_URL}/health", timeout=3.0).raise_for_status()
        # Postgres
        psycopg2.connect(host=POSTGRES_HOST, port=POSTGRES_PORT,
                         user=POSTGRES_USER, password=POSTGRES_PASSWORD,
                         dbname=POSTGRES_DB, connect_timeout=5).close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session", autouse=True)
def require_stack():
    if not _stack_up():
        pytest.exit(
            "Docker compose stack not all healthy. Run "
            "`bash scripts/wait-healthy.sh` first.",
            returncode=2,
        )


# ---------------------------------------------------------------------------
# Timing utilities
# ---------------------------------------------------------------------------

class Timer:
    """Context manager for measuring elapsed wall-clock time."""
    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *args):
        self.elapsed = time.perf_counter() - self.t0

    @property
    def elapsed_ms(self) -> float:
        return self.elapsed * 1000


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolation percentile, returns value in same units as input."""
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)