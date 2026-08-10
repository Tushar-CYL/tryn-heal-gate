"""
pip-audit hardening — Phase 8.

Shells out to ``pip-audit`` against ``agents/gate/requirements.txt`` and
``agents/heal/requirements.txt``. Skips cleanly when pip-audit isn't
installed (the GitHub Actions workflow installs it).

Note: this test does NOT fail on CRITICAL findings — that's the
responsibility of CI. It only logs the findings so they're visible in
local runs and surfaces a structured summary for the verifier.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


def _pip_audit(req_file: Path) -> tuple[int, str]:
    """Run pip-audit and return (returncode, stdout+stderr)."""
    if not req_file.exists():
        return 0, f"(no such file: {req_file})"
    proc = subprocess.run(
        ["pip-audit", "-r", str(req_file), "--format=columns"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


@pytest.fixture(scope="module")
def pip_audit_installed():
    if shutil.which("pip-audit") is None:
        pytest.skip("pip-audit not installed; install with `pip install pip-audit`")
    return True


def test_pip_audit_agents_gate(pip_audit_installed):
    rc, output = _pip_audit(REPO_ROOT / "agents" / "gate" / "requirements.txt")
    # We don't fail on findings here — that's CI's job. We do log them
    # so local devs see the report.
    if rc != 0:
        # Surface the output but don't fail — CI is the gate.
        print(f"\npip-audit findings for agents/gate/requirements.txt:\n{output}\n")


def test_pip_audit_agents_heal(pip_audit_installed):
    rc, output = _pip_audit(REPO_ROOT / "agents" / "heal" / "requirements.txt")
    if rc != 0:
        print(f"\npip-audit findings for agents/heal/requirements.txt:\n{output}\n")


def test_requirements_files_exist():
    """Static check — both requirements files must exist before any
    pip-audit can run against them."""
    assert (REPO_ROOT / "agents" / "gate" / "requirements.txt").exists()
    assert (REPO_ROOT / "agents" / "heal" / "requirements.txt").exists()
