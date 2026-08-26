"""Unit tests for the install-reliability hardening.

Covers the pull-retry-with-backoff and the compose-config validation gate that
were added so a fresh client install fails loudly-and-early (bad .env) or
recovers from a transient registry blip instead of dying on the first pull.
"""

from __future__ import annotations

import pytest
import typer

from cli.commands import install


class _FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_pull_retries_then_succeeds(monkeypatch):
    """A first failing pull is retried; a subsequent success stops the loop."""
    outcomes = [_FakeProc(returncode=1), _FakeProc(returncode=0)]
    calls = {"n": 0}

    def fake_run_compose(*args, **kwargs):
        calls["n"] += 1
        return outcomes[min(calls["n"] - 1, len(outcomes) - 1)]

    monkeypatch.setattr(install.docker_utils, "run_compose", fake_run_compose)
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)

    install._pull_images(offline=False)
    assert calls["n"] == 2  # failed once, retried, succeeded


def test_pull_gives_up_after_max_attempts(monkeypatch):
    calls = {"n": 0}

    def always_fail(*args, **kwargs):
        calls["n"] += 1
        return _FakeProc(returncode=1)

    monkeypatch.setattr(install.docker_utils, "run_compose", always_fail)
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)

    install._pull_images(offline=False)
    assert calls["n"] == install._PULL_ATTEMPTS  # bounded — doesn't loop forever


def test_validate_compose_aborts_on_invalid_config(monkeypatch):
    monkeypatch.setattr(
        install.docker_utils,
        "run_compose",
        lambda *a, **k: _FakeProc(returncode=1, stderr="invalid interpolation of ${MISSING}"),
    )
    with pytest.raises(typer.Exit) as exc:
        install._validate_compose(offline=False)
    assert exc.value.exit_code == 1


def test_validate_compose_passes_on_valid_config(monkeypatch):
    monkeypatch.setattr(
        install.docker_utils,
        "run_compose",
        lambda *a, **k: _FakeProc(returncode=0),
    )
    # Should not raise.
    install._validate_compose(offline=False)
