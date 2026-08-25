"""
Per-agent rate limiting middleware for Tryn-Heal (Phase 8).

Symmetric to ``agents/gate/middleware/rate_limit.py`` — shares the same
Redis counter key prefix (``tryn:ratelimit:{agent_id}``) so Heal and Gate
see the same per-agent request volume.

Behaviour:
  - Fails open on Redis errors (per the "don't make solutions fragile" rule).
  - Exempts ``/heal/health`` and ``/metrics`` so Prometheus scrapes
    and liveness probes aren't rate-limited.
  - Toggleable via ``RATE_LIMIT_ENABLED`` env var; budget via
    ``RATE_LIMIT_PER_MINUTE``.
"""

from __future__ import annotations

import logging
import os
from typing import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from heal.services import redis_client


log = logging.getLogger("heal.middleware.rate_limit")

EXEMPT_PATHS = {"/heal/health", "/heal/metrics", "/metrics"}


def _is_exempt(path: str) -> bool:
    return path in EXEMPT_PATHS


def _resolve_agent_id(request: Request) -> str:
    agent_id = request.headers.get("x-agent-id") or request.headers.get("X-Agent-Id")
    if agent_id:
        return agent_id.strip()
    fwd = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if fwd:
        return f"ip:{fwd.split(',', 1)[0].strip()}"
    if request.client and request.client.host:
        return f"ip:{request.client.host}"
    return "ip:unknown"


def _resolve_max_per_minute() -> int:
    raw = os.environ.get("RATE_LIMIT_PER_MINUTE", "600")
    try:
        return int(raw)
    except ValueError:
        log.warning("RATE_LIMIT_PER_MINUTE=%r is not an int, falling back to 600", raw)
        return 600


def _is_enabled() -> bool:
    return os.environ.get("RATE_LIMIT_ENABLED", "true").lower() != "false"


def _fail_closed() -> bool:
    return os.environ.get("RATE_LIMIT_FAIL_CLOSED", "false").lower() == "true"


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_per_minute: int | None = None) -> None:
        super().__init__(app)
        self._max = max_per_minute if max_per_minute is not None else _resolve_max_per_minute()

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if not _is_enabled() or _is_exempt(request.url.path):
            return await call_next(request)
        if request.method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            return await call_next(request)

        agent_id = _resolve_agent_id(request)
        try:
            allowed, retry_after = redis_client.rate_limit_check_headers(
                agent_id=agent_id,
                max_per_minute=self._max,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "rate_limit: redis check failed for agent=%s: %r", agent_id, exc
            )
            if _fail_closed():
                return JSONResponse(
                    status_code=503,
                    content={"detail": "rate limiter unavailable"},
                    headers={"Retry-After": "60"},
                )
            return await call_next(request)

        if not allowed:
            log.info(
                "rate_limit: 429 for agent=%s path=%s retry_after=%ds",
                agent_id,
                request.url.path,
                retry_after,
            )
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "rate limit exceeded",
                    "agent_id": agent_id,
                    "limit_per_minute": self._max,
                    "retry_after_seconds": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )

        response = await call_next(request)
        try:
            response.headers["X-RateLimit-Limit"] = str(self._max)
        except Exception:  # noqa: BLE001
            pass
        return response
