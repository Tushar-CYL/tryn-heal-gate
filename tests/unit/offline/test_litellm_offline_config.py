"""
Unit tests for Phase 6 — the offline LiteLLM config routes the
``tryn-default`` model to Ollama (not Groq).
"""

from __future__ import annotations

from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[3]
OFFLINE_CONFIG = REPO_ROOT / "infra" / "configs" / "litellm" / "config.offline.yaml"
DEV_CONFIG = REPO_ROOT / "infra" / "configs" / "litellm" / "config.yaml"


def test_offline_config_exists():
    """The offline config must exist on disk."""
    assert OFFLINE_CONFIG.exists(), f"missing {OFFLINE_CONFIG}"


def test_offline_config_routes_to_ollama():
    """config.offline.yaml must point tryn-default at ollama/llama3.2."""
    data = yaml.safe_load(OFFLINE_CONFIG.read_text())
    models = data.get("model_list", [])
    default = next((m for m in models if m.get("model_name") == "tryn-default"), None)
    assert default is not None, "tryn-default missing from offline config"
    litellm_params = default.get("litellm_params", {})
    model = litellm_params.get("model", "")
    assert model.startswith("ollama/"), (
        f"tryn-default should be ollama/*, got {model!r}"
    )


def test_offline_config_targets_tryn_ollama_endpoint():
    """api_base must point at the tryn-ollama compose service."""
    data = yaml.safe_load(OFFLINE_CONFIG.read_text())
    default = next(
        m for m in data["model_list"] if m.get("model_name") == "tryn-default"
    )
    api_base = default["litellm_params"].get("api_base", "")
    assert "tryn-ollama" in api_base, (
        f"api_base should reference tryn-ollama, got {api_base!r}"
    )
    assert ":11434" in api_base, (
        f"api_base should use Ollama port 11434, got {api_base!r}"
    )


def test_offline_config_does_not_reference_groq():
    """Groq is online-only — comment lines aside, the offline config must not reference it."""
    text = OFFLINE_CONFIG.read_text()
    # Comments may mention Groq (we want to keep the docs clear), but no
    # active YAML key or value should reference it.
    non_comment_lines = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )
    assert "groq" not in non_comment_lines.lower(), (
        "offline config still references Groq in a non-comment line"
    )


def test_dev_config_routes_to_groq():
    """Sanity-check: the dev config still points at Groq (online)."""
    if not DEV_CONFIG.exists():
        # Dev config is optional in tests — only verify if present.
        return
    data = yaml.safe_load(DEV_CONFIG.read_text())
    models = data.get("model_list", [])
    default = next((m for m in models if m.get("model_name") == "tryn-default"), None)
    if default is not None:
        model = default.get("litellm_params", {}).get("model", "")
        assert model.startswith("groq/"), (
            f"dev config tryn-default should be groq/*, got {model!r}"
        )


def test_offline_config_has_timeout_for_slow_local_models():
    """Ollama on CPU is much slower than Groq — the config must allow long timeouts."""
    text = OFFLINE_CONFIG.read_text()
    # Either router_settings.timeout or litellm_settings.request_timeout.
    assert "timeout" in text, "offline config must configure a request timeout"