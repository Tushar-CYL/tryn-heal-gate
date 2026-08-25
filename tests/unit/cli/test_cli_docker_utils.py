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
    monkeypatch.setattr(docker_mod, "daemon_ok", lambda timeout=10: (False, "wedged"))
    with pytest.raises(SystemExit):
        docker_mod.require_daemon()
