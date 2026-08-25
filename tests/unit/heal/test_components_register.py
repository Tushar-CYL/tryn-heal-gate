"""
Unit tests for POST /heal/components/register (doc §17.2).

Verifies:
  - Happy path: a fresh component gets inserted with an id
  - Conflict update: calling twice with same component_id upserts in place
  - Pydantic schema rejects missing required fields
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from heal.agent import HealState  # noqa: F401  ensures same sys.path state as agent.py
from heal.main import app
from heal.routers.components import ComponentRegisterRequest, ComponentRegisterResponse  # noqa: F401

from heal.services import postgres as _pg


client = TestClient(app)


@pytest.fixture
def cleanup_registered():
    """Drop the test component row after the test."""
    ids: list[str] = []
    yield ids
    for cid in ids:
        try:
            with _pg.cursor() as cur:
                cur.execute("DELETE FROM pipeline_components WHERE component_id = %s", (cid,))
        except Exception:
            pass


def test_register_component_happy_path(cleanup_registered):
    cid = f"comp-{uuid.uuid4().hex[:8]}"
    cleanup_registered.append(cid)
    resp = client.post(
        "/heal/components/register",
        json={
            "component_id": cid,
            "pipeline_id": "test-pipeline",
            "component_type": "extractor",
            "name": "Extractor A",
            "output_schema": {"fields": ["user_id", "event"]},
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["component_id"] == cid
    assert body["id"]  # uuid returned
    # Verify the row exists.
    row = _pg.get_component(cid)
    assert row is not None
    assert row["pipeline_id"] == "test-pipeline"
    assert row["component_type"] == "extractor"


def test_register_component_is_upsert(cleanup_registered):
    cid = f"comp-{uuid.uuid4().hex[:8]}"
    cleanup_registered.append(cid)
    payload = {
        "component_id": cid,
        "pipeline_id": "pipe-1",
        "component_type": "transformer",
        "name": "Transformer v1",
        "input_schema": {"fields": ["a", "b"]},
        "output_schema": {"fields": ["c"]},
    }
    r1 = client.post("/heal/components/register", json=payload)
    assert r1.status_code == 200, r1.text
    id1 = r1.json()["id"]

    # Update the same component_id with new fields.
    payload2 = dict(payload)
    payload2["component_type"] = "loader"
    payload2["name"] = "Reloaded"
    r2 = client.post("/heal/components/register", json=payload2)
    assert r2.status_code == 200, r2.text
    id2 = r2.json()["id"]
    # Same row id (upsert on UNIQUE constraint).
    assert id1 == id2
    row = _pg.get_component(cid)
    assert row["component_type"] == "loader"
    assert row["name"] == "Reloaded"


def test_register_component_missing_required_field(cleanup_registered):
    """Missing `component_type` returns 422."""
    resp = client.post(
        "/heal/components/register",
        json={
            "component_id": "no-type",
            "pipeline_id": "pipe-x",
        },
    )
    assert resp.status_code == 422
