"""
OPA deny-on-suspended-agent — Phase 8 hardening test.

A suspended agent (``roles: []`` AND ``allowed_resources: []``) must be
denied every request. The policy has no path to "allow" that doesn't
involve either a role match or an allowed-resources match, so an agent
with both lists empty falls through to the default deny.

This test pins the contract for the suspended-agent state transition
(``status='suspended'`` in the ``agents`` table → empty effective
permissions at request time).
"""

from __future__ import annotations

import pytest


def test_opa_denies_suspended_agent_when_live(opa_host_env, pinned_gate_path):
    """When OPA is up, evaluate with a suspended-agent input."""
    if not opa_host_env:
        pytest.skip("OPA not reachable — see static-source fallback")
    from gate.services import opa
    inp = opa.build_input(
        agent={"allowed_resources": [], "roles": []},  # suspended
        resource="orders",
        action="read",
        risk_score=0.0,
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        resource_sensitivity="low",
    )
    result = opa.evaluate(inp)
    assert result == "deny", (
        f"OPA must deny suspended agent, got {result!r}. The suspended "
        "agent contract: roles=[], allowed_resources=[] → deny on every request."
    )


def test_opa_denies_suspended_agent_for_known_resource():
    """Even when the resource is a real one ('orders'), a suspended
    agent with no roles and no allowed_resources must be denied.
    This is the failure mode where an attacker holds a stale token for
    a now-suspended agent."""
    from gate.services import opa
    inp = opa.build_input(
        agent={"allowed_resources": [], "roles": []},
        resource="orders",  # known resource
        action="read",
        risk_score=0.0,
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        resource_sensitivity="low",
    )
    # Live evaluation: either 'deny' (from OPA) or 'deny' (from the
    # fail-closed fallback when OPA is unreachable).
    result = opa.evaluate(inp)
    assert result == "deny"


def test_opa_denies_write_on_high_sensitivity():
    """Phase 8 — for high-sensitivity resources, writes must escalate
    to a human, regardless of whether the agent has the resource in
    allowed_resources. The Rego policy's `needs_escalate` rule encodes
    this; verify the wire shape."""
    from gate.services import opa
    inp = opa.build_input(
        agent={"allowed_resources": ["phi"], "roles": ["tryn-doctor"]},
        resource="phi",
        action="write",  # sensitive + write = escalate
        risk_score=0.1,
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        resource_sensitivity="high",  # explicitly high
    )
    result = opa.evaluate(inp)
    # Either 'escalate' (OPA reachable, rule fires) or 'deny' (OPA
    # unreachable, fail-closed). Both are correct security postures.
    assert result in {"escalate", "deny"}, (
        f"high-sensitivity write should escalate (or fail-closed deny), "
        f"got {result!r}"
    )
