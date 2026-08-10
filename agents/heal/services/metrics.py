"""
Prometheus metrics for Tryn-Heal (Phase 5).

Mirrors ``agents/gate/services/metrics.py`` for Heal-specific operations.
The router (``routers/metrics.py``) serves these in Prometheus text format
at ``GET /metrics``.

Heal emits metrics for: healing cycle counts (by outcome), observation
duration, signal apply/revert counts, fix_memory writes, and graph size.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Iterator

from prometheus_client import Counter, Gauge, Histogram
from prometheus_client.core import REGISTRY


# ---------------------------------------------------------------------------
# Idempotent metric registration
# ---------------------------------------------------------------------------
# v1.0.0 — The cross-suite test conftest (tests/unit/conftest.py) drops
# `services` from sys.modules when swapping sys.path between gate and
# heal test collections. Without protection, re-importing this module
# would call Counter(...) a second time for the same metric name,
# raising `Duplicated timeseries in CollectorRegistry`. We wrap each
# metric helper to first check whether a collector with the same name
# is already registered in the default REGISTRY, and return it instead
# of creating a duplicate. Production behaviour (single import) is
# unchanged — the lookup is a single dict access.

def _existing(name: str):
    """Return the existing collector registered under ``name`` if any."""
    for collector in list(REGISTRY._collector_to_names.keys()):
        names = REGISTRY._collector_to_names.get(collector, ())
        if name in names:
            return collector
    return None


def _counter(name: str, documentation: str, labelnames=()):
    existing = _existing(name)
    if existing is not None:
        return existing
    return Counter(name, documentation, labelnames=labelnames)


def _gauge(name: str, documentation: str, labelnames=()):
    existing = _existing(name)
    if existing is not None:
        return existing
    return Gauge(name, documentation, labelnames=labelnames)


def _histogram(name: str, documentation: str, labelnames=(), **kwargs):
    existing = _existing(name)
    if existing is not None:
        return existing
    return Histogram(name, documentation, labelnames=labelnames, **kwargs)


# ---------------------------------------------------------------------------
# Counters
# ---------------------------------------------------------------------------

HEALING_CYCLE_COUNT = _counter(
    "tryn_heal_healing_cycle_count_total",
    "Total number of Heal recovery cycles run.",
    labelnames=("outcome",),  # success | fail | skipped
)

HEALING_CATEGORY_COUNT = _counter(
    "tryn_heal_failure_category_count_total",
    "Total number of healing cycles by detected failure category.",
    labelnames=("category",),  # code_regression | data_schema_change | ...
)

FIX_MEMORY_WRITE_COUNT = _counter(
    "tryn_heal_fix_memory_write_count_total",
    "Total number of successful writes to the Qdrant fix_memory collection.",
)

OBSERVER_TICK_COUNT = _counter(
    "tryn_heal_observer_tick_count_total",
    "Total number of observer tick cycles.",
    labelnames=("outcome",),  # success | error
)

SIGNAL_PUBLISH_COUNT = _counter(
    "tryn_heal_signal_publish_count_total",
    "Total number of causal-fabric signals published by Heal.",
    labelnames=("signal_type",),  # security_investigation
)

SIGNAL_APPLIED_COUNT = _counter(
    "tryn_heal_signal_applied_count_total",
    "Total number of causal-fabric signals received and applied.",
    labelnames=("signal_type",),  # elevated_scrutiny
)


# ---------------------------------------------------------------------------
# Histograms
# ---------------------------------------------------------------------------

HEALING_DURATION = _histogram(
    "tryn_heal_healing_duration_seconds",
    "Wall-clock duration of a full Heal recovery cycle.",
    buckets=(0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0),
)

OBSERVER_TICK_DURATION = _histogram(
    "tryn_heal_observer_tick_duration_seconds",
    "Wall-clock duration of one observer tick.",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0),
)


# ---------------------------------------------------------------------------
# Gauges
# ---------------------------------------------------------------------------

GRAPH_NODE_COUNT = _gauge(
    "tryn_heal_graph_node_count",
    "Number of nodes currently in Heal's dependency graph.",
)

GRAPH_EDGE_COUNT = _gauge(
    "tryn_heal_graph_edge_count",
    "Number of edges currently in Heal's dependency graph.",
)

ISOLATION_QUEUE_DEPTH = _gauge(
    "tryn_heal_isolation_queue_depth",
    "Number of components currently in Heal's isolation queue.",
)


# ---------------------------------------------------------------------------
# Convenience helpers
# ---------------------------------------------------------------------------

def record_healing_cycle(outcome: str, category: str, duration_seconds: float) -> None:
    try:
        HEALING_CYCLE_COUNT.labels(outcome=outcome).inc()
        HEALING_CATEGORY_COUNT.labels(category=category or "unknown").inc()
        HEALING_DURATION.observe(duration_seconds)
    except Exception:  # noqa: BLE001
        pass


def record_fix_memory_write() -> None:
    try:
        FIX_MEMORY_WRITE_COUNT.inc()
    except Exception:  # noqa: BLE001
        pass


def record_observer_tick(outcome: str, duration_seconds: float) -> None:
    try:
        OBSERVER_TICK_COUNT.labels(outcome=outcome).inc()
        OBSERVER_TICK_DURATION.observe(duration_seconds)
    except Exception:  # noqa: BLE001
        pass


def record_signal_published(signal_type: str) -> None:
    try:
        SIGNAL_PUBLISH_COUNT.labels(signal_type=signal_type).inc()
    except Exception:  # noqa: BLE001
        pass


def record_signal_applied(signal_type: str) -> None:
    try:
        SIGNAL_APPLIED_COUNT.labels(signal_type=signal_type).inc()
    except Exception:  # noqa: BLE001
        pass


def set_graph_metrics(nodes: int, edges: int) -> None:
    try:
        GRAPH_NODE_COUNT.set(nodes)
        GRAPH_EDGE_COUNT.set(edges)
    except Exception:  # noqa: BLE001
        pass


def set_isolation_queue_depth(depth: int) -> None:
    try:
        ISOLATION_QUEUE_DEPTH.set(depth)
    except Exception:  # noqa: BLE001
        pass


@contextmanager
def time_observer_tick() -> Iterator[dict]:
    state: dict = {"outcome": "success"}
    start = time.perf_counter()
    try:
        yield state
    finally:
        record_observer_tick(state["outcome"], time.perf_counter() - start)
