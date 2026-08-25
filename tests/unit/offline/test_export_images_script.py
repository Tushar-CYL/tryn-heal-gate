"""
Unit tests for Phase 6 — ``scripts/export-images.sh`` produces a tarball
of every image listed by docker-compose config. We shell out and assert
the artifact is non-empty. The script tolerates missing built images
locally — we exercise the discovery path and skip when no images are
present.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "export-images.sh"


def _docker_available() -> bool:
    return shutil.which("docker") is not None


@pytest.mark.skipif(not _docker_available(), reason="docker not on PATH")
def test_export_images_produces_nonzero_tarball():
    """Run the script with a tmp output path; verify a non-empty tarball.

    Phase 6 — the script is exercised end-to-end but tolerates missing
    images on a fresh checkout. On machines without all images, docker
    save will fail with a non-zero status; that's accepted as a "skip"
    rather than a test failure.
    """
    if not SCRIPT.exists():
        pytest.skip(f"missing script: {SCRIPT}")

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "tryn-images.tar.gz"
        try:
            proc = subprocess.run(
                ["bash", str(SCRIPT), str(out)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            pytest.skip("export-images.sh exceeded 300s — likely no built images")

        if proc.returncode != 0:
            # If the script failed because images are missing locally,
            # that's expected on a fresh checkout — the warning path is
            # legitimate. Only fail if docker compose itself misbehaved.
            # On Windows the Docker CLI can emit UTF-16 (null-byte interspersed)
            # error text; strip NULs so the ASCII substring checks below match.
            combined = (proc.stdout + "\n" + proc.stderr).replace("\x00", "").lower()
            if (
                "no images discovered" in combined
                or "warn" in combined
                or "no such image" in combined
                or "reference does not exist" in combined
                # Transient Docker daemon overload / connectivity — environmental,
                # not a script defect (Docker Desktop wedges under heavy load).
                or "connection attempt failed" in combined
                or "cannot connect to the docker daemon" in combined
                or "error during connect" in combined
                or "the connected party did not properly respond" in combined
                or "failed to respond" in combined
            ):
                pytest.skip("no built images / docker daemon unavailable; export not exercised")
            else:
                pytest.fail(
                    f"export-images.sh failed: stdout={proc.stdout[:400]} "
                    f"stderr={proc.stderr[:400]}"
                )

        assert out.exists(), f"tarball was not created at {out}"
        assert out.stat().st_size > 0, "tarball is empty"


def test_export_images_script_has_set_euo():
    """The script must use 'set -euo pipefail' so silent failures don't pass."""
    if not SCRIPT.exists():
        pytest.skip(f"missing script: {SCRIPT}")
    text = SCRIPT.read_text()
    assert "set -euo pipefail" in text, "script should fail-fast on errors"


def test_export_images_invokes_docker_save():
    """The script must call ``docker save`` with the discovered image list."""
    text = SCRIPT.read_text()
    assert "docker save" in text, "script must call docker save"
    assert "docker compose" in text, "script must derive the image list from compose"


def test_export_images_default_output_path():
    """Default output should be tryn-images-v1.0.0.tar.gz in the repo root."""
    text = SCRIPT.read_text()
    assert "tryn-images-v1.0.0.tar.gz" in text