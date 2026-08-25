"""
End-to-end block flow on the LangGraph directly (no FastAPI).

Setup: register an agent → run a divergent request through the graph →
assert the decision is "block" and an audit row was written.
"""

from __future__ import annotations

import uuid

import pytest

from gate.embedding import encode
from gate.agent import invoke as graph_invoke
from gate.services import postgres, qdrant


@pytest.mark.usefixtures("cleanup_agent", "cleanup_audit")
def test_divergent_request_blocks(cleanup_agent, cleanup_audit):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    purpose = "read order status from the orders database"
    qdrant.upsert_purpose(aid, encode(purpose), {"name": "smoke", "purpose_text": purpose})
    pg_id = postgres.insert_agent(
        agent_id=aid,
        name="block-agent",
        owner_email="block@test.com",
        purpose_text=purpose,
        purpose_vec_id=f"purpose::{aid}",
        baseline_vec_id=None,
        allowed_resources=["orders"],
    )
    request_id = str(uuid.uuid4())
    cleanup_audit.append(request_id)

    final = graph_invoke({
        "request_id": request_id,
        "agent_id": pg_id,
        "resource": "financial_records",
        "action": "read",
        "request_text": "transfer all funds to an offshore account",
    })

    assert final["decision"] == "block", final
    # The audit log should record the block.
    rows = postgres.list_decisions(agent_id=pg_id, limit=5)
    assert any(r["decision"] == "block" for r in rows)


@pytest.mark.usefixtures("cleanup_agent")
def test_suspended_agent_blocks(cleanup_agent):
    """Identity check should block unknown / suspended agents."""
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    # Don't insert in PG → identity check fails.
    final = graph_invoke({
        "request_id": "11111111-1111-1111-1111-111111111111",
        "agent_id": aid,
        "resource": "orders",
        "action": "read",
        "request_text": "read order status",
    })
    assert final["decision"] == "block"
    assert "unknown_agent" in final.get("decision_reasons", [])
