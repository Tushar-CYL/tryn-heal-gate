"""
Integration test for the rollback path (doc §23 "Rollback on timeout").

We register a component whose health endpoint always 500s, trigger a heal,
and verify the agent sets decision='rolled_back' and writes a healing record
with success=False.
"""

from __future__ import annotations

import uuid

import pytest

from heal.agent import invoke as graph_invoke
from heal.services import postgres


@pytest.mark.usefixtures("cleanup_component", "cleanup_healing_records", "cleanup_queue")
def test_rollback_on_health_timeout(
    cleanup_component, cleanup_healing_records, cleanup_queue, monkeypatch,
):
    # Force _check_health to time out by pointing to a black-hole port.
    from heal.agent import _check_health, SETTINGS
    comp_id = f"c-{uuid.uuid4().hex[:8]}"
    cleanup_component.append(comp_id)
    postgres.upsert_component(
        component_id=comp_id, pipeline_id="p1", name="rollback",
        component_type="x", input_schema={}, output_schema={},
        health_endpoint="http://127.0.0.1:1/black-hole",
    )
    # Shrink timeout for fast test (SETTINGS is a frozen dataclass — bypass via __setattr__).
    import dataclasses
    object.__setattr__(SETTINGS, "fix_health_timeout_seconds", 2)

    state = {
        "healing_id": str(uuid.uuid4()),
        "component_id": comp_id,
        "pipeline_id": "p1",
        "error_class": "Crash",
        "error_message": "service down",
        "metadata": {},
    }
    cleanup_healing_records.append(state["healing_id"])

    final = graph_invoke(state)
    assert final["decision"] == "rolled_back"
    assert final["stage"] in {"completed", "failed"}
    rec = postgres.get_healing_record(state["healing_id"])
    assert rec is not None
    assert rec["success"] is False
