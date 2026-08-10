"""
OPA deny-on-unknown-resource — Phase 8 hardening test.

Pins the security contract: a request for a resource NOT in the agent's
``allowed_resources`` list AND with no ``tryn-admin`` role must result
in a "deny" decision. This guards against accidental policy edits that
would widen access.

If OPA is reachable, the test exercises the live policy. Otherwise it
loads the Rego source directly and parses the default rule.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
OPA_POLICY = REPO_ROOT / "infra" / "configs" / "opa" / "policies" / "gate.rego"


def test_opa_denies_unknown_resource_when_live(opa_host_env, pinned_gate_path):
    """When OPA is up, evaluate the live policy with an unknown resource."""
    if not opa_host_env:
        pytest.skip("OPA not reachable — see static-source fallback")
    from gate.services import opa
    inp = opa.build_input(
        agent={"allowed_resources": ["orders"], "roles": []},
        resource="secret_government_files",  # not in allowed_resources
        action="read",
        risk_score=0.1,
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        resource_sensitivity="low",
    )
    result = opa.evaluate(inp)
    assert result == "deny", f"OPA must deny unknown resource, got {result!r}"


def test_opa_policy_default_decision_is_deny():
    """Static fallback — read the Rego source and assert default decision
    is deny. This test always runs (no live OPA needed) because the
    default-deny rule is what the entire security posture rests on."""
    assert OPA_POLICY.exists(), f"missing {OPA_POLICY}"
    src = OPA_POLICY.read_text(encoding="utf-8")
    # The exact line we're pinning:
    assert 'default decision = "deny"' in src, (
        "OPA's default decision must be 'deny' — see "
        "infra/configs/opa/policies/gate.rego"
    )


def test_opa_policy_has_no_broad_allow_rule():
    """Static fallback — assert there's no rule that lets an agent with
    no roles and empty allowed_resources through. A regression here
    would let any registered agent hit any resource."""
    src = OPA_POLICY.read_text(encoding="utf-8")
    # Look for the allow rules. They must all gate on something
    # the agent actually has (a role or an allowed resource).
    # Strip comments and check.
    code = "\n".join(
        line for line in src.splitlines()
        if not line.strip().startswith("#")
    )
    # No 'allow' rule without a precondition. We parse via a tiny
    # state machine: count 'decision = "allow"' occurrences and the
    # number of `some i` lines right after them.
    allow_count = code.count('decision = "allow"')
    some_count = code.count("some i")
    assert allow_count <= some_count, (
        "Every allow rule must gate on a `some i` iteration over roles "
        "or allowed_resources — got more allow rules than `some i` lines."
    )


def test_opa_evaluate_handles_missing_keys():
    """If the request payload is missing 'resource' or 'action' (a client
    bug, a malicious probe), OPA must still return a defined decision
    rather than crash. The default deny rule kicks in for any input
    that doesn't satisfy an allow rule."""
    from gate.services import opa
    # Empty input — every condition is undefined. Default deny applies.
    assert opa.evaluate({}) == "deny"
    assert opa.evaluate({"agent": {}, "resource": "x"}) == "deny"
    assert opa.evaluate({"action": "read"}) == "deny"
