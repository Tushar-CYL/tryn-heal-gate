"""
Health endpoint per doc §4.4.

  GET /gate/health -> {status, checks}
"""

from __future__ import annotations

import logging

from fastapi import APIRouter

from gate.schemas import HealthResponse
from gate.services import opa, postgres, qdrant, redis_client
from gate.services import litellm as litellm_service


log = logging.getLogger("gate.routers.health")

router = APIRouter(prefix="/gate", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    checks: dict[str, str] = {}

    # Postgres
    try:
        postgres.health_check()
        checks["postgres"] = "ok"
    except Exception as exc:  # noqa: BLE001
        log.warning("health: postgres failed: %r", exc)
        checks["postgres"] = f"error: {exc!r}"

    # Qdrant
    try:
        qdrant.ensure_collections()
        checks["qdrant"] = "ok"
    except Exception as exc:  # noqa: BLE001
        log.warning("health: qdrant failed: %r", exc)
        checks["qdrant"] = f"error: {exc!r}"

    # Redis — Phase 8: use a plain ping() instead of the rate-limit counter.
    # The earlier code called `rate_limit_check("__health__", scope="health")`
    # but the function signature is (agent_id, max_per_minute=600) — the
    # `scope` kwarg would TypeError. ping() is what we actually want to know.
    try:
        redis_client._c().ping()
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        log.warning("health: redis failed: %r", exc)
        checks["redis"] = f"error: {exc!r}"

    # OPA
    try:
        result = opa.evaluate({"probe": True})
        if result in {"allow", "deny", "escalate"}:
            checks["opa"] = "ok"
        else:
            checks["opa"] = f"unexpected: {result}"
    except Exception as exc:  # noqa: BLE001
        log.warning("health: opa failed: %r", exc)
        checks["opa"] = f"error: {exc!r}"

    # LiteLLM — best effort, may be missing.
    # Phase 6 — the dict shape is {"status": bool, "provider": "groq"|"ollama"}
    # so /gate/health can label the active runtime. We unwrap into a nested
    # dict so the schema's `dict[str, object]` field passes through cleanly.
    try:
        result = litellm_service.probe()  # dict
        checks["litellm"] = result
    except Exception as exc:  # noqa: BLE001
        log.warning("health: litellm failed: %r", exc)
        checks["litellm"] = {"status": False, "provider": "unknown", "error": repr(exc)}

    # overall: "ok" iff every check is "ok" (string) or {"status": True, ...}.
    def _is_ok(v: object) -> bool:
        if isinstance(v, str):
            return v == "ok"
        if isinstance(v, dict):
            return bool(v.get("status"))
        return False

    overall = "ok" if all(_is_ok(v) for v in checks.values()) else "degraded"
    return HealthResponse(status=overall, checks=checks)
