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
# they're in the ``running`` state (mirror of wait-healthy.sh). Kibana's
# in-compose healthcheck was removed (it flooded the Docker socket and
# wedged the daemon — see docker-compose.yml), so it's treated the same way.
NO_HEALTHCHECK = {"opa", "otel-collector", "kibana"}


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


def daemon_ok(timeout: int = 10) -> tuple[bool, str]:
    """Check the Docker daemon responds, WITHOUT ever restarting it.

    Returns ``(ok, detail)``. Tryn never restarts Docker Desktop / the daemon
    itself — only individual service containers (via `docker compose restart`).
    If the daemon is wedged, the CLI surfaces this and asks the operator to
    restart Docker manually rather than doing it for them.
    """
    try:
        proc = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except FileNotFoundError:
        return False, "docker CLI not found on PATH"
    except subprocess.TimeoutExpired:
        return False, "daemon did not respond (likely wedged)"
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or "daemon not reachable").strip()[:200]
    return True, (proc.stdout or "").strip()


def require_daemon(console=None) -> None:
    """Abort the current command with guidance if the daemon isn't healthy.

    Prints Windows-specific recovery steps and raises SystemExit(3). We do
    NOT attempt to restart Docker — that is deliberately the operator's call.
    """
    ok, detail = daemon_ok()
    if ok:
        return
    msg = (
        f"Docker daemon is not responding ({detail}).\n"
        "Tryn does not restart Docker for you — please restart it manually:\n"
        "  - Windows/macOS: quit and reopen Docker Desktop\n"
        "  - Linux: sudo systemctl restart docker\n"
        "Then re-run your command. (Your data volumes are preserved.)"
    )
    if console is not None:
        console.print(f"[red]{msg}[/red]")
    else:
        print(msg)
    raise SystemExit(3)


def container_of(service: str) -> Optional[str]:
    """Return the actual container name for a compose service name."""
    return CONTAINER_NAMES.get(service)


# --------------------------------------------------------------------------- #
# Batched status — ONE `docker compose ps` call for the whole stack.
#
# The previous implementation issued one `docker inspect` per service on every
# poll (13+ subprocess calls, each a round-trip over the Windows Docker named
# pipe). During `tryn start` that ran every few seconds for up to 5 minutes and
# was a primary cause of the daemon-wedge. We now read every service's state in
# a single `docker compose ps --format json` call and cache it briefly so
# status/wait/health-of all share one round-trip.
# --------------------------------------------------------------------------- #
import json
import time as _time

_PS_CACHE: dict[str, tuple[float, dict[str, dict[str, str]]]] = {}
_PS_CACHE_TTL = 2.0  # seconds — collapse rapid repeated calls into one


def _compose_ps(use_cache: bool = True) -> dict[str, dict[str, str]]:
    """Return {service_name: {"state": ..., "health": ...}} in ONE call.

    Parses ``docker compose ps --format json`` (NDJSON in Compose v2.21+,
    a JSON array in older versions — both handled). Never raises: on any
    error returns an empty map so callers degrade to "missing".
    """
    now = _time.time()
    if use_cache:
        cached = _PS_CACHE.get("ps")
        if cached and now - cached[0] < _PS_CACHE_TTL:
            return cached[1]

    result: dict[str, dict[str, str]] = {}
    try:
        proc = run_compose("ps", "--format", "json", "-a", check=False, capture=True)
        raw = (proc.stdout or "").strip()
        rows: list[dict] = []
        if raw.startswith("["):
            rows = json.loads(raw)
        else:
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        for row in rows:
            svc = row.get("Service") or ""
            if not svc:
                continue
            result[svc] = {
                "state": (row.get("State") or "missing").lower(),
                "health": (row.get("Health") or "").lower(),
            }
    except Exception:  # noqa: BLE001 — status must never crash the CLI
        result = {}

    _PS_CACHE["ps"] = (now, result)
    return result


def state_of(service: str) -> str:
    """Return the container state (running/exited/restarting/missing)."""
    if service not in CONTAINER_NAMES:
        return "unknown"
    return _compose_ps().get(service, {}).get("state", "missing")


def health_of(service: str) -> str:
    """Return the healthcheck status, or fall back to the container state
    for services that ship no healthcheck (opa/otel-collector/kibana)."""
    if service not in CONTAINER_NAMES:
        return "unknown"
    info = _compose_ps().get(service)
    if info is None:
        return "missing"
    if service in NO_HEALTHCHECK:
        return info["state"]
    return info["health"] or info["state"]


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


def wait_until_healthy(timeout: int = 300, poll_interval: int = 10) -> bool:
    """Block until every known service is healthy.

    Uses a SINGLE ``docker compose ps`` call per poll cycle (not one
    ``docker inspect`` per service) and polls every ``poll_interval`` seconds
    (default 10s, not 5s) so the wait loop puts minimal load on the Docker
    daemon — this loop previously ran ~13 API calls every 5s for up to 5
    minutes and was a primary cause of the Windows daemon-wedge.

    Returns True once every service is healthy/running, False on timeout.
    """
    import time

    deadline = time.time() + timeout
    services = [s for s in CONTAINER_NAMES if s != "nginx"]
    while time.time() < deadline:
        ps = _compose_ps(use_cache=False)  # fresh read each cycle
        all_ok = True
        for svc in services:
            info = ps.get(svc)
            if info is None:
                all_ok = False
                break
            status = info["state"] if svc in NO_HEALTHCHECK else (info["health"] or info["state"])
            if status not in ("healthy", "running"):
                all_ok = False
                break
        if all_ok:
            return True
        time.sleep(poll_interval)
    return False
