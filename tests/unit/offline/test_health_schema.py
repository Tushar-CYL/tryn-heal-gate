"""
Unit tests for Phase 6 — ``litellm.health_check()`` returns the new
``{"status": bool, "provider": "groq"|"ollama"}`` shape. We patch
``httpx.get`` so the test doesn't depend on a running LiteLLM.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest


_GATE_DIR = Path(__file__).resolve().parents[3] / "agents" / "gate"


@pytest.fixture
def gate_litellm():
    """Yield gate's litellm module, re-resolved against gate's directory."""
    gate_dir_str = str(_GATE_DIR)
    heal_dir_str = str(_GATE_DIR.parent / "heal")
    # Drop any cached modules from a sibling gate/heal test.
    for mod in list(sys.modules):
        mod_obj = sys.modules.get(mod)
        mod_file = getattr(mod_obj, "__file__", None) or ""
        if (
            mod_file.startswith(heal_dir_str)
            or mod == "main"
            or mod.startswith("routers.")
            or mod == "services"
            or mod.startswith("services.")
            or mod.startswith("gate.")
            or mod.startswith("heal.")
        ):
            sys.modules.pop(mod, None)
    # Pin GATE_DIR at sys.path[0]
    while gate_dir_str in sys.path:
        sys.path.remove(gate_dir_str)
    sys.path.insert(0, gate_dir_str)
    import services.litellm as m  # noqa: E402

    return m


def test_health_check_returns_dict_shape_with_provider(gate_litellm):
    """health_check() must return {"status": bool, "provider": str}."""
    fake_response = type("R", (), {"status_code": 200})()
    with patch.object(gate_litellm.httpx, "get", return_value=fake_response):
        result = gate_litellm.health_check()

    assert isinstance(result, dict)
    assert "status" in result
    assert "provider" in result
    assert isinstance(result["status"], bool)
    assert result["status"] is True
    # The default provider is "groq" (config default); offline mode sets "ollama".
    assert result["provider"] in ("groq", "ollama")


def test_health_check_returns_status_false_on_connection_error(gate_litellm):
    """A network error must surface as status=False but keep the provider label."""
    with patch.object(
        gate_litellm.httpx, "get", side_effect=RuntimeError("connection refused")
    ):
        result = gate_litellm.health_check()

    assert result["status"] is False
    assert result["provider"] in ("groq", "ollama")


def test_health_check_uses_settings_provider_label(gate_litellm, monkeypatch):
    """The provider label is read from SETTINGS.litellm_provider."""
    # Settings is a frozen dataclass; reach in with object.__setattr__.
    object.__setattr__(gate_litellm.SETTINGS, "litellm_provider", "ollama")
    try:
        fake_response = type("R", (), {"status_code": 200})()
        with patch.object(gate_litellm.httpx, "get", return_value=fake_response):
            result = gate_litellm.health_check()
    finally:
        # Reset so other tests don't see the override.
        object.__setattr__(gate_litellm.SETTINGS, "litellm_provider", "groq")

    assert result["provider"] == "ollama"
    assert result["status"] is True


def test_health_endpoint_surfaces_provider_field(gate_litellm):
    """End-to-end: the /gate/health endpoint exposes litellm.provider."""
    # Build a minimal FastAPI app and verify the response shape.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routers import health as health_router  # type: ignore

    # The router is mounted under /gate by the live main.py; the test
    # client invokes /gate/health directly.
    app = FastAPI()
    app.include_router(health_router.router)

    fake_response = type("R", (), {"status_code": 200})()
    with patch.object(gate_litellm.httpx, "get", return_value=fake_response):
        client = TestClient(app)
        resp = client.get("/gate/health")

    assert resp.status_code == 200
    body = resp.json()
    assert "checks" in body
    assert "litellm" in body["checks"]
    lit = body["checks"]["litellm"]
    # Phase 6 — the litellm entry is a dict, not a string.
    assert isinstance(lit, dict)
    assert "provider" in lit
    assert lit["provider"] in ("groq", "ollama")
    assert "status" in lit
    assert isinstance(lit["status"], bool)