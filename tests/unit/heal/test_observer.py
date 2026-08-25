"""
Unit tests for the graph observer (doc §5.3).

A single `tick()` is exercised — the threaded loop is intentionally not
tested here (it would slow down the suite).
"""

from __future__ import annotations

import time
from unittest.mock import patch

from heal.graph import DependencyGraph, load_from_cache, save_to_cache
from heal.observer import GraphObserver


def test_tick_reads_spans_and_updates_graph():
    """When ES returns data-flow spans, the observer adds edges."""
    obs = GraphObserver()
    fake_spans = [
        {
            "tryn.data_flow.source": "ingest",
            "tryn.data_flow.target": "transform",
            "tryn.data_flow.data_type": "events",
            "tryn.data_flow.volume": 5,
            "@timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
        {
            "tryn.data_flow.source": "transform",
            "tryn.data_flow.target": "load",
            "tryn.data_flow.data_type": "events",
            "@timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
    ]
    with patch("heal.services.elasticsearch_client.search_data_flow_spans", return_value=fake_spans):
        result = obs.tick()
    assert result["spans_read"] == 2
    assert result["edges_added"] == 2
    g = load_from_cache()
    assert g is not None
    assert "transform" in g.successors("ingest")
    assert "load" in g.successors("transform")


def test_tick_handles_no_spans():
    """Empty ES response must not crash the observer."""
    obs = GraphObserver()
    save_to_cache(DependencyGraph())  # clean slate
    with patch("heal.services.elasticsearch_client.search_data_flow_spans", return_value=[]):
        result = obs.tick()
    assert result["spans_read"] == 0
    assert result["edges_added"] == 0


def test_tick_skips_spans_missing_source_or_target():
    """Spans without source or target attributes are ignored."""
    obs = GraphObserver()
    fake_spans = [
        {"@timestamp": "2026-08-05T00:00:00Z"},
        {"tryn.data_flow.source": "only_src"},
    ]
    with patch("heal.services.elasticsearch_client.search_data_flow_spans", return_value=fake_spans):
        result = obs.tick()
    assert result["edges_added"] == 0
