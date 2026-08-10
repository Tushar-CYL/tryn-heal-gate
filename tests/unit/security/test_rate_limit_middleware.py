"""
Rate-limit middleware — Phase 8 hardening test.

Verifies the middleware behavior against a FastAPI TestClient with a
monkeypatched ``redis_client.rate_limit_check_headers`` (so the test
doesn't depend on a live Redis):

  - First request: returns 200 + ``X-RateLimit-Limit`` header.
  - Over-budget request: returns 429 + ``Retry-After`` header.
  - Health endpoint: never rate-limited.
  - Redis error: fail-open — request goes through with a warning log.
  - Fail-closed mode: Redis error → 503 + Retry-After.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
GATE_DIR = REPO_ROOT / "agents" / "gate"


@pytest.fixture
def gate_app(monkeypatch, pinned_gate_path):
    """Import the Gate FastAPI app with a mocked redis counter.

    We avoid registering the actual middleware on the imported ``app``
    because that one runs against the live Redis. Instead, we build a
    minimal FastAPI app that mounts the middleware, plus a route we
    can hit.
    """
    # Disable middleware autostart at import time.
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "600")

    # Re-import with gate on path.
    import importlib
    import sys
    if "middleware" in sys.modules and "middleware.rate_limit" in sys.modules:
        importlib.reload(sys.modules["middleware.rate_limit"])
    # Add gate dir to sys.path so 'middleware' resolves.
    if str(GATE_DIR) not in sys.path:
        sys.path.insert(0, str(GATE_DIR))

    from middleware.rate_limit import RateLimitMiddleware

    from fastapi import FastAPI

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/gate/health")
    def _health():
        return {"status": "ok"}

    @app.get("/gate/agents")
    def _agents():
        return [{"id": "a1"}]

    return app


def test_rate_limit_allows_first_request(gate_app, monkeypatch):
    """Under-budget → 200 + X-RateLimit-Limit header."""
    from services import redis_client

    monkeypatch.setattr(
        redis_client, "rate_limit_check_headers",
        lambda agent_id, max_per_minute=600: (True, 0),
    )
    from fastapi.testclient import TestClient
    client = TestClient(gate_app)
    r = client.get("/gate/agents", headers={"X-Agent-Id": "agent-1"})
    assert r.status_code == 200
    assert r.headers.get("X-RateLimit-Limit") == "600"


def test_rate_limit_returns_429_on_over_budget(gate_app, monkeypatch):
    """Over-budget → 429 + Retry-After header."""
    from services import redis_client

    monkeypatch.setattr(
        redis_client, "rate_limit_check_headers",
        lambda agent_id, max_per_minute=600: (False, 42),
    )
    from fastapi.testclient import TestClient
    client = TestClient(gate_app)
    r = client.get("/gate/agents", headers={"X-Agent-Id": "agent-2"})
    assert r.status_code == 429
    assert r.headers.get("Retry-After") == "42"
    body = r.json()
    assert body["detail"] == "rate limit exceeded"
    assert body["agent_id"] == "agent-2"
    assert body["limit_per_minute"] == 600
    assert body["retry_after_seconds"] == 42


def test_rate_limit_health_endpoint_exempt(gate_app, monkeypatch):
    """Even when over budget, /gate/health is exempt."""
    from services import redis_client

    # The middleware short-circuits health BEFORE calling the counter,
    # so we set up the counter to throw if it's called (which would
    # fail the test).
    def _must_not_be_called(*args, **kwargs):
        raise AssertionError("rate_limit_check_headers called for health!")

    monkeypatch.setattr(
        redis_client, "rate_limit_check_headers", _must_not_be_called
    )
    from fastapi.testclient import TestClient
    client = TestClient(gate_app)
    r = client.get("/gate/health")
    assert r.status_code == 200


def test_rate_limit_fails_open_on_redis_error(gate_app, monkeypatch, caplog):
    """Redis error → request goes through, warning logged."""
    from services import redis_client

    def _raise(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(redis_client, "rate_limit_check_headers", _raise)
    monkeypatch.setenv("RATE_LIMIT_FAIL_CLOSED", "false")

    # Re-import the middleware to pick up the new env var.
    import importlib
    import sys
    mod = sys.modules["middleware.rate_limit"]
    importlib.reload(mod)
    from fastapi import FastAPI
    from middleware.rate_limit import RateLimitMiddleware

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/gate/agents")
    def _agents():
        return [{"id": "a1"}]

    from fastapi.testclient import TestClient
    client = TestClient(app)

    with caplog.at_level(logging.WARNING, logger="gate.middleware.rate_limit"):
        r = client.get("/gate/agents", headers={"X-Agent-Id": "agent-x"})

    assert r.status_code == 200
    assert any("redis check failed" in rec.message for rec in caplog.records)


def test_rate_limit_fails_closed_on_redis_error_when_configured(
    gate_app, monkeypatch
):
    """When RATE_LIMIT_FAIL_CLOSED=true, Redis error → 503."""
    from services import redis_client

    def _raise(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(redis_client, "rate_limit_check_headers", _raise)
    monkeypatch.setenv("RATE_LIMIT_FAIL_CLOSED", "true")

    import importlib
    import sys
    mod = sys.modules["middleware.rate_limit"]
    importlib.reload(mod)
    from fastapi import FastAPI
    from middleware.rate_limit import RateLimitMiddleware

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/gate/agents")
    def _agents():
        return [{"id": "a1"}]

    from fastapi.testclient import TestClient
    client = TestClient(app)
    r = client.get("/gate/agents", headers={"X-Agent-Id": "agent-y"})
    assert r.status_code == 503
    assert r.headers.get("Retry-After") == "60"


def test_rate_limit_disabled_by_env(gate_app, monkeypatch):
    """When RATE_LIMIT_ENABLED=false, the middleware is a no-op."""
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    from services import redis_client

    def _must_not_be_called(*args, **kwargs):
        raise AssertionError("counter should not be called when disabled")

    monkeypatch.setattr(redis_client, "rate_limit_check_headers", _must_not_be_called)

    import importlib
    import sys
    mod = sys.modules["middleware.rate_limit"]
    importlib.reload(mod)
    from fastapi import FastAPI
    from middleware.rate_limit import RateLimitMiddleware

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/gate/agents")
    def _agents():
        return [{"id": "a1"}]

    from fastapi.testclient import TestClient
    client = TestClient(app)
    r = client.get("/gate/agents", headers={"X-Agent-Id": "agent-z"})
    assert r.status_code == 200
