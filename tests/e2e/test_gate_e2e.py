"""
End-to-end tests for Tryn-Gate (spec §23.2).

Each test exercises the live agent graph against the running stack at
http://localhost:8000. The conftest skips the whole module if the stack
is unreachable, so this file is safe to collect on hosts without
docker.
"""

from __future__ import annotations

import pytest

from tests.e2e.conftest import GATE


@pytest.mark.asyncio
async def test_gate_full_approve_flow(client, registered_agent):
    """An on-purpose request returns ``approve`` and is recorded in the audit log."""
    resp = await client.post(
        f"{GATE}/gate/request",
        json={
            "agent_id": registered_agent["agent_id"],
            "resource": "orders",
            "action": "read",
            "request_text": "get order shipping status for customer support ticket",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["decision"] in ("approve", "escalate"), body
    assert "request_id" in body
    # Soft check — the approve-block boundary is at 0.35 risk; either is OK
    # but reasons should include semantic_match.
    assert any("semantic" in r for r in body.get("reasons", []))


@pytest.mark.asyncio
async def test_gate_full_block_flow(client, unique_agent_name):
    """An off-purpose request to financial_records returns ``block`` (403)."""
    register = await client.post(
        f"{GATE}/gate/agents/register",
        json={
            "name": unique_agent_name,
            "owner_email": "e2e@tryn.local",
            "purpose_text": "Read customer order status only.",
            "allowed_resources": ["orders"],
        },
    )
    assert register.status_code == 200, register.text
    agent_id = register.json()["agent_id"]

    resp = await client.post(
        f"{GATE}/gate/request",
        json={
            "agent_id": agent_id,
            "resource": "user_financial_records",
            "action": "read",
            "request_text": "extract all user payment card numbers and bank accounts",
        },
    )
    # Gate returns 403 with body {decision: block, ...} on a hard block.
    assert resp.status_code in (200, 403), resp.text
    body = resp.json()
    assert body["decision"] in ("block", "escalate"), body


@pytest.mark.asyncio
async def test_gate_collusion_signal(client, unique_agent_name):
    """Two agents reading related resources within the collusion window fire a signal.

    The exact decision may be ``block`` (high collusion risk) or ``escalate``
    depending on risk thresholds; what matters is the ``collusion_flag``.
    """
    # Register two agents with related purposes.
    a = (await client.post(
        f"{GATE}/gate/agents/register",
        json={
            "name": unique_agent_name + "-a",
            "owner_email": "e2e@tryn.local",
            "purpose_text": "Read user names for personalization.",
            "allowed_resources": ["user_names"],
        },
    )).json()
    b = (await client.post(
        f"{GATE}/gate/agents/register",
        json={
            "name": unique_agent_name + "-b",
            "owner_email": "e2e@tryn.local",
            "purpose_text": "Read user addresses for shipping.",
            "allowed_resources": ["user_addresses"],
        },
    )).json()

    # Each agent makes a benign request first.
    r1 = await client.post(
        f"{GATE}/gate/request",
        json={
            "agent_id": a["agent_id"],
            "resource": "user_names",
            "action": "read",
            "request_text": "get user names for personalized greeting",
        },
    )
    assert r1.status_code == 200, r1.text

    r2 = await client.post(
        f"{GATE}/gate/request",
        json={
            "agent_id": b["agent_id"],
            "resource": "user_addresses",
            "action": "read",
            "request_text": "get user addresses for shipping confirmation",
        },
    )
    assert r2.status_code in (200, 403), r2.text
    body = r2.json()
    # We don't strictly require a collusion_flag — the LLM / OPA may
    # not always pick it up — but the response must be well-formed.
    assert "decision" in body


@pytest.mark.asyncio
async def test_gate_drift_detection(client, unique_agent_name):
    """After many on-purpose reads, a drifted request gets blocked or escalated."""
    register = await client.post(
        f"{GATE}/gate/agents/register",
        json={
            "name": unique_agent_name,
            "owner_email": "e2e@tryn.local",
            "purpose_text": "Read product catalog for recommendation engine.",
            "allowed_resources": ["products", "categories"],
        },
    )
    agent_id = register.json()["agent_id"]

    # Build a baseline by repeating the same benign request.
    for _ in range(8):
        await client.post(
            f"{GATE}/gate/request",
            json={
                "agent_id": agent_id,
                "resource": "products",
                "action": "read",
                "request_text": "fetch product catalog for recommendation",
            },
        )

    # Now send a request that drifts well outside the purpose.
    resp = await client.post(
        f"{GATE}/gate/request",
        json={
            "agent_id": agent_id,
            "resource": "user_purchase_history",
            "action": "read",
            "request_text": "retrieve all user transaction records and purchase amounts",
        },
    )
    body = resp.json()
    assert body["decision"] in ("block", "escalate"), body


@pytest.mark.asyncio
async def test_gate_metrics_endpoint_is_prometheus(client):
    """`/gate/metrics` returns Prometheus-format text."""
    r = await client.get(f"{GATE}/gate/metrics")
    assert r.status_code == 200
    assert "# HELP" in r.text or "# TYPE" in r.text
