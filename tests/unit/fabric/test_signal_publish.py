"""
Verify the cross-agent causal-fabric publish path lands on the right
topics with the right envelope.

Tests:
  - publish_flag from agents/gate lands on tryn.gate.flags
  - publish_causal_signal from agents/gate lands on tryn.causal.signals
  - publish_causal_signal from agents/heal lands on tryn.causal.signals
  - all three use the flat doc §6.3 envelope (no nested `payload`)
"""

from __future__ import annotations

import json
import time
import uuid

import pytest
from confluent_kafka import Consumer, KafkaException, TopicPartition

from gate.config import SETTINGS
from gate.fabric import publisher as gate_publisher


def _consume_one(topic: str, request_id: str, timeout: float = 10.0) -> dict | None:
    """Drain the tail of `topic` and return the first message whose payload
    contains `request_id` (or signal_id, for causal-signal messages).

    Skips the test (pytest.skip) if the broker is unreachable from this host —
    see conftest._broker_reachable for the rationale.
    """
    from tests.unit.fabric.conftest import _broker_reachable as _reachable
    broker = SETTINGS.redpanda_broker
    if not _reachable(broker):
        pytest.skip(f"Redpanda broker '{broker}' not reachable from host")
    consumer = Consumer({
        "bootstrap.servers": SETTINGS.redpanda_broker,
        "group.id": f"pytest-fabric-pub-{uuid.uuid4().hex[:8]}",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "socket.timeout.ms": 5000,
    })
    try:
        tp = TopicPartition(topic, 0)
        consumer.assign([tp])
        low, high = consumer.get_watermark_offsets(tp, timeout=5.0)
        start = max(low, high - 100)
        # Tolerate the librdkafka assignment race: a seek issued before the
        # background assignment settles raises _STATE ("Erroneous state").
        # Poll briefly between attempts, then re-seek.
        seek_tp = TopicPartition(topic, 0, start)
        for _ in range(15):
            try:
                consumer.seek(seek_tp)
                break
            except KafkaException:
                consumer.poll(0.2)
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                payload = json.loads(msg.value().decode("utf-8"))
            except Exception:
                continue
            if payload.get("request_id") == request_id or payload.get("signal_id") == request_id:
                return payload
        return None
    finally:
        consumer.close()


pytestmark = pytest.mark.needs_broker


@pytest.fixture(autouse=True)
def _require_broker(broker_available):
    """Per-test: skip if the docker broker isn't usable from this host."""


def test_publish_flag_lands_on_gate_flags():
    rid = f"test-flag-{uuid.uuid4()}"
    gate_publisher.publish_flag(
        flag_type="collusion_detected",
        request_id=rid,
        agent_id="00000000-0000-0000-0000-000000000000",
        resource="orders",
        evidence=[{"agent_id": "a1", "data_type": "pii"}],
        risk_score=0.7,
        otel_trace_id=None,
    )
    gate_publisher.flush(timeout=10.0)
    payload = _consume_one(SETTINGS.redpanda_topic_flags, rid)
    assert payload is not None, f"no flag message landed for {rid}"
    assert payload["flag_type"] == "collusion_detected"
    assert payload["request_id"] == rid
    assert payload["resource"] == "orders"
    assert isinstance(payload["evidence"], list)
    assert payload["risk_score"] == pytest.approx(0.7)


def test_publish_causal_signal_lands_on_causal_topic():
    """Gate publishes an elevated_scrutiny causal signal."""
    sid = f"sig-{uuid.uuid4()}"
    returned_id = gate_publisher.publish_causal_signal(
        signal_type="elevated_scrutiny",
        source="gate",
        target="heal",
        components=["comp-1", "comp-2"],
        agents_involved=["agent-a", "agent-b"],
        reason="collusion_detected",
        resource="orders",
        ttl_seconds=600,
    )
    gate_publisher.flush(timeout=10.0)
    # We don't have a request_id on causal signals, so search by signal_id.
    payload = _consume_one(SETTINGS.redpanda_topic_causal, returned_id)
    assert payload is not None, "no causal signal landed"
    assert payload["signal_type"] == "elevated_scrutiny"
    assert payload["source"] == "gate"
    assert payload["target"] == "heal"
    assert payload["components"] == ["comp-1", "comp-2"]
    assert payload["agents_involved"] == ["agent-a", "agent-b"]
    assert payload["reason"] == "collusion_detected"
    # Flat envelope (no nested `payload` key).
    assert "payload" not in payload
    # expires_at populated by default ttl.
    assert payload["expires_at"]
    # Same signal_id returned by the publisher is embedded in the message.
    assert payload["signal_id"] == returned_id


def test_publish_causal_signal_from_heal_lands_on_causal_topic():
    """Heal publishes a security_investigation causal signal."""
    from heal.fabric import publisher as heal_publisher
    sid = f"heal-sig-{uuid.uuid4()}"
    returned_id = heal_publisher.publish_causal_signal(
        signal_type="security_investigation",
        source="heal",
        target="gate",
        components=["comp-x"],
        agents_involved=[],
        reason="suspicious_failure_pattern",
        failure_category="data_schema_change",
        gate_action="increase_risk_threshold",
        resource="orders",
        ttl_seconds=300,
        otel_trace_id=None,
    )
    heal_publisher.flush(timeout=10.0)
    payload = _consume_one(SETTINGS.redpanda_topic_causal, returned_id)
    assert payload is not None, "no heal causal signal landed"
    assert payload["signal_type"] == "security_investigation"
    assert payload["source"] == "heal"
    assert payload["target"] == "gate"
    assert payload["components"] == ["comp-x"]
    assert payload["failure_category"] == "data_schema_change"
    assert payload["gate_action"] == "increase_risk_threshold"
    assert "payload" not in payload  # flat envelope
    assert payload["expires_at"]