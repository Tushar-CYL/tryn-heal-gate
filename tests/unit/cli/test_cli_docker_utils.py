"""Unit tests for the daemon-friendly Docker helpers.

These verify the changes that stop the CLI from wedging the Docker daemon:
a single batched ``docker compose ps`` (instead of per-service inspects) and
the ``daemon_ok``/``require_daemon`` guard that reports — but never fixes — a
wedged daemon.
"""

from __future__ import annotations

import pytest


class _FakeProc:
    def __init__(self, stdout="", returncode=0, stderr=""):
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr


@pytest.fixture
def docker_mod(monkeypatch):
    from cli.utils import docker as d
    d._PS_CACHE.clear()
    return d


def test_compose_ps_parses_ndjson(docker_mod, monkeypatch):
    ndjson = (
        '{"Service":"postgres","State":"running","Health":"healthy"}\n'
        '{"Service":"tryn-gate","State":"running","Health":"starting"}\n'
        '{"Service":"opa","State":"running","Health":""}'
    )
    monkeypatch.setattr(docker_mod, "run_compose", lambda *a, **k: _FakeProc(ndjson))
    m = docker_mod._compose_ps(use_cache=False)
    assert m["postgres"] == {"state": "running", "health": "healthy"}
    assert docker_mod.health_of("tryn-gate") == "starting"
    # opa has no healthcheck -> falls back to state
    assert docker_mod.health_of("opa") == "running"
    assert docker_mod.state_of("postgres") == "running"


def test_compose_ps_parses_json_array(docker_mod, monkeypatch):
    arr = '[{"Service":"redis","State":"running","Health":"healthy"}]'
    monkeypatch.setattr(docker_mod, "run_compose", lambda *a, **k: _FakeProc(arr))
    assert docker_mod._compose_ps(use_cache=False)["redis"]["health"] == "healthy"


def test_compose_ps_never_raises_on_garbage(docker_mod, monkeypatch):
    monkeypatch.setattr(docker_mod, "run_compose", lambda *a, **k: _FakeProc("not json"))
    assert docker_mod._compose_ps(use_cache=False) == {}
    # unknown/missing service degrades to "missing", never crashes
    assert docker_mod.state_of("postgres") == "missing"


def test_wait_until_healthy_uses_single_call(docker_mod, monkeypatch):
    """The wait loop must read all services from ONE compose-ps call."""
    calls = {"n": 0}
    healthy = '{"Service":"%s","State":"running","Health":"healthy"}'
    lines = "\n".join(
        healthy % s for s in docker_mod.CONTAINER_NAMES if s != "nginx"
    )

    def fake(*a, **k):
        calls["n"] += 1
        return _FakeProc(lines)

    monkeypatch.setattr(docker_mod, "run_compose", fake)
    assert docker_mod.wait_until_healthy(timeout=5, poll_interval=1) is True
    # One cycle should be enough -> exactly one compose-ps call, not one-per-service
    assert calls["n"] == 1


def test_daemon_ok_reports_wedge(docker_mod, monkeypatch):
    import subprocess

    def boom(*a, **k):
        raise subprocess.TimeoutExpired(cmd="docker", timeout=10)

    monkeypatch.setattr(subprocess, "run", boom)
    ok, detail = docker_mod.daemon_ok(timeout=1)
    assert ok is False and "wedged" in detail.lower()


def test_daemon_ok_healthy(docker_mod, monkeypatch):
    import subprocess

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _FakeProc("26.1.0\n"))
    ok, detail = docker_mod.daemon_ok(timeout=1)
    assert ok is True and detail == "26.1.0"


def test_require_daemon_raises_when_down(docker_mod, monkeypatch):
    # auto_start=False keeps this a pure "daemon down -> abort" assertion with
    # no attempt to launch Docker Desktop (which would block on a real host).
    monkeypatch.setattr(docker_mod, "daemon_ok", lambda timeout=10: (False, "wedged"))
    with pytest.raises(SystemExit):
        docker_mod.require_daemon(auto_start=False)


