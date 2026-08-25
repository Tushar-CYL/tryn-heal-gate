"""
Unit tests for the dependency graph (doc §5.3).

Covers:
  - add_edge / has_node
  - predecessors / successors
  - blast_radius within N hops
  - prune stale edges
  - serialize / deserialize
  - cache + restore via Redis
"""

from __future__ import annotations

import time

import pytest

from heal.graph import DependencyGraph, load_from_cache, save_to_cache


@pytest.fixture
def sample_graph() -> DependencyGraph:
    g = DependencyGraph()
    # a -> b -> c
    g.add_edge("a", "b", data_type="orders", ts=time.time())
    g.add_edge("b", "c", data_type="orders", ts=time.time())
    # a -> d (parallel branch)
    g.add_edge("a", "d", data_type="logs", ts=time.time())
    # x -> b (extra predecessor of b)
    g.add_edge("x", "b", data_type="users", ts=time.time())
    return g


def test_predecessors_returns_direct_incoming(sample_graph):
    assert sample_graph.predecessors("b") == {"a", "x"}
    assert sample_graph.predecessors("c") == {"b"}
    assert sample_graph.predecessors("a") == set()


def test_successors_returns_direct_outgoing(sample_graph):
    assert sample_graph.successors("a") == {"b", "d"}
    assert sample_graph.successors("c") == set()


def test_blast_radius_one_hop(sample_graph):
    """1 hop from 'a' includes direct successors only."""
    assert sample_graph.blast_radius("a", max_hops=1) == {"b", "d"}


def test_blast_radius_two_hops(sample_graph):
    """2 hops from 'a' includes b, d, c (b -> c)."""
    assert sample_graph.blast_radius("a", max_hops=2) == {"b", "d", "c"}


def test_blast_radius_three_hops(sample_graph):
    """3 hops from 'a' — same as 2 in this graph (no deeper edges)."""
    assert sample_graph.blast_radius("a", max_hops=3) == {"b", "d", "c"}


def test_blast_radius_excludes_self(sample_graph):
    assert "a" not in sample_graph.blast_radius("a", max_hops=3)


def test_blast_radius_unknown_node_returns_empty():
    g = DependencyGraph()
    assert g.blast_radius("missing") == set()


def test_prune_drops_stale_edges():
    g = DependencyGraph()
    now = time.time()
    g.add_edge("a", "b", ts=now - 1000)  # stale
    g.add_edge("a", "c", ts=now)        # fresh
    pruned = g.prune(now_ts=now, stale_after_seconds=300)
    assert pruned == 1
    assert "b" not in g.successors("a")
    assert "c" in g.successors("a")


def test_serialize_roundtrip(sample_graph):
    blob = sample_graph.to_json()
    g2 = DependencyGraph.from_json(blob)
    assert sorted(g2.successors("a")) == sorted(sample_graph.successors("a"))
    assert sorted(g2.predecessors("b")) == sorted(sample_graph.predecessors("b"))


def test_cache_and_restore(sample_graph):
    save_to_cache(sample_graph)
    g2 = load_from_cache()
    assert g2 is not None
    assert sorted(g2.successors("a")) == sorted(sample_graph.successors("a"))
