"""Shared helpers for the Tryn CLI.

Three concerns:
  * docker wrapper that shells out to ``docker compose`` against the
    repo's ``infra/docker-compose.yml`` (the operator surface never
    builds its own compose file);
  * service-name -> container-name mapping. compose's ``container_name``
    overrides the default ``tryn-<service>`` pattern in a few cases
    (the ``nginx`` service has ``container_name: tryn-nginx``), so we
    mirror ``scripts/wait-healthy.sh`` here;
  * ``.env`` reader that picks up overrides the user sets in
    ``.env`` / ``.env.example``.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional

# Service -> actual container-name. Mirror of scripts/wait-healthy.sh.
CONTAINER_NAMES = {
    "postgres": "tryn-postgres",
    "redis": "tryn-redis",
    "qdrant": "tryn-qdrant",
    "elasticsearch": "tryn-elasticsearch",
    "vault": "tryn-vault",
    "opa": "tryn-opa",
    "redpanda": "tryn-redpanda",
    "prometheus": "tryn-prometheus",
    "otel-collector": "tryn-otel-collector",
    "litellm": "tryn-litellm",
    "tryn-gate": "tryn-gate",
    "tryn-heal": "tryn-heal",
    "keycloak": "tryn-keycloak",
    "grafana": "tryn-grafana",
    "kibana": "tryn-kibana",
    "nginx": "tryn-nginx",
}

# Services that don't ship healthchecks. We treat them as healthy once
# they're in the ``running`` state (mirror of wait-healthy.sh).
NO_HEALTHCHECK = {"opa", "otel-collector"}


def compose_file() -> Path:
    """Path to the repo's docker-compose.yml."""
    # ../infra/docker-compose.yml relative to this file's package.
    here = Path(__file__).resolve().parents[2]
    return here / "infra" / "docker-compose.yml"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def run_compose(*args: str, check: bool = True, offline: bool = False, capture: bool = False) -> subprocess.CompletedProcess:
    """Run ``docker compose`` against the repo's compose file.

    Args:
        *args: ``docker compose`` arguments (e.g. ``"up", "-d", "tryn-gate"``).
        check: If True (default), raise on non-zero exit.
        offline: If True, layer ``infra/docker-compose.offline.yml`` on top.
        capture: If True, capture stdout/stderr; else stream to the terminal.
    """
    cmd: list[str] = ["docker", "compose", "-f", str(compose_file())]
    if offline:
        offline_path = compose_file().parent / "docker-compose.offline.yml"
        cmd += ["-f", str(offline_path)]
    cmd += list(args)
    return subprocess.run(
        cmd,
        cwd=repo_root(),
        check=check,
        text=True,
        capture_output=capture,
    )


def container_of(service: str) -> Optional[str]:
    """Return the actual container name for a compose service name."""
    return CONTAINER_NAMES.get(service)


def state_of(service: str) -> str:
    """Return ``docker inspect State.Status`` for a service's container.

    Possible values: ``running``, ``restarting``, ``starting``, ``exited``,
    ``missing`` (container does not exist).
    """
    container = container_of(service)
    if container is None:
        return "unknown"
    try:
        out = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Status}}", container],
            text=True,
        ).strip()
        return out or "missing"
    except subprocess.CalledProcessError:
        return "missing"


def health_of(service: str) -> str:
    """Return ``docker inspect State.Health.Status`` if a healthcheck
    is configured, otherwise fall back to ``State.Status``."""
    container = container_of(service)
    if container is None:
        return "unknown"
    try:
        if service in NO_HEALTHCHECK:
            return state_of(service)
        out = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", container],
            text=True,
        ).strip()
        return out or state_of(service)
    except subprocess.CalledProcessError:
        return "missing"


def load_env_file(path: Optional[Path] = None) -> dict[str, str]:
    """Read a simple ``KEY=value`` env file into a dict (no quoting logic).

    Used for the ``tryn config`` command — we surface what the user has
    in ``.env`` so they can see what's currently overriding compose defaults.
    """
    if path is None:
        path = repo_root() / ".env"
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def stream_logs(service: str, tail: int = 100) -> None:
    """Stream ``docker logs --tail`` for a service to the terminal.

    Falls back to ``docker compose logs`` (no -f) so the command exits
    after ``tail`` lines — this is what the spec's ``tryn logs <svc>``
    example expects.
    """
    out = run_compose("logs", "--tail", str(tail), service, check=False, capture=True)
    if out.stdout:
        print(out.stdout)
    if out.stderr:
        print(out.stderr)


def wait_until_healthy(timeout: int = 300) -> bool:
    """Block until every known service is healthy, mirroring wait-healthy.sh.

    Returns True on success, False on timeout.
    """
    import time

    deadline = time.time() + timeout
    services = [s for s in CONTAINER_NAMES if s != "nginx"]
    while time.time() < deadline:
        all_ok = True
        for svc in services:
            h = health_of(svc)
            if h not in ("healthy", "running"):
                all_ok = False
                break
        if all_ok:
            return True
        time.sleep(5)
    return False
