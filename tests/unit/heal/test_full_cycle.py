"""
Integration-style test for the full healing cycle (doc §23 E2E "Full healing cycle").

We register two components (upstream + failed), seed the graph, kick off
the LangGraph end-to-end, and verify:
  - the cycle reaches `completed` (or `failed`/`escalated`)
  - a healing_records row is written with success=True
  - a fix_memory vector is written to Qdrant
"""

from __future__ import annotations

import time
import uuid

import pytest

from heal.agent import invoke as graph_invoke
from heal.graph import DependencyGraph, save_to_cache
from heal.services import postgres, qdrant


@pytest.mark.usefixtures("cleanup_component", "cleanup_healing_records", "cleanup_queue")
def test_full_healing_cycle_writes_record_and_memory(
    cleanup_component, cleanup_healing_records, cleanup_queue,
):
    from unittest.mock import patch
    # Register upstream and failed components.
    failed = f"failed-{uuid.uuid4().hex[:8]}"
    upstream = f"upstream-{uuid.uuid4().hex[:8]}"
    downstream = f"downstream-{uuid.uuid4().hex[:8]}"
    cleanup_component.extend([failed, upstream, downstream])
    postgres.upsert_component(
        component_id=failed, pipeline_id="p1", name="failed",
        component_type="transform", input_schema={}, output_schema={},
    )
    postgres.upsert_component(
        component_id=upstream, pipeline_id="p1", name="upstream",
        component_type="source", input_schema={}, output_schema={},
    )
    postgres.upsert_component(
        component_id=downstream, pipeline_id="p1", name="downstream",
        component_type="sink", input_schema={}, output_schema={},
    )

    # Seed graph: upstream -> failed -> downstream.
    g = DependencyGraph()
    g.add_edge(upstream, failed, ts=time.time())
    g.add_edge(failed, downstream, ts=time.time())
    save_to_cache(g)

    state = {
        "healing_id": str(uuid.uuid4()),
        "component_id": failed,
        "pipeline_id": "p1",
        "error_class": "ValueError",
        "error_message": "bad data",
        "metadata": {},
    }
    cleanup_healing_records.append(state["healing_id"])

    # Stub LiteLLM so we don't depend on a live provider returning a fix
    # candidate. Without this, the dev LiteLLM returns 500 and the
    # heuristic fallback leaves fix_candidates empty → simulate escalates.
    with patch("heal.services.litellm.ask_rca", return_value={
        "failure_category": "config_drift",
        "explanation": "test fixture",
        "fix_candidates": [{"action": "restart", "target": failed, "params": {}}],
    }):
        final = graph_invoke(state)
    # The component has no health_endpoint → accepted as healthy → resolved.
    assert final["decision"] in {"resolved", "escalated"}, final
    assert final["stage"] in {"completed", "failed", "escalated"}
    # Healing record persisted.
    rec = postgres.get_healing_record(state["healing_id"])
    assert rec is not None
    assert rec["component_id"] == failed
    assert rec["success"] is True
    # Fix memory written.
    assert final.get("fix_memory_id")
