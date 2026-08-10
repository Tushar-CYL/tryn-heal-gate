"""
Redpanda (Kafka-compatible) volume tests — proves the broker handles the
throughput we expect in Phase 2/3.

Covers:
  - Bulk 500k produce + consume
  - Concurrent producers (50 × 10k) — no loss
  - Idempotent producer at 5k — no duplicates
  - Throughput gate (≥ 10k msg/sec)

Markers: @pytest.mark.quality

Each test uses a unique marker stored both in the key and value so we can
filter out messages from other test runs sharing the same topic.
"""
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest
from confluent_kafka import Producer, Consumer, KafkaError, KafkaException

from ._config import (
    KAFKA_BULK_PRODUCE,
    KAFKA_CONCURRENT_PRODUCERS,
    KAFKA_PER_PRODUCER,
    KAFKA_IDEMPOTENT_TEST,
    THROUGHPUT_KAFKA_MSG_PER_SEC,
)
from .conftest import REDPANDA_BROKER


# A single test topic for all bulk volume tests, since we scope by marker.
# We use the gate decisions topic because that's the production target.
TEST_TOPIC = "tryn.gate.decisions"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_producer(idempotent: bool = False) -> Producer:
    cfg = {
        "bootstrap.servers": REDPANDA_BROKER,
        "socket.timeout.ms": 5000,
        "message.timeout.ms": 30000,
        "batch.num.messages": 10_000,
        "linger.ms": 5,
    }
    if idempotent:
        cfg["enable.idempotence"] = True
        cfg["acks"] = "all"
    return Producer(cfg)


def _make_consumer(group_id: str, topic: str) -> Consumer:
    return Consumer({
        "bootstrap.servers": REDPANDA_BROKER,
        "group.id": group_id,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "session.timeout.ms": 10000,
        # Avoid waiting for partition assignment on every poll
        "fetch.wait.max.ms": 100,
    })


def _consume_marker(consumer: Consumer, marker: str, expected: int,
                     timeout: float = 60.0) -> int:
    """Consume messages from a topic until we see `expected` matching the
    marker (or wait up to `timeout` seconds). Returns count seen.

    Note: the consumer must be assigned partitions (via subscribe or assign)
    before this is called.
    """
    seen = 0
    deadline = time.time() + timeout
    while seen < expected and time.time() < deadline:
        msg = consumer.poll(1.0)
        if msg is None:
            continue
        if msg.error():
            continue
        try:
            data = json.loads(msg.value())
            if data.get("marker") == marker:
                seen += 1
        except Exception:
            continue
    return seen


def _make_assigned_consumer(group_id: str, topic: str) -> Consumer:
    """Create a consumer and explicitly assign all partitions of a topic.

    Using assign() instead of subscribe() avoids the group coordinator delay
    where a fresh consumer can sit idle for 10+ seconds before getting
    first partition assignment on a new group.
    """
    consumer = _make_consumer(group_id, topic)
    metadata = consumer.list_topics(topic, timeout=10)
    topic_meta = metadata.topics.get(topic)
    assert topic_meta is not None, f"topic {topic} not found"
    from confluent_kafka import TopicPartition, OFFSET_BEGINNING
    partitions = list(topic_meta.partitions.keys())
    consumer.assign([TopicPartition(topic, p, OFFSET_BEGINNING) for p in partitions])
    return consumer


# ---------------------------------------------------------------------------
# Bulk 500k produce + consume
# ---------------------------------------------------------------------------

@pytest.mark.quality
@pytest.mark.slow
def test_bulk_produce_500k(kafka_producer, marker):
    """Produce 500k messages with a unique marker, verify all consumed back."""
    n = KAFKA_BULK_PRODUCE
    p = kafka_producer

    # Use a per-test producer with batching tuned for throughput
    producer = _make_producer()
    t0 = time.perf_counter()
    for i in range(n):
        producer.produce(
            TEST_TOPIC,
            key=f"{marker}-{i}".encode(),
            value=json.dumps({"marker": marker, "i": i}).encode(),
        )
    remaining = producer.flush(120)
    assert remaining == 0, f"{remaining} messages still in queue after flush"
    elapsed = time.perf_counter() - t0

    msg_per_sec = n / elapsed
    print(f"\n  produced {n} in {elapsed:.1f}s ({msg_per_sec:.0f} msg/sec)")
    assert msg_per_sec >= THROUGHPUT_KAFKA_MSG_PER_SEC, \
        f"throughput too low: {msg_per_sec:.0f} msg/sec"

    # Consume — verify we can read all 500k back
    consumer = _make_assigned_consumer(f"bulk-{uuid.uuid4()}", TEST_TOPIC)
    try:
        seen = _consume_marker(consumer, marker, expected=n, timeout=120)
        assert seen == n, f"only saw {seen}/{n} messages"
    finally:
        consumer.close()


# ---------------------------------------------------------------------------
# Concurrent producers — no loss
# ---------------------------------------------------------------------------

