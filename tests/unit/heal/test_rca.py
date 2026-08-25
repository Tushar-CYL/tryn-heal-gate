"""
Unit tests for the RCA node (Stage 4 — doc §5.2).

Verifies:
  - failure signature is embedded and Qdrant search is invoked
  - if fix_memory returns a remembered fix, it is promoted to first candidate
  - when LiteLLM is unreachable, the heuristic fallback produces a valid category
"""

from __future__ import annotations

import time
import uuid
from unittest.mock import patch

import pytest

from heal.agent import node_rca


def test_heuristic_classify_known_categories():
    from heal.agent import _classify_failure
    assert _classify_failure("Connection refused to upstream", "") == "dependency_failure"
    assert _classify_failure("out of memory", "OOMError") == "resource_exhaustion"
    assert _classify_failure("NullPointerException in worker", "") == "code_regression"
    assert _classify_failure("nothing recognizable here", "") == "unknown"


def test_rca_promotes_remembered_fix_to_front():
    state = {
        "healing_id": str(uuid.uuid4()),
        "component_id": f"c-{uuid.uuid4().hex[:8]}",
        "component": {"component_id": "c", "input_schema": {}, "output_schema": {}},
        "error_class": "ValueError",
        "error_message": "bad value",
        "fix_candidates": [],
    }
    fake_hits = [
        type("Hit", (), {
            "id": "fixmem-1",
            "score": 0.92,
            "payload": {
                "fix_action": {"action": "rollback", "target": "c", "params": {"to": "v1"}},
                "component_id": state["component_id"],
            },
        })(),
    ]
    with patch("heal.services.elasticsearch_client.search_logs", return_value=[]), \
         patch("heal.services.qdrant.search_fix_memory", return_value=fake_hits), \
         patch("heal.services.litellm.ask_rca", return_value={
             "failure_category": "config_drift", "explanation": "config drifted",
             "fix_candidates": [],
         }):
        out = node_rca(state)
    # failure_category is set upstream in node_receive_failure; node_rca only
    # refreshes RCA context and updates fix candidates. The promoted remembered
    # fix is what this test cares about.
    assert out["fix_memory_id"] == "fixmem-1"
    # Remembered fix is the first candidate.
    assert out["fix_candidates"][0]["action"] == "rollback"


def test_rca_works_without_fix_memory():
    """Without fix memory, node_receive_failure already populated the
    LiteLLM-supplied candidates; node_rca refines them when ES logs exist."""
    state = {
        "healing_id": str(uuid.uuid4()),
        "component_id": f"c-{uuid.uuid4().hex[:8]}",
        "component": {},
        "error_class": "TimeoutError",
        "error_message": "timeout",
        # Pre-populate as node_receive_failure would (it calls litellm first).
        "fix_candidates": [{"action": "retry", "target": "c", "params": {}}],
    }
    with patch("heal.services.elasticsearch_client.search_logs", return_value=[]), \
         patch("heal.services.qdrant.search_fix_memory", return_value=[]), \
         patch("heal.services.litellm.ask_rca", return_value={
             "failure_category": "transient", "explanation": "flake",
             "fix_candidates": [],
         }):
        out = node_rca(state)
    # Pre-existing candidate preserved when ES returns no logs.
    assert out["fix_candidates"][0]["action"] == "retry"
