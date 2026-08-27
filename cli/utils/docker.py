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
import platform
import shutil
import subprocess
import time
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


def cli_invocation() -> str:
    """How to invoke the Tryn CLI in a way that actually works on THIS host.

    Returns ``"tryn"`` when the console-script entrypoint is on PATH, else
    ``"python -m cli.tryn"`` — the reliable fallback for operators who ran
    ``python -m cli.tryn install`` directly without a ``pip install`` that put
    the ``tryn`` shim on PATH (common on fresh Windows shells). Every "next
    steps" message uses this so we never tell the user to run a command their
    shell can't find.
    """
    if shutil.which("tryn"):
        return "tryn"
    return "python -m cli.tryn"


def run_compose(*args: str, check: bool = True, offline: bool = False, lite: bool = False, capture: bool = False) -> subprocess.CompletedProcess:
    """Run ``docker compose`` against the repo's compose file.

    Args:
        *args: ``docker compose`` arguments (e.g. ``"up", "-d", "tryn-gate"``).
        check: If True (default), raise on non-zero exit.
        offline: If True, layer ``infra/docker-compose.offline.yml`` on top.
        lite: If True, layer ``infra/docker-compose.lite.yml`` LAST so its
            trimmed resource limits win (the low-RAM profile).
        capture: If True, capture stdout/stderr; else stream to the terminal.
    """
    cmd: list[str] = ["docker", "compose", "-f", str(compose_file())]
    if offline:
        offline_path = compose_file().parent / "docker-compose.offline.yml"
        cmd += ["-f", str(offline_path)]
    if lite:
        # Layered last so its limits override both base and offline.
        lite_path = compose_file().parent / "docker-compose.lite.yml"
        cmd += ["-f", str(lite_path)]
    cmd += list(args)
    return subprocess.run(
        cmd,
        cwd=repo_root(),
        check=check,
        text=True,
        capture_output=capture,
    )


def pull_with_retry(*, offline: bool = False, lite: bool = False, attempts: int = 3, console=None) -> bool:
    """Stream ``docker compose pull`` and retry on transient failures.

    Images are streamed (not captured) so a large first-time pull (e.g. the
    ~1.5 GB Ollama image in offline mode) shows live progress instead of
    looking hung. A failed pull is retried with linear backoff — a mid-download
    network blip is the most common cause and almost always succeeds on retry.
    Returns True once a pull succeeds, False if every attempt failed.
    """
    for attempt in range(1, attempts + 1):
        result = run_compose("pull", offline=offline, lite=lite, check=False, capture=False)
        if result.returncode == 0:
            return True
        if attempt < attempts:
            backoff = 5 * attempt
            _emit(
                console,
                f"  pull failed (exit {result.returncode}); retrying in {backoff}s "
                f"(attempt {attempt + 1}/{attempts})…",
                "yellow",
            )
            time.sleep(backoff)
    return False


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


def _emit(console, msg: str, style: str = "") -> None:
    """Print through the rich console when available, else plain stdout."""
    if console is not None:
        console.print(f"[{style}]{msg}[/{style}]" if style else msg)
    else:
        print(msg)


def _find_docker_desktop_exe() -> Optional[str]:
    """Locate the Docker Desktop launcher on Windows/macOS, or None."""
    system = platform.system()
    if system == "Windows":
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Docker\Docker\Docker Desktop.exe"),
            os.path.expandvars(r"%ProgramW6432%\Docker\Docker\Docker Desktop.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Docker\Docker Desktop.exe"),
        ]
        for c in candidates:
            if c and os.path.isfile(c):
                return c
    elif system == "Darwin":
        if os.path.isdir("/Applications/Docker.app"):
            return "/Applications/Docker.app"
    return None


