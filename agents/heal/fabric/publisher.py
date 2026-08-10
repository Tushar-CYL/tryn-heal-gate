"""
Redpanda publisher for Tryn-Heal.

Best-effort JSON producer for the three Heal-side topics.

`confluent_kafka` is imported lazily so that importing this module does not
require the native librdkafka DLL to be loadable. On hosts where it isn't
(e.g. Windows Application Control blocks it), every call becomes a logged
no-op — the rest of the agent still works.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from agents.heal.config import SETTINGS


log = logging.getLogger("heal.fabric.publisher")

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
            return  # librdkafka unavailable on this host — best-effort no-op
        producer.produce(
            topic,
            key=key.encode("utf-8"),
            value=json.dumps(payload, default=str).encode("utf-8"),
            callback=_delivery,
        )
        producer.poll(0)
    except Exception as exc:  # noqa: BLE001
        log.warning("publish to %s failed: %r", topic, exc)


def publish_resolution(
    healing_id: str,
    component_id: str,
    pipeline_id: str,
    success: bool,
    failure_category: Optional[str] = None,
    fix_action: Optional[dict[str, Any]] = None,
    otel_trace_id: Optional[str] = None,
) -> None:
    """Emit a resolution event on tryn.heal.resolutions."""
    _emit(
        SETTINGS.redpanda_topic_resolutions,
        healing_id,
        {
            "healing_id": healing_id,
            "component_id": component_id,
            "pipeline_id": pipeline_id,
            "success": success,
            "failure_category": failure_category,
            "fix_action": fix_action,
            "otel_trace_id": otel_trace_id,
        },
    )


def publish_degraded(component_id: str, pipeline_id: str, healing_id: Optional[str] = None) -> None:
    """Emit a degraded-mode event on tryn.heal.degraded (when we isolate a component)."""
    _emit(
        SETTINGS.redpanda_topic_degraded,
        component_id,
        {
            "component_id": component_id,
            "pipeline_id": pipeline_id,
            "healing_id": healing_id,
            "state": "isolated",
        },
    )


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
    """Emit a structured bidirectional signal on tryn.causal.signals (doc §18).

    Returns the assigned signal_id. If expires_at is not given, defaults to
    ttl_seconds from now (default SETTINGS.signal_default_ttl_seconds).

    The envelope matches doc §6.3 — flat fields on the wire:
        signal_type, source, target, components, agents_involved,
        reason, failure_category, gate_action, resource, expires_at,
        signal_id, otel_trace_id.
    """
    if not expires_at:
        from datetime import datetime, timezone
        ttl = ttl_seconds if ttl_seconds is not None else SETTINGS.signal_default_ttl_seconds
        ts = datetime.now(timezone.utc).timestamp() + ttl
        expires_at = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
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
        "emitted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "otel_trace_id": otel_trace_id,
    }
    _emit(SETTINGS.redpanda_topic_causal, f"{source}:{signal_type}", payload)
    return signal_id


def flush(timeout: float = 5.0) -> int:
    try:
        return int(_producer().flush(timeout))
    except Exception as exc:  # noqa: BLE001
        log.warning("flush failed: %r", exc)
        return -1
