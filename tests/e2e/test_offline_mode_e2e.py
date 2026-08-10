"""
End-to-end tests for offline mode (spec §23.5).

These tests only run if the compose stack was started with the
``docker-compose.offline.yml`` overlay. The presence of the
``tryn-ollama`` container is the signal that we're in offline mode.
"""

from __future__ import annotations

import os
import socket
import subprocess

import pytest

from tests.e2e.conftest import GATE, HEAL


OLLAMA_HOST = "127.0.0.1"
OLLAMA_PORT = 11434


def _container_running(name: str) -> bool:
    try:
        out = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Status}}", name],
            text=True,
        ).strip()
        return out == "running"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def _ollama_reachable() -> bool:
    try:
        with socket.create_connection((OLLAMA_HOST, OLLAMA_PORT), timeout=2.0):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _container_running("tryn-ollama") or not _ollama_reachable(),
    reason="offline mode not active — start stack with -f docker-compose.offline.yml",
)


def test_offline_mode_litellm_routes_to_ollama():
    """`/gate/health` and `/heal/health` both report ``litellm.provider=ollama``."""
    import httpx

    for name, url in (("gate", f"{GATE}/gate/health"), ("heal", f"{HEAL}/heal/health")):
        body = httpx.get(url, timeout=5.0).json()
        provider = body.get("checks", {}).get("litellm", {}).get("provider")
        assert provider == "ollama", f"{name} provider={provider!r}, expected ollama"


def test_offline_mode_ollama_responds_directly():
    """A direct call to the local Ollama server returns a generation."""
    import httpx

    r = httpx.post(
        f"http://{OLLAMA_HOST}:{OLLAMA_PORT}/api/generate",
        json={"model": "llama3.2:3b", "prompt": "test", "stream": False},
        timeout=30.0,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "response" in body


def test_offline_mode_no_outbound_traffic():
    """Best-effort: check that all outbound 443 traffic is dropped.

    Skipped by default — the test runner doesn't have permission to
    flip iptables. Set TRYN_OFFLINE_PROOF=1 to actually run it.
    """
    if not os.environ.get("TRYN_OFFLINE_PROOF"):
        pytest.skip("set TRYN_OFFLINE_PROOF=1 to actually drop outbound traffic")

    if os.name == "nt":
        # Windows — we can't easily script a firewall rule.
        pytest.skip("firewall-rule test only runs on Linux/macOS")

    # Linux iptables-based test.
    import shutil

    if shutil.which("iptables") is None:
        pytest.skip("iptables not available")

    subprocess.run(
        ["sudo", "iptables", "-A", "OUTPUT", "-p", "tcp", "--dport", "443", "-j", "DROP"],
        check=False,
    )
    try:
        import httpx

        r = httpx.get("https://huggingface.co", timeout=3.0)
        assert r.status_code == 0  # connection should have failed
    finally:
        subprocess.run(
            ["sudo", "iptables", "-D", "OUTPUT", "-p", "tcp", "--dport", "443", "-j", "DROP"],
            check=False,
        )