def _start_docker_desktop(console=None) -> bool:
    """Attempt to START (not restart) a stopped Docker Desktop.

    Prefers the documented ``docker desktop start`` CLI (Docker Desktop 4.37+);
    falls back to launching the app directly. Returns True if a start was
    *initiated* (the caller still polls the daemon). This never touches a
    *wedged* daemon's state — it only launches the app; if the engine is hung
    rather than stopped, the subsequent poll simply times out and we fall back
    to manual guidance.
    """
    # 1. `docker desktop start` — the supported, idempotent path.
    if shutil.which("docker"):
        try:
            proc = subprocess.run(
                ["docker", "desktop", "start"],
                capture_output=True, text=True, timeout=90, check=False,
            )
            # Exit 0 = started/already-running. A non-zero here usually means
            # the `desktop` subcommand isn't available on this Docker version,
            # so we fall through to launching the app directly.
            if proc.returncode == 0:
                _emit(console, "  Docker Desktop start requested via `docker desktop start`.", "dim")
                return True
        except (subprocess.SubprocessError, OSError):
            pass

    # 2. Launch the app directly.
    exe = _find_docker_desktop_exe()
    if not exe:
        return False
    try:
        system = platform.system()
        if system == "Windows":
            # Detached launch; the app takes over from here.
            subprocess.Popen(["cmd", "/c", "start", "", exe], close_fds=True)
        elif system == "Darwin":
            subprocess.Popen(["open", "-a", "Docker"], close_fds=True)
        else:
            return False
        _emit(console, "  Launching Docker Desktop…", "dim")
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def wait_for_daemon(timeout: int = 120, console=None) -> bool:
    """Poll ``daemon_ok`` until the daemon answers or ``timeout`` elapses."""
    deadline = time.time() + timeout
    first = True
    while time.time() < deadline:
        ok, _ = daemon_ok(timeout=5)
        if ok:
            return True
        if first:
            _emit(console, f"  Waiting for the Docker engine (up to {timeout}s)…", "dim")
            first = False
        time.sleep(3)
    return False


def require_daemon(console=None, auto_start: Optional[bool] = None, wait: int = 180) -> None:
    """Ensure the Docker daemon is responding before continuing.

    Behavior:
      * If the daemon is already up, return immediately.
      * Otherwise, on Windows/macOS, attempt to START a stopped Docker Desktop
        (via ``docker desktop start`` or by launching the app) and wait up to
        ``wait`` seconds for the engine to come up. This is the "fully
        automated" path — a common fresh-install snag is simply that Docker
        Desktop was never launched.
      * If auto-start is disabled, unavailable, or does not bring the daemon up
        in time, print recovery guidance and raise SystemExit(3).

    We START a stopped app but never force-RESTART a wedged daemon (no
    ``wsl --shutdown``, no process kills) — recovering a hung engine stays the
    operator's deliberate call. Opt out entirely with TRYN_NO_AUTO_START_DOCKER=1.
    """
    ok, detail = daemon_ok()
    if ok:
        return

    if auto_start is None:
        auto_start = os.environ.get("TRYN_NO_AUTO_START_DOCKER", "").strip() not in ("1", "true", "yes")

    if auto_start and platform.system() in ("Windows", "Darwin"):
        _emit(console, f"Docker daemon is not responding ({detail}).", "yellow")
        _emit(console, "Attempting to start Docker Desktop for you…", "yellow")
        if _start_docker_desktop(console) and wait_for_daemon(wait, console):
            _emit(console, "  Docker engine is up. Continuing.", "green")
            return
        _emit(console, "  Automatic start did not bring the engine up in time.", "yellow")

    msg = (
        f"Docker daemon is not responding ({detail}).\n"
        "Tryn does not force-restart a wedged Docker for you — please start it manually:\n"
        "  - Windows/macOS: open Docker Desktop and wait for the whale icon to settle\n"
        "  - Linux: sudo systemctl start docker\n"
        "Then re-run your command. (Your data volumes are preserved.)\n"
        "  (Set TRYN_NO_AUTO_START_DOCKER=1 to disable the automatic start attempt.)"
    )
    _emit(console, msg, "red")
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
