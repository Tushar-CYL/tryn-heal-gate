"""
End-to-end tests for Tryn-Heal (spec §23.3).

Heal's healing cycle runs in the background and returns a
``healing_id`` immediately. We poll ``/heal/status/<id>`` until the
cycle reaches a terminal state (``completed``, ``failed``,
``escalated``), then assert on the outcome.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from tests.e2e.conftest import HEAL, WEBHOOK_SECRET


async def _post_failure(client, component_id: str, error_class: str = "config_drift"):
    """Send a failure event; return the ``healing_id``."""
    resp = await client.post(
        f"{HEAL}/heal/failures",
        headers={"X-Tryn-Secret": WEBHOOK_SECRET},
        json={
            "component_id": component_id,
            "pipeline_id": "e2e-pipeline",
            "error_class": error_class,
            "error_message": "Output schema mismatch: missing field normalized_event",
            "timestamp": "2026-08-07T10:00:00Z",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["healing_id"]


async def _wait_terminal(client, healing_id: str, timeout_s: int = 60):
    """Poll /heal/status until stage is terminal; return the final body."""
    for _ in range(timeout_s):
        r = await client.get(f"{HEAL}/heal/status/{healing_id}")
        if r.status_code == 404:
            return None
        assert r.status_code == 200, r.text
        body = r.json()
        if body["stage"] in ("completed", "failed", "escalated"):
            return body
        await asyncio.sleep(1.0)
    raise AssertionError(f"healing {healing_id} did not finish within {timeout_s}s")


@pytest.mark.asyncio
async def test_heal_accepts_failure(client):
    """A failure event returns a healing_id and eventually completes (or fails gracefully)."""
    component_id = f"e2e-component-{uuid.uuid4().hex[:8]}"
    healing_id = await _post_failure(client, component_id)
    assert healing_id

    status = await _wait_terminal(client, healing_id, timeout_s=90)
    assert status is not None, f"healing {healing_id} disappeared before completion"
    # We accept either completed or failed — Heal is best-effort and the
    # test environment may not have full LiteLLM coverage, so a graceful
    # failure is acceptable for the smoke test.
    assert status["stage"] in ("completed", "failed", "escalated")


@pytest.mark.asyncio
async def test_heal_rejects_missing_secret(client):
    """A failure event without X-Tryn-Secret returns 401/403."""
    component_id = f"e2e-component-{uuid.uuid4().hex[:8]}"
    resp = await client.post(
        f"{HEAL}/heal/failures",
        json={
            "component_id": component_id,
            "pipeline_id": "e2e-pipeline",
            "error_class": "config_drift",
            "error_message": "test",
            "timestamp": "2026-08-07T10:00:00Z",
        },
    )
    assert resp.status_code in (401, 403), resp.text


@pytest.mark.asyncio
async def test_heal_status_404_for_unknown_id(client):
    r = await client.get(f"{HEAL}/heal/status/{uuid.uuid4()}")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_heal_history_lists_past_records(client):
    """`/heal/history` returns at least the records from previous tests in this run."""
    r = await client.get(f"{HEAL}/heal/history?limit=20")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, list)
    # We don't assert a minimum count — depending on what other tests
    # ran, there may be zero. The point of this test is that the endpoint
    # works and returns a list of HealingRecord objects.
    for record in body:
        assert "healing_id" in record
        assert "success" in record


@pytest.mark.asyncio
async def test_heal_memory_search_returns_list(client):
    """`/heal/memory/search` accepts a signature and returns a list of hits."""
    r = await client.post(
        f"{HEAL}/heal/memory/search",
        json={"signature": "config_drift_transformer_schema_missing_field", "limit": 3},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "hits" in body
    assert isinstance(body["hits"], list)


@pytest.mark.asyncio
async def test_heal_graph_endpoint(client):
    """`/heal/graph` returns a graph with nodes + edges."""
    r = await client.get(f"{HEAL}/heal/graph")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "nodes" in body
    assert "edges" in body
    assert "generated_at" in body
    assert isinstance(body["nodes"], list)
    assert isinstance(body["edges"], list)


@pytest.mark.asyncio
async def test_heal_metrics_endpoint_is_prometheus(client):
    r = await client.get(f"{HEAL}/heal/metrics")
    assert r.status_code == 200
    assert "# HELP" in r.text or "# TYPE" in r.text