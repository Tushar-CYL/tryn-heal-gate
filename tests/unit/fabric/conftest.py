"""
Conftest for tests/unit/fabric — the cross-agent causal-fabric tests.

These tests touch both agents' fabric modules and need to talk to a
live Redpanda on 127.0.0.1 (the docker-compose host port). We mirror the
agents/heal/conftest.py HOST_ENV block so SETTINGS resolves to the
host-side broker BEFORE any agent module is imported.

sys.path order: HEAL_DIR > GATE_DIR > AGENTS_DIR. That way `from agent
import ...` resolves to heal's agent.py, `from gate.X import ...`
resolves to the gate module, and the `pythonpath = agents` pytest.ini
entry also works because AGENTS_DIR is still on the path.
"""

from __future__ import annotations

import os
import sys
import socket as _socket
import struct as _struct
import uuid as _uuid
from pathlib import Path

import pytest

# Register custom markers so pytest doesn't emit PytestUnknownMarkWarning.
# Tests opt-in via @pytest.mark.needs_broker (or by taking the
# broker_available fixture).
def pytest_configure(config):
    config.addinivalue_line("markers", "needs_broker: test requires a reachable Redpanda broker")

# These env vars must be set BEFORE any `from config import SETTINGS`
# (SETTINGS is a frozen dataclass populated at import time).
HOST_ENV = {
    "PG_HOST": "127.0.0.1",
    "REDIS_HOST": "127.0.0.1",
    "QDRANT_HOST": "127.0.0.1",
    "ELASTICSEARCH_URL": "http://127.0.0.1:9200",
    "LITELLM_URL": "http://127.0.0.1:4000",
    "VAULT_URL": "http://127.0.0.1:8200",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4317",
    "REDPANDA_BROKER": "127.0.0.1:9092",
    # Disable autostarts inside test processes — tests drive threads manually.
    "HEAL_OBSERVER_AUTOSTART": "0",
    "HEAL_FABRIC_AUTOSTART": "0",
}
for _k, _v in HOST_ENV.items():
    os.environ.setdefault(_k, _v)

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
HEAL_DIR = REPO_ROOT / "agents" / "heal"
GATE_DIR = REPO_ROOT / "agents" / "gate"
AGENTS_DIR = REPO_ROOT / "agents"

# AGENTS_DIR must be on sys.path so absolute imports like
# `from agents.gate.config import SETTINGS` resolve. Put it first.
# Then HEAL_DIR > GATE_DIR so the bare `from agent import ...` form
# resolves to heal's agent.py.
for p in (HEAL_DIR, GATE_DIR, AGENTS_DIR):
    p_str = str(p)
    while p_str in sys.path:
        sys.path.remove(p_str)
    sys.path.append(p_str)
sys.path.insert(0, str(AGENTS_DIR))
sys.path.insert(0, str(GATE_DIR))
sys.path.insert(0, str(HEAL_DIR))


# ---------------------------------------------------------------------------
# Skip broker-touching tests when the docker-network Redpanda broker isn't
# reachable from this host. The Phase 2/3 in-container test runner can reach
# the broker via the docker network; from the WSL2 host, librdkafka fails to
# resolve the advertised hostname. We probe once at session start and stash
# the result on pytest so individual tests can opt in.
# ---------------------------------------------------------------------------

import socket as _socket
import struct as _struct


def _broker_reachable(broker: str) -> bool:
    """Return True only if librdkafka can connect + get metadata.

    librdkafka is not imported at conftest time; we use a tiny raw-Kafka
    ApiVersions request to validate the broker speaks Kafka protocol. That
    avoids hard-importing confluent_kafka in this conftest (the user's
    machine may have it DLL-blocked)."""
    host, _, port = broker.partition(":")
    try:
        port_i = int(port)
    except ValueError:
        return False
    try:
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        s.settimeout(3.0)
        s.connect((host, port_i))
        # ApiVersions request v0: api_key=18, api_version=0, correlation_id=1,
        # client_id="probe". Body is empty for v0.
        client_id = b"probe"
        header = _struct.pack(">hhih", 18, 0, 1, len(client_id)) + client_id
        s.sendall(_struct.pack(">i", len(header)) + header)
        size_b = s.recv(4)
        if len(size_b) != 4:
            return False
        size = _struct.unpack(">i", size_b)[0]
        if size <= 0 or size > 65536:
            return False
        # Read at least 4 bytes (correlation_id) to confirm a real Kafka reply.
        _ = s.recv(min(size, 4096))
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


_BROKER = os.environ.get("REDPANDA_BROKER", "127.0.0.1:9092")
_BROKER_OK = _broker_reachable(_BROKER)


def pytest_collection_modifyitems(config, items):
    """Skip tests marked `needs_broker` when the docker broker isn't reachable.

    Reachability = librdkafka can complete an ApiVersions request. That is
    more strict than just raw TCP: librdkafka talks Kafka protocol, and
    ApiVersions is the first thing it sends. If librdkafka is missing the
    broker's advertised hostname is unresolvable from this host, ApiVersions
    times out. We use a tiny raw-socket probe here so we don't import
    confluent_kafka at conftest time (DLL may be blocked on some hosts)."""
    skip = pytest.mark.skip(reason=f"Redpanda broker '{_BROKER}' unreachable from host")
    for item in items:
        if "needs_broker" in item.keywords and not _BROKER_OK:
            item.add_marker(skip)


@pytest.fixture
def broker_available():
    """Per-test fixture: skip if the broker isn't usable from this host.

    Use this in tests that call librdkafka directly — the conftest-level
    probe can pass on raw TCP but still fail inside librdkafka because
    librdkafka follows the broker's advertised hostname (e.g. 'redpanda:9092')
    which the host may not be able to resolve. This fixture opens a real
    Consumer and asks for watermark offsets on an existing topic — that
    forces the second connection to the advertised hostname and surfaces the
    reachability gap.
    """
    if not _BROKER_OK:
        pytest.skip(f"Redpanda broker '{_BROKER}' unreachable (raw TCP)")
    try:
        from confluent_kafka import Consumer, TopicPartition
        c = Consumer({
            "bootstrap.servers": _BROKER,
            "group.id": f"pytest-broker-probe-{_uuid.uuid4().hex[:6]}",
            "socket.timeout.ms": 5000,
        })
        try:
            tp = TopicPartition("tryn.gate.flags", 0)
            c.get_watermark_offsets(tp, timeout=5.0)
        finally:
            c.close()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Redpanda broker '{_BROKER}' not usable from host: {exc!r}")