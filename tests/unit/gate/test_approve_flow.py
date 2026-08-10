"""
End-to-end approval flow on the LangGraph directly (no FastAPI).

Setup: register an agent → run a matching request through the graph →
assert the decision is "approve" and an audit row was written.
"""

from __future__ import annotations

import uuid

import pytest

from embedding import encode
from gate.agent import invoke as graph_invoke
from gate.services import postgres, qdrant


@pytest.mark.usefixtures("cleanup_agent", "cleanup_audit")
def test_matching_request_approves(cleanup_agent, cleanup_audit):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    purpose = "read order status from the orders database"
    qdrant.upsert_purpose(aid, encode(purpose), {"name": "smoke", "purpose_text": purpose})
    pg_id = postgres.insert_agent(
        agent_id=aid,
        name="approve-agent",
        owner_email="approve@test.com",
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
        "resource": "orders",
        "action": "read",
        "request_text": "read order status",
    })

    assert final["decision"] == "approve", final
    assert final["opa_result"] in {"allow", "escalate"}
    # The audit row should have been written.
    rows = postgres.list_decisions(agent_id=pg_id, limit=5)
    assert any(r["decision"] == "approve" for r in rows)
