"""
LiteLLM gateway client for Tryn-Heal.

Used by the RCA node to ask the configured LLM for a root-cause category
and explanation. Reuses the same auth shape as Gate (OpenAI-compatible).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

import httpx

from heal.config import SETTINGS


log = logging.getLogger("heal.litellm")


_SYSTEM_PROMPT = """You are Tryn-Heal's RCA module. Given a component's recent logs,
registered schemas, and observed metrics, you must return a JSON object of the
form:
  {
    "failure_category": "<transient|resource_exhaustion|config_drift|code_regression|data_schema_change|dependency_failure|network_partition|unknown>",
    "explanation": "<one paragraph>",
    "fix_candidates": [
        {"action": "<verb>", "target": "<resource>", "params": { ... }},
        ...
    ]
}
Be concise. Prefer fix actions that are reversible. Do not invent resources
that are not in the supplied context."""


def health_check() -> dict[str, object]:
    """Phase 6 — return ``{"status": bool, "provider": "groq"|"ollama"}``.

    The provider label is read from ``SETTINGS.litellm_provider`` (env
    ``LITELLM_PROVIDER``), defaulting to ``"groq"``. The status is True
    iff the upstream LiteLLM reachability probe answers 200.
    """
    provider = SETTINGS.litellm_provider
    try:
        r = httpx.get(f"{SETTINGS.litellm_url}/health/liveliness", timeout=5.0)
        return {"status": r.status_code == 200, "provider": provider}
    except Exception as exc:  # noqa: BLE001
        log.warning("litellm health check failed: %r", exc)
        return {"status": False, "provider": provider}


def ask_rca(
    component: dict[str, Any],
    logs: list[dict[str, Any]],
    metrics: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Ask LiteLLM for a root-cause analysis. Returns a parsed JSON dict.

    Failures degrade gracefully — a missing LLM returns a deterministic
    `unknown` category so the agent can still attempt fix-memory retrieval
    and trigger human escalation.
    """
    user_payload = {
        "component": component,
        "recent_logs": logs[:25],
        "metrics": metrics or {},
    }
    body = {
        "model": SETTINGS.litellm_model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(user_payload)[:8000]},
        ],
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
    }
    try:
        r = httpx.post(
            f"{SETTINGS.litellm_url}/v1/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {SETTINGS.litellm_api_key}"},
            timeout=60.0,
        )
        if r.status_code != 200:
            log.warning("litellm rca non-200: %s %s", r.status_code, r.text[:200])
            return _fallback_rca()
        data: dict[str, Any] = r.json()
        content = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or "{}"
        try:
            return json.loads(content)
        except Exception:  # noqa: BLE001
            log.warning("litellm rca returned non-JSON; falling back")
            return _fallback_rca()
    except Exception as exc:  # noqa: BLE001
        log.warning("litellm rca failed: %r", exc)
        return _fallback_rca()


def _fallback_rca() -> dict[str, Any]:
    """Deterministic fallback when LiteLLM is unreachable or returns garbage."""
    return {
        "failure_category": "unknown",
        "explanation": "LLM unavailable; cannot reason about cause.",
        "fix_candidates": [],
    }
