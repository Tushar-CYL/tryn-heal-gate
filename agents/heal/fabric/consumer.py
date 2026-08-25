"""
Redpanda consumer utilities for Tryn-Heal.

Phase 3 uses these for two flows:
  - the failure webhook feed (`tryn.pipeline.failures`) when monitoring
    infrastructure prefers pushing to the topic instead of the HTTP endpoint
  - the optional ingestion of Gate flags (`tryn.gate.flags`) to bias Heal's
    blast-radius computation when collusion is in progress (Phase 4 wires
    the causal-signals topic formally; here we just expose the reader).

Tests use `assign()` (per project memory note) rather than `subscribe()` so
they don't depend on consumer-group coordination.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Iterable, Optional

from confluent_kafka import Consumer, KafkaException, TopicPartition

from heal.config import SETTINGS


log = logging.getLogger("heal.fabric.consumer")


def make_consumer(group_id: str, timeout_ms: int = 5000) -> Consumer:
    return Consumer({
        "bootstrap.servers": SETTINGS.redpanda_broker,
        "group.id": group_id,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "socket.timeout.ms": timeout_ms,
    })


def _seek_with_retry(
    consumer: Consumer,
    topic: str,
    offset: int,
    attempts: int = 15,
    poll_interval: float = 0.2,
) -> None:
    """Seek to `offset` on partition 0, tolerating the assignment race.

    librdkafka processes `assign()` on a background thread, so a `seek()`
    issued immediately after it can fail with
    ``_STATE: Failed to seek ... Erroneous state``. Poll briefly between
    attempts to let the assignment settle, then re-seek. Since we always seek
    back to the requested offset, any messages surfaced by the settle-polls
    are re-read afterwards.
    """
    tp = TopicPartition(topic, 0, offset)
    last_exc: Optional[KafkaException] = None
    for _ in range(attempts):
        try:
            consumer.seek(tp)
            return
        except KafkaException as exc:
            last_exc = exc
            consumer.poll(poll_interval)  # drive assignment to a ready state
    if last_exc is not None:
        raise last_exc


def consume_messages(
    topic: str,
    group_id: str,
    max_messages: int = 50,
    timeout_seconds: float = 10.0,
) -> list[dict[str, Any]]:
    """Read up to `max_messages` messages from the start of `topic` and return parsed JSON.

    Used by tests and one-shot ingest jobs. Returns [] on failure.
    """
    consumer = make_consumer(group_id=group_id)
    try:
        tp = TopicPartition(topic, 0)
        consumer.assign([tp])
        low, high = consumer.get_watermark_offsets(tp, timeout=5.0)
        start = max(low, high - max_messages)
        _seek_with_retry(consumer, topic, start)

        import time as _time
        out: list[dict[str, Any]] = []
        deadline = _time.time() + timeout_seconds
        while _time.time() < deadline and len(out) < max_messages:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                out.append(json.loads(msg.value().decode("utf-8")))
            except Exception:  # noqa: BLE001
                continue
        return out
    finally:
        consumer.close()


def poll_with_handler(
    topic: str,
    group_id: str,
    handler: Callable[[dict[str, Any]], None],
    timeout_seconds: float = 1.0,
    once: bool = True,
) -> int:
    """Consume one batch, run handler on each parsed message, return count handled."""
    consumer = make_consumer(group_id=group_id)
    handled = 0
    try:
        consumer.assign([TopicPartition(topic, 0)])
        _seek_with_retry(consumer, topic, 0)
        msg = consumer.poll(timeout_seconds)
        if msg is not None and not msg.error():
            try:
                handler(json.loads(msg.value().decode("utf-8")))
                handled = 1
            except Exception as exc:  # noqa: BLE001
                log.warning("handler failed: %r", exc)
    finally:
        consumer.close()
    return handled
