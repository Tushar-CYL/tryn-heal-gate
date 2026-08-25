"""
OPA policy evaluation client for Tryn-Gate.

Per doc §4.3 evaluate_policy: sends the full decision context to OPA, returns
the result ("allow" / "deny" / "escalate"). The Rego policy lives in
infra/configs/opa/policies/gate.rego.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from gate.config import SETTINGS


log = logging.getLogger("gate.opa")


def health_check() -> bool:
    try:
        r = httpx.get(f"{SETTINGS.opa_url}/health", timeout=3.0)
        return r.status_code == 200
    except Exception as exc:  # noqa: BLE001
        log.warning("opa health check failed: %r", exc)
        return False


def evaluate(input_payload: dict[str, Any]) -> str:
    """Send input to OPA and return its decision ("allow"/"deny"/"escalate").

    On OPA unreachable, returns "deny" (fail-closed) — better to block than
    to grant when the policy engine itself is down.
    """
    try:
        r = httpx.post(
            f"{SETTINGS.opa_url}{SETTINGS.opa_policy_path}",
            json={"input": input_payload},
            timeout=5.0,
        )
        r.raise_for_status()
        result = r.json().get("result")
        if result in ("allow", "deny", "escalate"):
            return result
        log.warning("OPA returned unexpected result: %r", result)
        return "deny"
    except Exception as exc:  # noqa: BLE001
        log.warning("OPA call failed: %r — failing closed", exc)
        return "deny"


def build_input(
    agent: dict[str, Any],
    resource: str,
    action: str,
    risk_score: float,
    semantic_flag: bool,
    drift_flag: bool,
    collusion_flag: bool,
    resource_sensitivity: str = "low",
) -> dict[str, Any]:
    """Build the input shape that the Rego policy expects (per §4.5)."""
    return {
        "agent": {
            "allowed_resources": agent.get("allowed_resources", []),
            "roles": agent.get("roles", []),
        },
        "resource": resource,
        "action": action,
        "risk_score": risk_score,
        "semantic_flag": semantic_flag,
        "drift_flag": drift_flag,
        "collusion_flag": collusion_flag,
        "resource_sensitivity": resource_sensitivity,
    }