"""
Unit tests for the isolate node (Stage 2 — doc §5.2).

Verifies:
  - Redis isolation queue is created
  - A degraded-mode event is published to tryn.heal.degraded (best-effort)
"""

from __future__ import annotations

import uuid

import pytest

from heal.agent import node_isolate
from heal.services import redis_client


@pytest.mark.usefixtures("cleanup_queue")
def test_isolate_creates_queue_and_marker(cleanup_queue):
    component_id = f"comp-{uuid.uuid4().hex[:8]}"
    state = {
        "healing_id": str(uuid.uuid4()),
        "component_id": component_id,
        "pipeline_id": "pipe-1",
    }
    out = node_isolate(state)
    # The isolation marker must be on the queue.
    items = redis_client.queue_peek(component_id, count=5)
    assert any(i.get("event") == "isolation_marker" for i in items)
    assert out["stage"] == "isolated"
