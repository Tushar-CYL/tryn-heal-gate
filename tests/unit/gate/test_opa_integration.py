"""
Unit tests for the OPA evaluate_policy integration.

We verify the library constructs the right input shape and the right
decision path is returned. The actual Rego policy is exercised by
infra/configs/opa/policies/gate.rego + the live OPA server.
"""

from __future__ import annotations

from gate.services import opa


def test_build_input_shape():
    agent = {"allowed_resources": ["orders"], "roles": ["tryn-agent"]}
    inp = opa.build_input(
        agent=agent,
        resource="orders",
        action="read",
        risk_score=0.1,
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        resource_sensitivity="low",
    )
    assert inp["resource"] == "orders"
    assert inp["action"] == "read"
    assert inp["agent"]["allowed_resources"] == ["orders"]
    assert inp["risk_score"] == 0.1
    assert inp["semantic_flag"] is False
    assert inp["resource_sensitivity"] == "low"


def test_evaluate_unknown_returns_allow_or_deny():
    """OPA evaluate returns one of the three canonical decisions."""
    inp = opa.build_input(
        agent={"allowed_resources": ["orders"], "roles": []},
        resource="orders",
        action="read",
        risk_score=0.0,
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        resource_sensitivity="low",
    )
    result = opa.evaluate(inp)
    assert result in {"allow", "deny", "escalate"}


def test_evaluate_deny_when_unreachable(monkeypatch):
    """If OPA is unreachable, the client must fail-closed (return 'deny')."""
    import httpx
    # Force httpx.post to raise, simulating OPA being unreachable.
    def _raise(*args, **kwargs):
        raise httpx.ConnectError("simulated unreachable")

    monkeypatch.setattr(httpx, "post", _raise)
    result = opa.evaluate({"resource": "x", "action": "x"})
    assert result == "deny"
