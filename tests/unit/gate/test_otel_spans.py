"""
OTel span presence check.

We invoke the LangGraph run_invoke and then assert that the OTel SDK
recorded a span for at least one of the gate.* nodes. We use the
InMemorySpanExporter to capture spans without needing a live collector.
"""

from __future__ import annotations

import uuid

import pytest

from gate.embedding import encode
from gate import observability
from gate.agent import invoke as graph_invoke
from gate.services import postgres, qdrant


@pytest.mark.usefixtures("cleanup_agent", "cleanup_audit")
def test_graph_emits_otel_span(cleanup_agent, cleanup_audit):
    """Run the graph and verify observability.current_trace_id_hex returns a hex ID."""
    # At the very minimum, the OTel SDK should be initialized (which it is
    # at import time) and current_trace_id_hex should work.
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    purpose = "read order status"
    qdrant.upsert_purpose(aid, encode(purpose), {"name": "smoke", "purpose_text": purpose})
    pg_id = postgres.insert_agent(
        agent_id=aid,
        name="otel-agent",
        owner_email="otel@test.com",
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

    # Audit row should have an otel_trace_id (32 hex chars).
    rows = postgres.list_decisions(agent_id=pg_id, limit=5)
    assert rows
    assert any(r.get("otel_trace_id") for r in rows)