def test_require_daemon_returns_when_already_up(docker_mod, monkeypatch):
    monkeypatch.setattr(docker_mod, "daemon_ok", lambda timeout=10: (True, "29.6.2"))
    # Must not raise and must not try to start anything.
    called = {"start": False}
    monkeypatch.setattr(docker_mod, "_start_docker_desktop", lambda console=None: called.__setitem__("start", True) or True)
    docker_mod.require_daemon()
    assert called["start"] is False


def test_require_daemon_auto_starts_then_continues(docker_mod, monkeypatch):
    """Daemon down -> start Docker Desktop -> engine comes up -> no raise."""
    monkeypatch.setattr(docker_mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(docker_mod, "daemon_ok", lambda timeout=10: (False, "npipe not found"))
    started = {"n": 0}
    monkeypatch.setattr(docker_mod, "_start_docker_desktop", lambda console=None: started.__setitem__("n", started["n"] + 1) or True)
    monkeypatch.setattr(docker_mod, "wait_for_daemon", lambda timeout=120, console=None: True)
    docker_mod.require_daemon(wait=1)  # returns normally
    assert started["n"] == 1


def test_require_daemon_aborts_when_autostart_unavailable(docker_mod, monkeypatch):
    """Start can't be initiated (no CLI/app) -> fall back to manual + abort."""
    monkeypatch.setattr(docker_mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(docker_mod, "daemon_ok", lambda timeout=10: (False, "down"))
    monkeypatch.setattr(docker_mod, "_start_docker_desktop", lambda console=None: False)
    with pytest.raises(SystemExit):
        docker_mod.require_daemon(wait=1)


def test_pull_with_retry_succeeds_after_transient_failure(docker_mod, monkeypatch):
    outcomes = [_FakeProc(returncode=1), _FakeProc(returncode=0)]
    calls = {"n": 0}

    def fake(*a, **k):
        calls["n"] += 1
        return outcomes[min(calls["n"] - 1, len(outcomes) - 1)]

    monkeypatch.setattr(docker_mod, "run_compose", fake)
    monkeypatch.setattr(docker_mod.time, "sleep", lambda *_a, **_k: None)
    assert docker_mod.pull_with_retry(attempts=3) is True
    assert calls["n"] == 2


def test_pull_with_retry_gives_up_bounded(docker_mod, monkeypatch):
    calls = {"n": 0}
    monkeypatch.setattr(docker_mod, "run_compose", lambda *a, **k: calls.__setitem__("n", calls["n"] + 1) or _FakeProc(returncode=1))
    monkeypatch.setattr(docker_mod.time, "sleep", lambda *_a, **_k: None)
    assert docker_mod.pull_with_retry(attempts=3) is False
    assert calls["n"] == 3


def test_run_compose_layers_lite_last(docker_mod, monkeypatch):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return _FakeProc()

    import subprocess
    monkeypatch.setattr(subprocess, "run", fake_run)
    docker_mod.run_compose("up", "-d", offline=True, lite=True, check=False)
    cmd = captured["cmd"]
    files = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-f"]
    # base, then offline, then lite LAST so its limits win.
    assert files[-1].endswith("docker-compose.lite.yml")
    assert any(f.endswith("docker-compose.offline.yml") for f in files)
    assert files[0].endswith("docker-compose.yml")


def test_cli_invocation_prefers_tryn_on_path(docker_mod, monkeypatch):
    monkeypatch.setattr(docker_mod.shutil, "which", lambda name: "/usr/bin/tryn" if name == "tryn" else None)
    assert docker_mod.cli_invocation() == "tryn"


def test_cli_invocation_falls_back_to_module(docker_mod, monkeypatch):
    monkeypatch.setattr(docker_mod.shutil, "which", lambda name: None)
    assert docker_mod.cli_invocation() == "python -m cli.tryn"


def test_require_daemon_respects_opt_out_env(docker_mod, monkeypatch):
    monkeypatch.setenv("TRYN_NO_AUTO_START_DOCKER", "1")
    monkeypatch.setattr(docker_mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(docker_mod, "daemon_ok", lambda timeout=10: (False, "down"))
    # Opt-out means we must NOT attempt a start.
    monkeypatch.setattr(docker_mod, "_start_docker_desktop", lambda console=None: pytest.fail("should not start when opted out"))
    with pytest.raises(SystemExit):
        docker_mod.require_daemon()
