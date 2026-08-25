"""
Per-agent rate limiting middleware for Tryn-Gate (Phase 8).

Reads ``X-Agent-Id`` from the request headers (falls back to the client
IP). Calls ``services.redis_client.rate_limit_check_headers`` and, when the
counter is over budget, responds with HTTP 429 + a ``Retry-After`` header
indicating seconds until the bucket rolls over.

Design constraints:
  - **Fail-open on Redis errors.** A Redis outage must not take Gate down.
    The middleware logs the exception and lets the request through (per
    the "don't make solutions fragile" feedback). To switch to fail-closed
    behaviour, set ``RATE_LIMIT_FAIL_CLOSED=1`` in the environment.
  - **Health endpoints are exempt.** ``/gate/health`` and ``/metrics`` are
    not subject to rate limits — they are operator-facing and used by
    Prometheus / liveness probes.
  - **Disabled by env flag.** ``RATE_LIMIT_ENABLED=false`` short-circuits
    the middleware; useful for tests and dev.
"""

from __future__ import annotations

import logging
import os
from typing import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from gate.services import redis_client


log = logging.getLogger("gate.middleware.rate_limit")

# Paths that bypass the rate limiter. These are operator-facing probes;
# putting them behind a counter would cause Prometheus scrapes to fail
# under load and trigger false alarms.
EXEMPT_PATHS = {"/gate/health", "/gate/metrics", "/metrics"}


def _is_exempt(path: str) -> bool:
    """Exact match against the exempt set. ``/gate/healthcheck`` would
    not match — only the canonical health/metrics paths do."""
    return path in EXEMPT_PATHS


def _resolve_agent_id(request: Request) -> str:
    """Read the agent identifier for rate-limit accounting.

    Priority: ``X-Agent-Id`` header → ``X-Forwarded-For`` client IP →
    ``request.client.host``. Always returns a non-empty string so the
    Redis key is well-formed.
    """
    agent_id = request.headers.get("x-agent-id") or request.headers.get("X-Agent-Id")
    if agent_id:
        return agent_id.strip()
    fwd = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if fwd:
        # X-Forwarded-For can be a comma-separated chain. Take the leftmost.
        return f"ip:{fwd.split(',', 1)[0].strip()}"
    if request.client and request.client.host:
        return f"ip:{request.client.host}"
    return "ip:unknown"


def _resolve_max_per_minute() -> int:
    """Read RATE_LIMIT_PER_MINUTE from env, defaulting to 600.

    Tests bump this to a high number so the limiter doesn't trip during
    normal test traffic."""
    raw = os.environ.get("RATE_LIMIT_PER_MINUTE", "600")
    try:
        return int(raw)
    except ValueError:
        log.warning("RATE_LIMIT_PER_MINUTE=%r is not an int, falling back to 600", raw)
        return 600


def _is_enabled() -> bool:
    return os.environ.get("RATE_LIMIT_ENABLED", "true").lower() != "false"


def _fail_closed() -> bool:
    """When True, Redis errors block requests. Default: fail-open."""
    return os.environ.get("RATE_LIMIT_FAIL_CLOSED", "false").lower() == "true"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-agent Redis-backed rate limiter.

    Sits in front of every request, increments a per-agent counter with
    a 60s TTL, and returns 429 when the counter exceeds the configured
    budget.
    """

    def __init__(self, app, max_per_minute: int | None = None) -> None:
        super().__init__(app)
        self._max = max_per_minute if max_per_minute is not None else _resolve_max_per_minute()

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Bypass: disabled, exempt path, or non-rate-limit methods.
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
            # Fail-open by default. A Redis blip must not cascade into a
            # Gate outage — clients would otherwise see 5xx on every request.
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

        # Allowed — pass through but stamp the limit on the response so
        # operators can see counter headroom when debugging.
        response = await call_next(request)
        try:
            response.headers["X-RateLimit-Limit"] = str(self._max)
        except Exception:  # noqa: BLE001
            # Some response types (StreamingResponse, etc.) reject header
            # mutation. Don't fail the request on that.
            pass
        return response
