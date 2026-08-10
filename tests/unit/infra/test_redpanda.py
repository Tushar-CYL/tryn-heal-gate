"""
Redpanda (Kafka-compatible) produce/consume roundtrip test.
Verifies the topics from doc §6.2 exist and a message flows through.
"""

import os
import time
import uuid
import pytest
from confluent_kafka import Producer, Consumer, KafkaError, KafkaException

# Tests run from the host, so use the external Redpanda port. The broker
# advertises "redpanda:9092" internally; from outside the docker network
# we must reach it via the host-mapped port (9093 by default).
BROKER = os.environ.get("REDPANDA_BROKER", "127.0.0.1:9093")
EXPECTED_TOPICS = [
    "tryn.gate.decisions",
    "tryn.gate.flags",
    "tryn.pipeline.failures",
    "tryn.heal.resolutions",
    "tryn.heal.degraded",
    "tryn.causal.signals",
]


def _make_producer():
    return Producer({
        "bootstrap.servers": BROKER,
        "socket.timeout.ms": 5000,
        "message.timeout.ms": 20000,
    })


def _make_consumer(group_id: str, topic: str):
    consumer = Consumer({
        "bootstrap.servers": BROKER,
        "group.id": group_id,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "session.timeout.ms": 10000,
    })
    # Use assign() not subscribe() — group coordinator can lag 10+s on fresh
    # consumer groups, and we'd see 0 messages before the 30s deadline.
    from confluent_kafka import TopicPartition, OFFSET_BEGINNING
    md = consumer.list_topics(topic, timeout=10)
    parts = list(md.topics[topic].partitions.keys())
    consumer.assign([TopicPartition(topic, p, OFFSET_BEGINNING) for p in parts])
    return consumer


def test_redpanda_broker_reachable():
    """Smoke test: create a producer and request metadata."""
    producer = _make_producer()
    metadata = producer.list_topics(timeout=10)
    assert metadata.brokers, "no brokers returned from metadata"
    broker_ids = list(metadata.brokers.keys())
    assert len(broker_ids) >= 1


@pytest.mark.parametrize("topic", EXPECTED_TOPICS)
def test_topic_exists(topic):
    producer = _make_producer()
    metadata = producer.list_topics(topic=topic, timeout=10)
    assert topic in metadata.topics, f"topic {topic!r} missing"
    topic_metadata = metadata.topics[topic]
    assert topic_metadata.error is None or topic_metadata.error.code() == KafkaError.NO_ERROR, \
        f"topic {topic!r} has error: {topic_metadata.error}"


def test_produce_and_consume_roundtrip():
    """Send a message to tryn.gate.decisions, consume it back."""
    topic = "tryn.gate.decisions"
    # Use a unique marker per run so we can identify OUR message even if
    # other test runs left messages on this shared topic.
    marker = f"tryn-roundtrip-{uuid.uuid4()}"
    payload = {
        "decision": "approve",
        "agent_id": marker,
        "request_id": marker,
        "risk_score": 0.1,
    }
    payload_str = str(payload).encode("utf-8")

    producer = _make_producer()
    producer.produce(topic, value=payload_str)
    producer.flush(10)
    # flush() returns the number of messages still in queue; must be 0
    assert producer.flush(5) == 0, "producer still has unflushed messages"

    group_id = f"tryn-test-{uuid.uuid4()}"
    consumer = _make_consumer(group_id, topic)
    try:
        deadline = time.time() + 30
        received = None
        while time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    continue
                raise KafkaException(msg.error())
            # Skip messages from other test runs that share this topic.
            if marker not in msg.value().decode("utf-8", errors="ignore"):
                continue
            received = msg.value()
            break

        assert received is not None, f"did not receive our message (marker={marker}) within 30s"
        assert marker.encode() in received, "received message does not contain our marker"
    finally:
        consumer.close()


# ---------------------------------------------------------------------------
# Weak-point tests — verify production-grade Kafka semantics, not just
# "produce + consume works once".
# ---------------------------------------------------------------------------


def test_idempotent_producer_enabled():
    """With `enable.idempotence=true`, the broker assigns producer IDs and
    sequence numbers to dedupe retries. Verify this config is accepted and
    produces still flow.
    """
    import json
    marker = f"tryn-idempotent-{uuid.uuid4().hex[:8]}"
    n = 100

    producer = Producer({
        "bootstrap.servers": BROKER,
        "enable.idempotence": True,
        "socket.timeout.ms": 5000,
        "message.timeout.ms": 30000,
    })
    for i in range(n):
        producer.produce(
            "tryn.gate.decisions",
            key=f"k-{i}".encode(),
            value=json.dumps({"marker": marker, "i": i}).encode(),
        )
    assert producer.flush(30) == 0, "producer failed to flush idempotently"

    # Verify all messages landed (no dedup loss for fresh keys).
    consumer = _make_consumer(f"idempotent-test-{uuid.uuid4()}", "tryn.gate.decisions")
    try:
        seen = 0
        deadline = time.time() + 30
        while seen < n and time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                data = json.loads(msg.value())
                if data.get("marker") == marker:
                    seen += 1
            except Exception:
                continue
        assert seen == n, f"only saw {seen}/{n} idempotent messages"
    finally:
        consumer.close()


def test_topic_partition_assignment():
    """Verify the topic has at least one partition. Producing messages with
    the same key should always land on the same partition (key-hashed). With
    different keys, the producer distributes across available partitions.
    """
    import json
    producer = _make_producer()
    metadata = producer.list_topics(topic="tryn.gate.decisions", timeout=10)
    topic_meta = metadata.topics.get("tryn.gate.decisions")
    assert topic_meta is not None
    partitions = list(topic_meta.partitions.keys())
    assert len(partitions) >= 1, \
        f"topic has {len(partitions)} partitions, expected >=1"
    print(f"\n  topic tryn.gate.decisions has {len(partitions)} partitions: {partitions}")

    # Produce messages with the same key — they MUST land on the same partition
    # (key-hashed routing). Verify by reading them back via a consumer that
    # reports the partition it received each message on.
    marker = f"tryn-partition-{uuid.uuid4().hex[:8]}"
    fixed_key = f"fixed-key-{marker}".encode()
    n = 10
    for i in range(n):
        producer.produce(
            "tryn.gate.decisions",
            key=fixed_key,
            value=json.dumps({"marker": marker, "i": i}).encode(),
        )
    assert producer.flush(10) == 0

    # Use assign() not subscribe() — group coordinator can lag 10+s on fresh
    # consumer groups, and we'd see 0 messages before the 30s deadline.
    consumer = Consumer({
        "bootstrap.servers": BROKER,
        "group.id": f"partition-test-{uuid.uuid4()}",
        "enable.auto.commit": False,
    })
    from confluent_kafka import TopicPartition, OFFSET_BEGINNING
    consumer.assign([TopicPartition("tryn.gate.decisions", p, OFFSET_BEGINNING)
                     for p in partitions])
    try:
        seen_partitions = set()
        deadline = time.time() + 30
        seen_count = 0
        while seen_count < n and time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                data = json.loads(msg.value())
                if data.get("marker") == marker:
                    seen_partitions.add(msg.partition())
                    seen_count += 1
            except Exception:
                continue
        assert seen_count == n, f"only saw {seen_count}/{n} keyed messages"
        # Key-hashed routing: all messages with the same key should land on
        # exactly one partition.
        assert len(seen_partitions) == 1, \
            f"keyed messages landed on {len(seen_partitions)} partitions: {seen_partitions}"
    finally:
        consumer.close()
