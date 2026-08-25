"""
Verify a decision event lands on the tryn.gate.decisions topic.

We bypass the FastAPI layer and call the publisher directly. Then we
consume from the topic with `assign()` (per memory note) and assert the
message arrived.
"""

from __future__ import annotations

import json
import time
import uuid

import pytest
from confluent_kafka import Consumer, KafkaException, TopicPartition

from gate.config import SETTINGS
from gate.fabric import publisher


def test_publish_decision_lands_on_topic():
    """Publish a single event from the publisher and consume it back."""
    rid = f"test-{uuid.uuid4()}"
    publisher.publish_decision(
        request_id=rid,
        agent_id="00000000-0000-0000-0000-000000000000",
        decision="approve",
        risk_score=0.1,
        resource="orders",
        action="read",
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        opa_result="allow",
        llm_called=False,
        reasons=["test"],
        approver_email=None,
        otel_trace_id=None,
    )

    # Flush to ensure the message is delivered before consuming.
    remaining = publisher.flush(timeout=10.0)
    assert remaining >= 0  # 0 == fully drained

    # Consume from the topic and look for the request id.
    consumer = Consumer({
        "bootstrap.servers": SETTINGS.redpanda_broker,
        "group.id": f"pytest-publish-{uuid.uuid4().hex[:8]}",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "socket.timeout.ms": 5000,
    })
    try:
        tp = TopicPartition(SETTINGS.redpanda_topic_decisions, 0)
        consumer.assign([tp])
        # Get current high watermark and read backwards from there.
        low, high = consumer.get_watermark_offsets(tp, timeout=5.0)
        start = max(low, high - 50)
        # Tolerate the librdkafka assignment race: a seek issued before the
        # background assignment settles raises _STATE ("Erroneous state").
        # This surfaces under load (full-suite runs). Poll briefly between
        # attempts, then re-seek.
        seek_tp = TopicPartition(SETTINGS.redpanda_topic_decisions, 0, start)
        for _ in range(15):
            try:
                consumer.seek(seek_tp)
                break
            except KafkaException:
                consumer.poll(0.2)

        deadline = time.time() + 15.0
        seen = False
        while time.time() < deadline and not seen:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                payload = json.loads(msg.value().decode("utf-8"))
            except Exception:
                continue
            if payload.get("request_id") == rid:
                seen = True
                assert payload["decision"] == "approve"
        assert seen, f"did not see request_id={rid} on {SETTINGS.redpanda_topic_decisions}"
    finally:
        consumer.close()
