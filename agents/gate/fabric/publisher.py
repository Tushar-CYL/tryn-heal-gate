"""
Redpanda publisher for Tryn-Gate.

Best-effort JSON producer for the six causal-fabric topics that Gate owns
(doc §6.2):
  - tryn.gate.decisions  — every final decision (approve/block/escalate-final)
  - tryn.gate.flags      — high-priority flags (collusion, drift spike)
  - tryn.causal.signals  — bidirectional structured signals

`confluent_kafka` is imported lazily so that importing this module does not
require the native librdkafka DLL to be loadable. On hosts where it isn't
(e.g. Windows Application Control blocks it), every call becomes a logged
no-op — the rest of the agent still works.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from agents.gate.config import SETTINGS


log = logging.getLogger("gate.fabric.publisher")

_Producer: Any = None
_PRODUCER: Any = None
_LOCK = threading.Lock()


def _producer() -> Optional[Any]:
    """Lazily construct the Kafka Producer. Returns None if unavailable."""
    global _Producer, _PRODUCER
    if _PRODUCER is not None:
        return _PRODUCER
    try:
        if _Producer is None:
            from confluent_kafka import Producer as _KProducer
            _Producer = _KProducer
        with _LOCK:
            if _PRODUCER is None:
                _PRODUCER = _Producer({
                    "bootstrap.servers": SETTINGS.redpanda_broker,
                    "enable.idempotence": True,
                    "socket.timeout.ms": 5000,
                    "message.timeout.ms": 10000,
                    "acks": "all",
                })
        return _PRODUCER
    except Exception as exc:  # noqa: BLE001
        log.warning("kafka producer unavailable: %r — fabric emits are no-ops", exc)
        return None


def _delivery(err: Any, msg: Any) -> None:
    if err is not None:
        log.warning("redpanda delivery failed: %r", err)


def _emit(topic: str, key: str, payload: dict[str, Any]) -> None:
    try:
        producer = _producer()
        if producer is None:
            return
        producer.produce(
            topic,
            key=key.encode("utf-8"),
            value=json.dumps(payload, default=str).encode("utf-8"),
            callback=_delivery,
        )
        producer.poll(0)
    except Exception as exc:  # noqa: BLE001
        log.warning("publish to %s failed: %r", topic, exc)


def _iso_now(offset_seconds: int = 0) -> str:
    ts = datetime.now(timezone.utc).timestamp() + offset_seconds
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Existing API (do not break — tests/unit/gate/test_decision_event_published.py
# imports `from gate.fabric import publisher` and calls publish_decision).
# ---------------------------------------------------------------------------


def publish_decision(
    request_id: str,
    agent_id: str,
    decision: str,
    risk_score: float,
    resource: str,
    action: str,
    semantic_flag: bool,
    drift_flag: bool,
    collusion_flag: bool,
    opa_result: Optional[str] = None,
    llm_called: bool = False,
    reasons: Optional[list[str]] = None,
    approver_email: Optional[str] = None,
    otel_trace_id: Optional[str] = None,
) -> None:
    """Publish a decision event to the tryn.gate.decisions topic (doc §6.2).

    Best-effort: if Redpanda is down, log and continue. The audit log is the
    source of truth — the topic is for cross-agent fabric signals.
    """
    payload = {
        "request_id": request_id,
        "agent_id": agent_id,
        "decision": decision,
        "risk_score": risk_score,
        "resource": resource,
        "action": action,
        "semantic_flag": semantic_flag,
        "drift_flag": drift_flag,
        "collusion_flag": collusion_flag,
        "opa_result": opa_result,
        "llm_called": llm_called,
        "reasons": reasons or [],
        "approver_email": approver_email,
        "otel_trace_id": otel_trace_id,
    }
    _emit(SETTINGS.redpanda_topic_decisions, request_id, payload)


# ---------------------------------------------------------------------------
# Phase 4 — new high-priority flag topic (doc §6.3).
# ---------------------------------------------------------------------------


def publish_flag(
    flag_type: str,
    request_id: str,
    agent_id: str,
    resource: str = "",
    evidence: Optional[list[dict[str, Any]]] = None,
    risk_score: float = 0.0,
    otel_trace_id: Optional[str] = None,
) -> None:
    """Emit a high-priority flag event on tryn.gate.flags.

    Used by node_check_collusion (flag_type="collusion_detected") and
    node_check_drift (flag_type="drift_spike"). Heal's consumer_loop reads
    this topic and forwards to its blast-radius bias (Phase 4).
    """
    payload = {
        "flag_type": flag_type,
        "request_id": request_id,
        "agent_id": agent_id,
        "resource": resource,
        "evidence": evidence or [],
        "risk_score": risk_score,
        "otel_trace_id": otel_trace_id,
        "emitted_at": _iso_now(),
    }
    _emit(SETTINGS.redpanda_topic_flags, request_id, payload)


# ---------------------------------------------------------------------------
# Phase 4 — causal-signal topic (doc §6.3 / §18). Flat envelope, matches the
# spec fields directly on the wire (no nested `payload` wrapper).
# ---------------------------------------------------------------------------


def publish_causal_signal(
    signal_type: str,
    source: str,
    target: str,
    components: Optional[list[str]] = None,
    agents_involved: Optional[list[str]] = None,
    reason: str = "",
    failure_category: Optional[str] = None,
    gate_action: Optional[str] = None,
    resource: Optional[str] = None,
    expires_at: Optional[str] = None,
    ttl_seconds: Optional[int] = None,
    otel_trace_id: Optional[str] = None,
) -> str:
    """Emit a structured bidirectional signal on tryn.causal.signals.

    Returns the signal_id assigned to the message (also embedded in the
    payload so receivers can dedupe). If expires_at is not given, defaults
    to ttl_seconds from now (default SIGNAl_DEFAULT_TTL_SECONDS).
    """
    if not expires_at:
        ttl = ttl_seconds if ttl_seconds is not None else SETTINGS.signal_default_ttl_seconds
        expires_at = _iso_now(ttl)
    signal_id = str(uuid.uuid4())
    payload = {
        "signal_id": signal_id,
        "signal_type": signal_type,
        "source": source,
        "target": target,
        "components": components or [],
        "agents_involved": agents_involved or [],
        "reason": reason,
        "failure_category": failure_category,
        "gate_action": gate_action,
        "resource": resource,
        "expires_at": expires_at,
        "emitted_at": _iso_now(),
        "otel_trace_id": otel_trace_id,
    }
    _emit(SETTINGS.redpanda_topic_causal, f"{source}:{signal_type}", payload)
    return signal_id


def flush(timeout: float = 5.0) -> int:
    """Flush outstanding messages. Returns the number still queued."""
    try:
        return int(_producer().flush(timeout))
    except Exception as exc:  # noqa: BLE001
        log.warning("flush failed: %r", exc)
        return -1