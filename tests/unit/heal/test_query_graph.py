"""
Unit tests for the query_graph node (Stage 3 — doc §5.2).

Seeds the Redis graph cache with a 3-node pipeline and verifies the node
returns the correct predecessors, successors, and blast radius.
"""

from __future__ import annotations

import time
import uuid

import pytest

from heal.agent import node_query_graph
from heal.graph import DependencyGraph, save_to_cache
from heal.services import redis_client


@pytest.mark.usefixtures("cleanup_queue")
def test_query_graph_returns_neighbors_and_blast_radius(cleanup_queue):
    comp_id = f"comp-{uuid.uuid4().hex[:8]}"
    g = DependencyGraph()
    g.add_edge("upstream-a", comp_id, ts=time.time())
    g.add_edge("upstream-b", comp_id, ts=time.time())
    g.add_edge(comp_id, "downstream-1", ts=time.time())
    g.add_edge("downstream-1", "downstream-2", ts=time.time())
    save_to_cache(g)

    state = {"component_id": comp_id, "healing_id": str(uuid.uuid4())}
    out = node_query_graph(state)
    assert sorted(out["predecessors"]) == ["upstream-a", "upstream-b"]
    assert out["successors"] == ["downstream-1"]
    assert "downstream-2" in out["blast_radius"]
    assert out["stage"] == "graph_queried"
