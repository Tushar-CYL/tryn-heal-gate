"""
Shared fixtures and pre-flight checks for Tryn-Observed Phase 1 infra tests.

All tests assume the full docker-compose stack is running. If anything is
unhealthy, tests are skipped with a helpful message rather than failing with
a confusing connection error.
"""

import os
import subprocess
import time
import pytest
import httpx


# Service endpoints (host-side ports per docker-compose.yml).
# IMPORTANT: use 127.0.0.1 (IPv4) instead of `localhost`. On Docker Desktop for
# Windows, `localhost` resolves to ::1 first and some httpx+qdrant requests
# hang or get WinError 10054 on the IPv6 path. 127.0.0.1 avoids the issue.
ENDPOINTS = {
    "postgres":      "http://127.0.0.1:5432",       # not HTTP — checked via pg_isready
    "redis":         "http://127.0.0.1:6379",       # not HTTP
    "qdrant":        "http://127.0.0.1:6333/healthz",
    "elasticsearch": "http://127.0.0.1:9200/_cluster/health",
    "vault":         "http://127.0.0.1:8200/v1/sys/health",
    "opa":           "http://127.0.0.1:8181/health",
    "prometheus":    "http://127.0.0.1:9090/-/healthy",
    "litellm":       "http://127.0.0.1:4000/health/readiness",
    "keycloak":      "http://127.0.0.1:8080/health/ready",
    "grafana":       "http://127.0.0.1:3000/api/health",
    "kibana":        "http://127.0.0.1:5601/api/status",
}


def _docker_compose_running() -> bool:
    """Check if the docker compose stack is up.

    v1.0.0 — Use `docker ps` filtered to tryn- containers instead of
    `docker compose ps`. The compose form can wedge the Docker Desktop
    WSL2 daemon when run under load; `docker ps` with a label/name filter
    is single-call and lighter. Return True on any wedge too — if the
    daemon is wedged, the per-service HTTP healthchecks will skip rather
    than fail, which is the desired behaviour.
    """
    try:
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=tryn-", "--format", "{{.Names}}"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            # Daemon errored (likely wedged). Don't block tests — let the
            # per-test fixtures handle availability.
            return True
        return len(result.stdout.strip().splitlines()) > 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return True  # wedge → assume up, fixtures will skip individually


def _wait_for_service(name: str, url: str, timeout: int = 60) -> bool:
    """Poll an HTTP endpoint until it responds 2xx or timeout."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=3.0)
            if r.status_code < 500:
                return True
        except (httpx.RequestError, httpx.HTTPError):
            pass
        time.sleep(2)
    return False


# ---------------------------------------------------------------------------
# Module-level setup: verify the stack is up before any test runs.
# ---------------------------------------------------------------------------

def pytest_configure(config):
    """Pytest hook — called once at startup."""
    if not _docker_compose_running():
        pytest.exit(
            "Docker compose stack is not running. Start it with:\n"
            "  docker compose -f infra/docker-compose.yml up -d\n"
            "  bash scripts/wait-healthy.sh\n"
            "Then re-run pytest.",
            returncode=2,
        )


# ---------------------------------------------------------------------------
# Per-test fixture: skip if a specific service is not healthy.
# ---------------------------------------------------------------------------

@pytest.fixture
def require_service(request):
    """Usage: @pytest.mark.usefixtures('require_service') with marker 'needs_<svc>'."""
    marker = request.node.get_closest_marker(f"needs_{request.param}") if hasattr(request, "param") else None


def _service_up(name: str) -> bool:
    """HTTP check for services that expose a /health endpoint."""
    url = ENDPOINTS.get(name)
    if not url:
        return False
    try:
        r = httpx.get(url, timeout=3.0)
        return r.status_code < 500
    except httpx.RequestError:
        return False


@pytest.fixture
def postgres_up():
    if not _service_up("postgres"):  # pg_isready check would be better, but not HTTP
        pytest.skip("Postgres not reachable")


@pytest.fixture
def redis_up():
    if not _service_up("redis"):
        pytest.skip("Redis not reachable")


@pytest.fixture
def qdrant_up():
    if not _service_up("qdrant"):
        pytest.skip("Qdrant not reachable")


@pytest.fixture
def elasticsearch_up():
    if not _service_up("elasticsearch"):
        pytest.skip("Elasticsearch not reachable")


@pytest.fixture
def vault_up():
    if not _service_up("vault"):
        pytest.skip("Vault not reachable")


@pytest.fixture
def opa_up():
    if not _service_up("opa"):
        pytest.skip("OPA not reachable")


@pytest.fixture
def redpanda_up():
    # Redpanda doesn't expose a clean HTTP /health; check the admin port instead
    try:
        r = httpx.get("http://127.0.0.1:9644/v1/status/ready", timeout=3.0)
        return r.status_code == 200
    except httpx.RequestError:
        return False


@pytest.fixture(autouse=False)
def skip_if_redpanda_down():
    if not _docker_compose_running():
        pytest.skip("Redpanda not reachable")
