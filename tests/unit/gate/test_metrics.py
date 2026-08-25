"""
Unit tests for the Gate /metrics endpoint (Phase 5).

Verifies that:
  * GET /metrics returns 200 with the Prometheus text exposition format.
  * The custom Gate metrics series are registered (Counter/Histogram).
  * Helpers in services/metrics.py bump the right counters.

Imports are package-qualified (``gate.services.metrics``, ``gate.main``) and
``agents/`` is on sys.path via pytest.ini (pythonpath=agents), so gate and
heal never collide on bare module names. The fixtures below just import the
modules directly.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def gate_metrics():
    """Yield gate's services.metrics module."""
    from gate.services import metrics  # noqa: F401  -- gate's services package

    return metrics


@pytest.fixture
def gate_app():
    """Yield gate's FastAPI app."""
    from gate.main import app  # noqa: F401  -- gate's main

    return app


def test_metrics_endpoint_returns_prometheus_text(gate_app):
    """GET /metrics returns 200 with text/plain content type."""
    client = TestClient(gate_app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers.get("content-type", "")


def test_metrics_endpoint_includes_gate_counters(gate_app):
    """The /metrics body must declare the tryn_gate_ Counter / Histogram series."""
    client = TestClient(gate_app)
    resp = client.get("/metrics")
    body = resp.text
    # Counters
    assert "tryn_gate_decision_count_total" in body
    assert "tryn_gate_flag_count_total" in body
    assert "tryn_gate_llm_call_count_total" in body
    assert "tryn_gate_opa_call_count_total" in body
    assert "tryn_gate_signal_publish_count_total" in body
    assert "tryn_gate_signal_applied_count_total" in body
    # Histograms
    assert "tryn_gate_llm_call_duration_seconds" in body
    assert "tryn_gate_risk_score" in body


def test_record_decision_bumps_counter(gate_metrics):
    """Calling record_decision() must add a labelled sample to the Counter."""
    gate_metrics.record_decision("allow")
    assert gate_metrics.DECISION_COUNT.labels(decision="allow")._value.get() >= 1


def test_record_flag_creates_labelled_counter(gate_metrics):
    """record_flag() must bump the Counter under the right flag_type label."""
    gate_metrics.record_flag("drift_spike")
    assert gate_metrics.FLAG_COUNT.labels(flag_type="drift_spike")._value.get() >= 1


def test_record_signal_published_creates_labelled_counter(gate_metrics):
    """record_signal_published() bumps the signal_publish_count_total counter."""
    gate_metrics.record_signal_published("elevated_scrutiny")
    assert (
        gate_metrics.SIGNAL_PUBLISH_COUNT.labels(signal_type="elevated_scrutiny")._value.get()
        >= 1
    )


def test_record_opa_call_creates_labelled_counter(gate_metrics):
    """record_opa_call() bumps the OPA counter."""
    gate_metrics.record_opa_call("allow")
    assert gate_metrics.OPA_CALL_COUNT.labels(result="allow")._value.get() >= 1


def test_record_risk_score_observation(gate_metrics):
    """record_risk_score() must register an observation in the histogram."""
    gate_metrics.record_risk_score(0.42)
    assert gate_metrics.RISK_SCORE._sum.get() >= 0.4
