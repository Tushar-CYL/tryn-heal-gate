"""Unit tests for ``tryn doctor`` — the install/runtime self-diagnosis.

These assert the exit-code contract (0 clean / 1 blocking / 2 warnings-only)
and that the three primary failure classes are detected: a wedged daemon, a
port conflict, and an invalid compose config. No Docker or network required —
every probe is monkeypatched.
"""

from __future__ import annotations

import typer
from typer.testing import CliRunner

from cli.commands import doctor
from cli.utils import preflight

runner = CliRunner()


def _app():
    app = typer.Typer()
    doctor.register(app)
    return app


def _cr(name, ok, detail, fatal=False):
    return preflight.CheckResult(name=name, ok=ok, detail=detail, fatal=fatal)


def _patch(monkeypatch, *, daemon=(True, "26.1.0"), checks=None, compose=(True, "valid"), env=True):
    monkeypatch.setattr(doctor.docker_utils, "daemon_ok", lambda timeout=10: daemon)
    monkeypatch.setattr(doctor.preflight, "run_all", lambda: checks if checks is not None else [_cr("Docker", True, "26.1.0", fatal=True)])
    monkeypatch.setattr(doctor, "_validate_compose", lambda: compose)
    monkeypatch.setattr(doctor.docker_utils, "repo_root", lambda: _FakeRepo(env))


class _FakeRepo:
    def __init__(self, env_exists):
        self._env = env_exists

    def __truediv__(self, other):
        class _P:
            def __init__(self, exists):
                self._exists = exists

            def exists(self_inner):
                return self_inner._exists
        return _P(self._env if other == ".env" else False)


def test_all_green_exits_zero(monkeypatch):
    _patch(monkeypatch)
    result = runner.invoke(_app(), [])
    assert result.exit_code == 0
    assert "All checks passed" in result.stdout


def test_wedged_daemon_is_blocking(monkeypatch):
    _patch(monkeypatch, daemon=(False, "daemon did not respond (likely wedged)"))
    result = runner.invoke(_app(), [])
    assert result.exit_code == 1
    assert "Blocking problems" in result.stdout


def test_port_conflict_is_warning_only(monkeypatch):
    checks = [
        _cr("Docker", True, "26.1.0", fatal=True),
        _cr("Port 3000", False, "IN USE (Grafana)"),
    ]
    _patch(monkeypatch, checks=checks)
    result = runner.invoke(_app(), [])
    assert result.exit_code == 2  # warnings-only, not blocking
    assert "Ready with warnings" in result.stdout


def test_invalid_compose_is_blocking(monkeypatch):
    _patch(monkeypatch, compose=(False, "invalid interpolation: ${FOO}"))
    result = runner.invoke(_app(), [])
    assert result.exit_code == 1
    assert "compose config is invalid" in result.stdout


def test_missing_env_is_warning(monkeypatch):
    _patch(monkeypatch, env=False)
    result = runner.invoke(_app(), [])
    assert result.exit_code == 2
    assert "No .env file" in result.stdout