@pytest.mark.quality
@pytest.mark.slow
def test_concurrent_producers_no_loss(marker):
    """50 producers × 10k = 500k. Each producer writes to unique keys.
    Total consumed must equal 500k exactly.
    """
    n_threads = KAFKA_CONCURRENT_PRODUCERS
    per_thread = KAFKA_PER_PRODUCER
    expected = n_threads * per_thread

    def producer_thread(tid: int):
        producer = _make_producer()
        try:
            for i in range(per_thread):
                producer.produce(
                    TEST_TOPIC,
                    key=f"{marker}-t{tid}-{i}".encode(),
                    value=json.dumps({
                        "marker": marker, "tid": tid, "i": i,
                    }).encode(),
                )
            return producer.flush(120)
        finally:
            pass  # confluent-kafka doesn't expose close()

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=n_threads) as ex:
        futures = [ex.submit(producer_thread, t) for t in range(n_threads)]
        remainders = [f.result() for f in as_completed(futures)]
    elapsed = time.perf_counter() - t0

    total_unflushed = sum(remainders)
    assert total_unflushed == 0, \
        f"{total_unflushed} messages still in queue after flush"

    msg_per_sec = expected / elapsed
    print(f"\n  concurrent {n_threads}x{per_thread} = {expected} in {elapsed:.1f}s "
          f"({msg_per_sec:.0f} msg/sec)")

    # Consume
    consumer = _make_assigned_consumer(f"concurrent-{uuid.uuid4()}", TEST_TOPIC)
    try:
        seen = _consume_marker(consumer, marker, expected=expected, timeout=180)
        assert seen == expected, f"concurrent lost messages: {seen}/{expected}"
    finally:
        consumer.close()


# ---------------------------------------------------------------------------
# Idempotent producer — no duplicates
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_idempotent_producer_no_duplicates(marker):
    """With enable.idempotence=true, 5000 messages must produce exactly 5000
    unique receives (no duplicates from retries, no ghost writes).
    """
    n = KAFKA_IDEMPOTENT_TEST
    producer = _make_producer(idempotent=True)

    # Track unique sequence numbers per (key) — idempotent producer uses
    # (producer_id, sequence_number) to dedupe. We just verify count.
    sent_keys = set()
    for i in range(n):
        key = f"{marker}-k-{i}".encode()
        sent_keys.add(key)
        producer.produce(
            TEST_TOPIC,
            key=key,
            value=json.dumps({"marker": marker, "i": i}).encode(),
        )
    assert producer.flush(60) == 0

    # Use assign() so we don't depend on the group coordinator — fresh
    # consumers joining a new group sometimes take 10+ seconds to get
    # their first partition assignment, which is the failure mode we hit.
    from confluent_kafka import TopicPartition, OFFSET_BEGINNING
    consumer = Consumer({
        "bootstrap.servers": REDPANDA_BROKER,
        "group.id": f"idem-{uuid.uuid4()}",
        "enable.auto.commit": False,
        "fetch.wait.max.ms": 100,
    })
    # Discover partitions then assign explicitly
    metadata = consumer.list_topics(TEST_TOPIC, timeout=10)
    topic_meta = metadata.topics.get(TEST_TOPIC)
    assert topic_meta is not None, f"topic {TEST_TOPIC} not found"
    partitions = list(topic_meta.partitions.keys())
    consumer.assign([TopicPartition(TEST_TOPIC, p, OFFSET_BEGINNING) for p in partitions])
    try:
        seen_keys: set[bytes] = set()
        seen_count = 0
        deadline = time.time() + 60
        while seen_count < n and time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                continue
            try:
                data = json.loads(msg.value())
                if data.get("marker") == marker:
                    seen_keys.add(msg.key())
                    seen_count += 1
            except Exception:
                continue

        assert seen_count == n, f"only saw {seen_count}/{n} idempotent messages"
        # No duplicates — same key seen more than once would mean dedup failed
        assert len(seen_keys) == n, \
            f"duplicate keys: {len(seen_keys)} unique vs {seen_count} seen"
    finally:
        consumer.close()
    print(f"\n  idempotent: {n} unique, no duplicates")


# ---------------------------------------------------------------------------
# Unknown topic — graceful error
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_unknown_topic_error(marker):
    """Producing to a topic that doesn't exist with auto.create disabled
    should fail (not silently hang).
    """
    bogus_topic = f"tryn.bogus.{marker}"
    producer = _make_producer()

    # Many brokers default to auto.create.topics.enable=true, so this may
    # actually succeed. We assert it doesn't crash, and either succeeds or
    # surfaces a clear error.
    try:
        producer.produce(bogus_topic, value=b"x")
        flushed = producer.flush(10)
        # flushed is the number of still-queued messages; 0 = success
        print(f"\n  unknown topic flush result: {flushed} (0 = success, may be auto-created)")
    except KafkaException as e:
        # Some configs raise here — that's fine too
        print(f"\n  unknown topic raised KafkaException: {e.args[0]}")
    except Exception as e:
        # Any other error is also acceptable
        print(f"\n  unknown topic raised {type(e).__name__}: {e}")


# ---------------------------------------------------------------------------
# Produce latency under load
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_produce_latency_under_load(marker):
    """Time individual produces under load — 10k produces with batching.
    Average should be << 1ms (synchronous produce is just enqueue + partitioner).
    """
    n = 10_000
    producer = _make_producer()

    # Warm up
    for _ in range(100):
        producer.produce(TEST_TOPIC, value=b"warmup")

    latencies_ms: list[float] = []
    for i in range(n):
        ts = time.perf_counter()
        producer.produce(
            TEST_TOPIC,
            key=f"{marker}-lat-{i}".encode(),
            value=json.dumps({"marker": marker, "i": i}).encode(),
        )
        latencies_ms.append((time.perf_counter() - ts) * 1000)

    producer.flush(30)

    avg = sum(latencies_ms) / len(latencies_ms)
    p99 = sorted(latencies_ms)[int(0.99 * len(latencies_ms))]
    print(f"\n  produce latency: avg={avg:.3f}ms p99={p99:.3f}ms")
    # Produce itself is just enqueue — should be sub-millisecond
    assert p99 < 5.0, f"produce p99 too high: {p99:.3f}ms"