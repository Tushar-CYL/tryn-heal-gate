"""
Unit tests for the drain node (Stage 7 — doc §5.2).

Verifies FIFO ordering is preserved and the queue is deleted after drain.
"""

from __future__ import annotations

import uuid

import pytest

from heal.agent import node_drain
from heal.services import redis_client


@pytest.mark.usefixtures("cleanup_queue")
def test_drain_returns_fifo_and_clears_queue(cleanup_queue):
    component_id = f"c-{uuid.uuid4().hex[:8]}"
    redis_client.queue_push(component_id, {"i": 1})
    redis_client.queue_push(component_id, {"i": 2})
    redis_client.queue_push(component_id, {"i": 3})
    state = {"component_id": component_id, "healing_id": str(uuid.uuid4())}
    out = node_drain(state)
    items = [it.get("i") for it in out["drained_items"]]
    assert items == [1, 2, 3]
    # Queue key deleted.
    assert not redis_client.queue_exists(component_id)


@pytest.mark.usefixtures("cleanup_queue")
def test_drain_empty_queue_is_noop(cleanup_queue):
    component_id = f"c-{uuid.uuid4().hex[:8]}"
    state = {"component_id": component_id, "healing_id": str(uuid.uuid4())}
    out = node_drain(state)
    assert out["drained_items"] == []
    assert out["stage"] == "drained"
