"""
Prometheus metrics for Tryn-Gate (Phase 5).

Exposes a small set of counters/histograms that decision-emitting code can
bump without importing the HTTP router. The router (``routers/metrics.py``)
serves these in Prometheus text format at ``GET /metrics``.

Design choices:

- Counters are module-level singletons via ``prometheus_client.Counter(...)``.
  v1.0.0 — wrapped in ``_counter``/``_histogram`` helpers that dedupe against
  the default REGISTRY by name so re-import (which the cross-suite test
  conftest triggers when swapping between gate and heal) does not raise
  ``Duplicated timeseries in CollectorRegistry``.
- We don't enable ``start_http_server`` here — the FastAPI app owns the
  HTTP lifecycle, so the metrics endpoint lives on the same port as the
  rest of the API.
- No high-cardinality labels (no agent_id, no request_id) — Prometheus
  storage would explode. Labels are bounded: ``decision`` (allow/deny/
  escalate), ``flag`` (collusion/drift/semantic), ``outcome`` (success/
  fail/unreachable).
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Iterator

from prometheus_client import Counter, Histogram
from prometheus_client.core import REGISTRY


# ---------------------------------------------------------------------------
# Idempotent metric registration (see agents/heal/services/metrics.py).
# ---------------------------------------------------------------------------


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


def _histogram(name: str, documentation: str, labelnames=(), **kwargs):
    existing = _existing(name)
    if existing is not None:
        return existing
    return Histogram(name, documentation, labelnames=labelnames, **kwargs)


# ---------------------------------------------------------------------------
# Counters
# ---------------------------------------------------------------------------

DECISION_COUNT = _counter(
    "tryn_gate_decision_count_total",
    "Total number of final Gate decisions emitted.",
    labelnames=("decision",),  # allow | deny | escalate
)

FLAG_COUNT = _counter(
    "tryn_gate_flag_count_total",
    "Total number of high-priority flags raised by Gate.",
    labelnames=("flag_type",),  # collusion_detected | drift_spike | semantic
)

LLM_CALL_COUNT = _counter(
    "tryn_gate_llm_call_count_total",
    "Total number of LiteLLM judge calls made.",
    labelnames=("outcome",),  # success | fail | skipped
)

OPA_CALL_COUNT = _counter(
    "tryn_gate_opa_call_count_total",
    "Total number of OPA policy evaluations made.",
    labelnames=("result",),  # allow | deny | escalate | error
)

SIGNAL_PUBLISH_COUNT = _counter(
    "tryn_gate_signal_publish_count_total",
    "Total number of causal-fabric signals published.",
    labelnames=("signal_type",),  # elevated_scrutiny
)

SIGNAL_APPLIED_COUNT = _counter(
    "tryn_gate_signal_applied_count_total",
    "Total number of causal-fabric signals received and applied.",
    labelnames=("signal_type",),  # security_investigation
)


# ---------------------------------------------------------------------------
# Histograms
# ---------------------------------------------------------------------------

LLM_CALL_DURATION = _histogram(
    "tryn_gate_llm_call_duration_seconds",
    "Wall-clock duration of LiteLLM judge calls.",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0),
)

RISK_SCORE = _histogram(
    "tryn_gate_risk_score",
    "Distribution of computed risk scores (0..1) for Gate decisions.",
    buckets=(0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95),
)


# ---------------------------------------------------------------------------
# Convenience helpers — these are the only things decision code calls.
# ---------------------------------------------------------------------------

def record_decision(decision: str) -> None:
    """Bump DECISION_COUNT for a final decision (allow/deny/escalate)."""
    try:
        DECISION_COUNT.labels(decision=decision).inc()
    except Exception:  # noqa: BLE001
        # Metrics must never crash the request path.
        pass


def record_flag(flag_type: str) -> None:
    """Bump FLAG_COUNT for a raised flag."""
    try:
        FLAG_COUNT.labels(flag_type=flag_type).inc()
    except Exception:  # noqa: BLE001
        pass


def record_llm_call(outcome: str, duration_seconds: float) -> None:
    """Bump LLM_CALL_COUNT and observe LLM_CALL_DURATION.

    ``outcome`` is one of: ``success``, ``fail``, ``skipped``.
    """
    try:
        LLM_CALL_COUNT.labels(outcome=outcome).inc()
        LLM_CALL_DURATION.observe(duration_seconds)
    except Exception:  # noqa: BLE001
        pass


def record_opa_call(result: str) -> None:
    """Bump OPA_CALL_COUNT for a single OPA evaluation."""
    try:
        OPA_CALL_COUNT.labels(result=result).inc()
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


def record_risk_score(score: float) -> None:
    try:
        RISK_SCORE.observe(max(0.0, min(1.0, float(score))))
    except Exception:  # noqa: BLE001
        pass


@contextmanager
def time_llm_call() -> Iterator[dict]:
    """Context manager that yields a mutable dict the caller can fill with
    ``outcome`` and that observes LLM_CALL_DURATION on exit."""
    state: dict = {"outcome": "fail"}
    start = time.perf_counter()
    try:
        yield state
    finally:
        record_llm_call(state["outcome"], time.perf_counter() - start)
