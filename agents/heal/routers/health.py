"""Health endpoint router for Tryn-Heal."""

from __future__ import annotations

from fastapi import APIRouter

from heal.services import (
    elasticsearch_client,
    litellm,
    postgres,
    qdrant,
    redis_client,
    vault,
)


router = APIRouter(tags=["health"])


def _is_ok(value: object) -> bool:
    """A check is 'ok' if it's a True bool OR a dict with status=True.

    Phase 6 — litellm.health_check() returns a dict so the runtime can
    label the active provider. Other checks return raw bools.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, dict):
        return bool(value.get("status"))
    return False


@router.get("/heal/health")
def health() -> dict[str, object]:
    """Per doc §3.4 — structured health response with one check per downstream."""
    checks: dict[str, object] = {
        "postgres": postgres.health_check(),
        "redis": redis_client.health_check(),
        "qdrant": qdrant.health_check(),
        "elasticsearch": elasticsearch_client.health_check(),
        "litellm": litellm.health_check(),
        "vault": vault.health_check(),
    }
    overall = all(_is_ok(v) for v in checks.values())
    return {
        "status": "healthy" if overall else "degraded",
        "checks": checks,
    }
