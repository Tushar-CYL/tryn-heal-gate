"""Regression tests for `tryn start` failure-diagnosis helpers."""

from __future__ import annotations

from cli.commands import start
from cli.utils import docker as docker_utils


class _FakeProc:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def test_dump_unhealthy_logs_survives_bracketed_log_text(monkeypatch):
    """Raw container logs contain '[...]' (cert paths, arrays) that Rich would
    treat as markup and crash on. The dumper must print them verbatim."""
    monkeypatch.setattr(
        docker_utils, "health_of",
        lambda svc: "starting" if svc == "elasticsearch" else "healthy",
    )
    # A line that previously triggered MarkupError: an unmatched closing tag.
    bad = "ES error [/usr/share/elasticsearch/config/certs/elasticsearch.key] not found"
    monkeypatch.setattr(docker_utils, "run_compose", lambda *a, **k: _FakeProc(stdout=bad))

    # Must not raise — this is the whole point of the fix.
    start._dump_unhealthy_logs(tail=10)


def test_dump_unhealthy_logs_noop_when_all_healthy(monkeypatch):
    monkeypatch.setattr(docker_utils, "health_of", lambda svc: "healthy")
    calls = {"n": 0}
    monkeypatch.setattr(docker_utils, "run_compose", lambda *a, **k: calls.__setitem__("n", calls["n"] + 1))
    start._dump_unhealthy_logs()
    assert calls["n"] == 0  # nothing unhealthy -> no log calls
