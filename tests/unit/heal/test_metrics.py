"""
Unit tests for the Heal /metrics endpoint (Phase 5).

Verifies that:
  * GET /metrics returns 200 with the Prometheus text exposition format.
  * The custom Heal metrics series are registered (Counter/Histogram/Gauge).
  * Helpers in services/metrics.py bump the right series.

The conftest in tests/unit/heal/ adds an autouse fixture that pins
sys.path to heal's directory and purges any cached modules that came
from gate's directory. The ``heal_metrics`` and ``heal_app`` fixtures
defined here just import the modules under the right path.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def heal_metrics():
    """Yield heal's services.metrics module."""
    _pin_heal_path()
    from services import metrics  # noqa: F401  -- heal's services package

    return metrics


@pytest.fixture
def heal_app():
    """Yield heal's FastAPI app."""
    _pin_heal_path()
    from main import app  # noqa: F401  -- heal's main

    return app


def _pin_heal_path() -> None:
    """Make heal's directory win bare-name imports for THIS test."""
    import sys
    from pathlib import Path

    HEAL_DIR = str((Path(__file__).resolve().parents[3] / "agents" / "heal"))
    GATE_DIR = str((Path(__file__).resolve().parents[3] / "agents" / "gate"))
    for mod in list(sys.modules):
        mod_obj = sys.modules.get(mod)
        mod_file = getattr(mod_obj, "__file__", None) or ""
        if mod_file.startswith(GATE_DIR):
            sys.modules.pop(mod, None)
    while HEAL_DIR in sys.path:
        sys.path.remove(HEAL_DIR)
    sys.path.insert(0, HEAL_DIR)


def test_metrics_endpoint_returns_prometheus_text(heal_app):
    """GET /metrics returns 200 with text/plain content type."""
    client = TestClient(heal_app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers.get("content-type", "")


def test_metrics_endpoint_includes_heal_series(heal_app):
    """The /metrics body must declare the tryn_heal_ Counter / Histogram / Gauge series."""
    client = TestClient(heal_app)
    resp = client.get("/metrics")
    body = resp.text
    # Counters
    assert "tryn_heal_healing_cycle_count_total" in body
    assert "tryn_heal_failure_category_count_total" in body
    assert "tryn_heal_fix_memory_write_count_total" in body
    assert "tryn_heal_observer_tick_count_total" in body
    assert "tryn_heal_signal_publish_count_total" in body
    assert "tryn_heal_signal_applied_count_total" in body
    # Histograms
    assert "tryn_heal_healing_duration_seconds" in body
    assert "tryn_heal_observer_tick_duration_seconds" in body
    # Gauges
    assert "tryn_heal_graph_node_count" in body
    assert "tryn_heal_graph_edge_count" in body
    assert "tryn_heal_isolation_queue_depth" in body


def test_record_healing_cycle_bumps_counter(heal_metrics):
    """record_healing_cycle() bumps both cycle_count and category_count."""
    heal_metrics.record_healing_cycle(outcome="success", category="drift", duration_seconds=1.5)
    assert (
        heal_metrics.HEALING_CYCLE_COUNT.labels(outcome="success")._value.get() >= 1
    )
    assert (
        heal_metrics.HEALING_CATEGORY_COUNT.labels(category="drift")._value.get() >= 1
    )


def test_record_fix_memory_write_bumps_counter(heal_metrics):
    """record_fix_memory_write() bumps the FIX_MEMORY_WRITE_COUNT counter."""
    heal_metrics.record_fix_memory_write()
    assert heal_metrics.FIX_MEMORY_WRITE_COUNT._value.get() >= 1


def test_record_signal_published_creates_labelled_counter(heal_metrics):
    """record_signal_published() bumps the labelled signal_publish_count counter."""
    heal_metrics.record_signal_published("security_investigation")
    assert (
        heal_metrics.SIGNAL_PUBLISH_COUNT.labels(signal_type="security_investigation")._value.get()
        >= 1
    )


def test_set_graph_metrics_updates_gauges(heal_metrics):
    """set_graph_metrics() sets the node/edge gauges."""
    heal_metrics.set_graph_metrics(42, 17)
    assert heal_metrics.GRAPH_NODE_COUNT._value.get() == 42
    assert heal_metrics.GRAPH_EDGE_COUNT._value.get() == 17
