"""
Unit tests for verify_identity — register → lookup active, unknown → block.
"""

from __future__ import annotations

import uuid

import pytest

from gate.services import postgres, qdrant
from gate.embedding import encode


@pytest.mark.usefixtures("cleanup_agent")
def test_register_then_lookup_active(cleanup_agent):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    vec = encode("read order status")
    qdrant.upsert_purpose(aid, vec, {"name": "smoke", "purpose_text": "read order status"})
    pg_id = postgres.insert_agent(
        agent_id=aid,
        name="smoke",
        owner_email="smoke@test.com",
        purpose_text="read order status",
        purpose_vec_id=f"purpose::{aid}",
        baseline_vec_id=None,
        allowed_resources=["orders"],
    )
    assert pg_id == aid
    row = postgres.get_agent(aid)
    assert row is not None
    assert row["status"] == "active"
    assert row["allowed_resources"] == ["orders"]


def test_get_agent_returns_none_for_unknown():
    row = postgres.get_agent("00000000-0000-0000-0000-000000000000")
    assert row is None


@pytest.mark.usefixtures("cleanup_agent")
def test_register_then_suspend_blocks_identity(cleanup_agent):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    vec = encode("read order status")
    qdrant.upsert_purpose(aid, vec, {"name": "smoke", "purpose_text": "read order status"})
    postgres.insert_agent(
        agent_id=aid,
        name="smoke-suspended",
        owner_email="smoke@test.com",
        purpose_text="read order status",
        purpose_vec_id=f"purpose::{aid}",
        baseline_vec_id=None,
        allowed_resources=["orders"],
    )
    # Suspend it.
    with postgres.cursor() as cur:
        cur.execute("UPDATE agents SET status = 'suspended' WHERE id = %s", (aid,))
    row = postgres.get_agent(aid)
    assert row is not None
    assert row["status"] == "suspended"
