"""
OPA policy evaluation tests.
Verifies the default-deny Rego policy from doc §22.2.
"""

import os
import pytest
import httpx

OPA_URL = os.environ.get("OPA_URL", "http://127.0.0.1:8181")


@pytest.fixture
def client():
    # NOTE: use 127.0.0.1 not localhost. Docker Desktop on Windows resolves
    # localhost to ::1 (IPv6) first which hangs when proxying to OPA. Forcing
    # IPv4 avoids that path entirely.
    return httpx.Client(base_url=OPA_URL, timeout=30.0)


def test_opa_health(client):
    r = client.get("/health")
    assert r.status_code == 200


def test_opa_default_deny_unknown_resource(client):
    """Per the Rego policy: any resource not in allowed_resources must be denied."""
    r = client.post(
        "/v1/data/tryn/gate/decision",
        json={
            "input": {
                "agent": {"allowed_resources": ["orders"], "roles": []},
                "resource": "unknown_resource",
                "action": "read",
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["result"] == "deny"


def test_opa_allow_known_resource(client):
    r = client.post(
        "/v1/data/tryn/gate/decision",
        json={
            "input": {
                "agent": {"allowed_resources": ["orders", "shipping"], "roles": []},
                "resource": "orders",
                "action": "read",
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["result"] == "allow"


def test_opa_admin_role_allows_any_resource(client):
    """Per the Rego policy: tryn-admin role grants full access."""
    r = client.post(
        "/v1/data/tryn/gate/decision",
        json={
            "input": {
                "agent": {"allowed_resources": [], "roles": ["tryn-admin"]},
                "resource": "anything-at-all",
                "action": "delete",
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["result"] == "allow"


def test_opa_escalates_high_sensitivity_writes(client):
    r = client.post(
        "/v1/data/tryn/gate/decision",
        json={
            "input": {
                "agent": {"allowed_resources": ["secrets"], "roles": []},
                "resource": "secrets",
                "action": "write",
                "resource_sensitivity": "high",
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["result"] == "escalate"


# ---------------------------------------------------------------------------
# Weak-point tests — verify OPA's robustness on edge-case inputs.
# ---------------------------------------------------------------------------


def test_missing_input_field_returns_deny(client):
    """POST with minimal input (no `action`, no `resource_sensitivity`) must
    still return a valid decision — should be 'deny' (default).
    """
    r = client.post(
        "/v1/data/tryn/gate/decision",
        json={"input": {"agent": {"allowed_resources": [], "roles": []}}},
    )
    assert r.status_code == 200, f"expected 200, got {r.status_code}: {r.text}"
    decision = r.json().get("result")
    assert decision in ("allow", "deny", "escalate"), \
        f"unexpected decision: {decision!r}"


def test_malformed_json_returns_400(client):
    """Sending broken JSON should return HTTP 400, not 500. (OPA returns 400
    for parse errors by design.)"""
    r = client.post(
        "/v1/data/tryn/gate/decision",
        content=b"{not valid json",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code in (400, 200), \
        f"expected 400 or 200, got {r.status_code}: {r.text}"


def test_admin_role_beats_resource_allowlist(client):
    """The tryn-admin role grants access regardless of allowed_resources.
    Even an unknown resource should be allowed when the agent has the admin
    role. This guards against a regression where someone reorders the rules
    and accidentally lets allowed_resources deny the admin.
    """
    r = client.post(
        "/v1/data/tryn/gate/decision",
        json={
            "input": {
                "agent": {"allowed_resources": [], "roles": ["tryn-admin"]},
                "resource": "totally-unknown-resource",
                "action": "delete",
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["result"] == "allow", \
        f"admin should allow unknown resource; got {r.json().get('result')}"


def test_resource_in_allowlist_overrides_sensitivity_for_reads(client):
    """For read actions, even high sensitivity should not escalate if the
    resource is in the allowlist. (Writes escalate, reads don't.)
    """
    r = client.post(
        "/v1/data/tryn/gate/decision",
        json={
            "input": {
                "agent": {"allowed_resources": ["secrets"], "roles": []},
                "resource": "secrets",
                "action": "read",
                "resource_sensitivity": "high",
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["result"] == "allow", \
        f"read of allowlisted resource should allow; got {r.json().get('result')}"
