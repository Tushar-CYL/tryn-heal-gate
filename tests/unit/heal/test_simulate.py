"""
Unit tests for the simulate_fix helper and the simulate node (Stage 5 — doc §5.2).
"""

from __future__ import annotations

import time
import uuid

import pytest

from heal.agent import node_simulate, simulate_fix
from heal.graph import DependencyGraph, save_to_cache


def test_simulate_accepts_fix_with_no_downstream():
    """A fix with no successors is trivially safe."""
    g = DependencyGraph()
    ok, reason = simulate_fix(g, "lone", {"action": "restart", "target": "lone", "params": {}})
    assert ok is True
    assert "no downstream" in reason.lower()


def test_simulate_rejects_fix_missing_action():
    g = DependencyGraph()
    ok, reason = simulate_fix(g, "x", {"target": "x"})
    assert ok is False
    assert "action" in reason.lower()


def test_simulate_rejects_fix_missing_target():
    g = DependencyGraph()
    ok, reason = simulate_fix(g, "x", {"action": "restart"})
    assert ok is False
    assert "target" in reason.lower()


def test_simulate_fails_when_downstream_schema_requires_missing_field():
    g = DependencyGraph()
    g.add_edge("x", "y", ts=time.time())
    save_to_cache(g)
    # Stub PG so the downstream schema for 'y' is the required-field schema.
    from heal.services import postgres as _pg

    def fake_get_component(cid):
        if cid == "y":
            return {"input_schema": {"required": ["customer_id"]}}
        return None

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_pg, "get_component", fake_get_component)
        ok, reason = simulate_fix(g, "x", {"action": "fix", "target": "x", "params": {}})
    assert ok is False
    assert "customer_id" in reason


def test_simulate_node_picks_first_passing_candidate():
    """The first candidate fails simulation (missing required field), the second passes."""
    g = DependencyGraph()
    g.add_edge("lone", "downstream", ts=time.time())
    save_to_cache(g)
    from heal.services import postgres as _pg

    def fake_get_component(cid):
        if cid == "downstream":
            return {"input_schema": {"required": ["customer_id"]}}
        return None

    state = {
        "healing_id": str(uuid.uuid4()),
        "component_id": "lone",
        "fix_candidates": [
            {"action": "first", "target": "lone", "params": {}},  # payload lacks customer_id
            {"action": "good", "target": "lone", "params": {"customer_id": "ok"}},
        ],
    }
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_pg, "get_component", fake_get_component)
        out = node_simulate(state)
    assert out["simulation_pass"] is True
    assert out["chosen_fix"]["action"] == "good"
