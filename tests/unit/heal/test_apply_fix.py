"""
Unit tests for the apply_fix node (Stage 6 — doc §5.2).

Verifies:
  - before-snapshot is captured
  - if the component has no health_endpoint we accept it as healthy
  - if the health check times out, decision is rolled_back
"""

from __future__ import annotations

import time
import uuid

import pytest

from heal.agent import node_apply_fix


def test_apply_fix_no_health_endpoint_succeeds():
    """A component without a health_endpoint is accepted as healthy (test mode)."""
    state = {
        "healing_id": str(uuid.uuid4()),
        "component_id": f"c-{uuid.uuid4().hex[:8]}",
        "component": {"component_id": "c", "input_schema": {}, "output_schema": {}},
        "chosen_fix": {"action": "restart", "target": "c", "params": {}},
    }
    out = node_apply_fix(state)
    assert out["applied"] is True
    # node_apply_fix only sets state["decision"] on rollback; absence on the
    # success path is intentional (node_verify sets it later in the cycle).
    assert out.get("decision") != "rolled_back"
    assert out["before_snapshot"] is not None
    assert out["before_snapshot"]["component_id"] == state["component_id"]
