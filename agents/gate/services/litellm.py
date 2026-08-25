"""
LiteLLM client for Tryn-Gate.

Used in evaluate_policy when the decision is ambiguous (per doc §4.3). On
failure (timeout, missing key, etc.), returns a deterministic "block"
recommendation so the caller can fail-closed.

Phase 6 — ``health_check()`` returns a dict with both reachability and
the active provider (``groq`` / ``ollama`` / ...). The /gate/health
endpoint surfaces this so dashboards / supervisors can tell at a glance
whether the runtime is using the dev Groq backend or the offline Ollama
backend (Phase 6 / master doc §20).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from gate.config import SETTINGS


log = logging.getLogger("gate.litellm")


def health_check() -> dict[str, object]:
    """Probe the upstream LiteLLM reachability and report the active provider.

    Returns ``{"status": bool, "provider": "groq"|"ollama"|...}``. The
    provider label is read from ``SETTINGS.litellm_provider`` (env
    ``LITELLM_PROVIDER``), defaulting to ``"groq"``. Status is True iff
    the upstream ``/health/readiness`` endpoint answers 200 within 3 s.
    """
    provider = SETTINGS.litellm_provider
    try:
        r = httpx.get(f"{SETTINGS.litellm_url}/health/readiness", timeout=3.0)
        return {"status": r.status_code == 200, "provider": provider}
    except Exception as exc:  # noqa: BLE001
        log.warning("litellm health check failed: %r", exc)
        return {"status": False, "provider": provider}


def probe() -> dict[str, object]:
    """Liveness check used by /gate/health. Best effort."""
    return health_check()


_PROMPT_TEMPLATE = """You are the judgment layer of Tryn-Observed's Tryn-Gate.
You receive a request from an AI agent and decide whether to approve, block,
or escalate it.

# Agent profile
Name: {agent_name}
Registered purpose: {purpose}
Allowed resources: {allowed_resources}
Trust score: {trust_score}

# Request
Resource: {resource}
Action: {action}
Request text: {request_text}

# Signals from prior checks
Risk score: {risk_score:.2f} (0=benign, 1=hostile)
Semantic flag: {semantic_flag} (request text diverges from agent's purpose)
Drift flag: {drift_flag} (request diverges from agent's behavioral baseline)
Collusion flag: {collusion_flag} (agent's access is part of a multi-agent pattern)

# Your task
Reply with EXACTLY one of these three words on its own line:
allow
deny
escalate

Then on the next line, a one-sentence reason (no more than 200 chars).
Do not include any other text.
"""


def judge(
    agent_name: str,
    purpose: str,
    allowed_resources: list[str],
    trust_score: float,
    resource: str,
    action: str,
    request_text: str,
    risk_score: float,
    semantic_flag: bool,
    drift_flag: bool,
    collusion_flag: bool,
) -> tuple[str, str]:
    """Ask LiteLLM to judge an ambiguous request. Returns (decision, reason).

    On any error, returns ("deny", "LLM unreachable — failing closed").
    """
    if not SETTINGS.llm_enabled:
        return ("deny", "LLM disabled by config")

    prompt = _PROMPT_TEMPLATE.format(
        agent_name=agent_name,
        purpose=purpose,
        allowed_resources=", ".join(allowed_resources) or "(none)",
        trust_score=trust_score,
        resource=resource,
        action=action,
        request_text=request_text,
        risk_score=risk_score,
        semantic_flag=semantic_flag,
        drift_flag=drift_flag,
        collusion_flag=collusion_flag,
    )
    try:
        r = httpx.post(
            f"{SETTINGS.litellm_url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {SETTINGS.litellm_api_key}"},
            json={
                "model": SETTINGS.litellm_model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 120,
                "temperature": 0.0,
            },
            timeout=15.0,
        )
        r.raise_for_status()
        data: dict[str, Any] = r.json()
        content = data["choices"][0]["message"]["content"].strip()
        # Parse "decision\nreason" or "decision: ..." lines.
        first_line, _, rest = content.partition("\n")
        decision = first_line.strip().lower().rstrip(":.")
        if decision not in ("allow", "deny", "escalate"):
            log.warning("LLM returned unexpected decision: %r", decision)
            return ("deny", f"LLM returned unexpected decision: {decision[:80]}")
        reason = rest.strip() or "(no reason given)"
        return (decision, reason[:200])
    except Exception as exc:  # noqa: BLE001
        log.warning("litellm call failed: %r — failing closed", exc)
        return ("deny", f"LLM unreachable ({type(exc).__name__}) — failing closed")