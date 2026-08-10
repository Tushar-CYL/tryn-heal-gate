"""
Conftest for ``tests/unit/security/``.

These tests check static artefacts (compose YAML, Keycloak JSON, TLS
configs, middleware source files) and exercise the live services where
possible (OPA evaluation, Postgres role-layer enforcement, pip-audit).
Each test is responsible for skipping cleanly when its required backend
isn't reachable — see the HOST_ENV helpers.

Bare-name imports (``from services import ...``) don't apply here because
the security tests don't import the agent source. They use only the
qualified ``from gate.X`` / ``from heal.X`` form, which is set up by the
top-level conftest in ``tests/unit/conftest.py``.
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest


HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
GATE_DIR = REPO_ROOT / "agents" / "gate"
HEAL_DIR = REPO_ROOT / "agents" / "heal"
INFRA_DIR = REPO_ROOT / "infra"

for p in (GATE_DIR, HEAL_DIR, REPO_ROOT / "agents"):
    sp = str(p)
    if sp not in sys.path:
        sys.path.append(sp)


# ---------------------------------------------------------------------------
# HOST_ENV helpers — skip live tests when the backend isn't reachable.
# Mirrors the pattern from tests/unit/infra/conftest.py.
# ---------------------------------------------------------------------------


def _tcp_open(url: str, default_port: int, timeout: float = 0.5) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or "localhost"
    port = parsed.port or default_port
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session")
def opa_host_env() -> bool:
    """True if OPA is reachable on its configured host:port."""
    return _tcp_open(os.environ.get("OPA_URL", "http://opa:8181"), 8181)


@pytest.fixture(scope="session")
def postgres_host_env() -> bool:
    """True if Postgres is reachable."""
    pg_host = os.environ.get("PG_HOST", "postgres")
    pg_port = int(os.environ.get("PG_PORT", "5432"))
    try:
        with socket.create_connection((pg_host, pg_port), timeout=0.5):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session")
def redis_host_env() -> bool:
    """True if Redis is reachable."""
    return _tcp_open(
        f"redis://{os.environ.get('REDIS_HOST', 'redis')}:{os.environ.get('REDIS_PORT', '6379')}",
        6379,
    )


@pytest.fixture
def pinned_gate_path():
    """Pin sys.path[0] to the gate dir for tests that do bare-name imports.

    Mirrors the helper in tests/unit/gate/conftest.py but at a
    smaller scope — only flips when the test asks for it."""
    from tests.unit.conftest import _swap_sys_path_for
    _swap_sys_path_for(str(GATE_DIR))
    yield


@pytest.fixture
def pinned_heal_path():
    from tests.unit.conftest import _swap_sys_path_for
    _swap_sys_path_for(str(HEAL_DIR))
    yield
