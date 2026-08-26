"""Unit tests for the Tryn operator CLI's configuration + LLM plumbing.

These exercise the pure logic behind ``tryn start`` / ``tryn config`` /
``tryn resetpassword`` — secret generation, ``.env`` persistence,
``~/.tryn/config.yml`` roundtripping, LLM provider mapping, and LiteLLM
config codegen. No Docker, no network, no TTY required.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def tmp_env(tmp_path, monkeypatch):
    """Point the CLI at a throwaway repo + home directory."""
    repo = tmp_path / "repo"
    repo.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    (repo / ".env.example").write_text(
        'PLATFORM_NAME="X"\n'
        "POSTGRES_PASSWORD=CHANGE_ME_STRONG_PASSWORD\n"
        "REDIS_PASSWORD=CHANGE_ME_STRONG_PASSWORD\n"
        "ELASTIC_PASSWORD=CHANGE_ME_STRONG_PASSWORD\n"
        "KIBANA_ELASTICSEARCH_PASSWORD=CHANGE_ME_STRONG_PASSWORD\n"
        "KEYCLOAK_ADMIN_PASSWORD=CHANGE_ME_STRONG_PASSWORD\n"
        "GRAFANA_ADMIN_PASSWORD=CHANGE_ME_STRONG_PASSWORD\n"
        "LITELLM_MASTER_KEY=CHANGE_ME_STRONG_KEY\n"
        "WEBHOOK_SECRET=CHANGE_ME_STRONG_SECRET\n"
        "TRYN_APPROVAL_SECRET=\n"
        "GROQ_API_KEY=\n"
        "SLACK_WEBHOOK_URL=\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Windows

    from cli.utils import docker as docker_utils

    monkeypatch.setattr(docker_utils, "repo_root", lambda: repo)
    return repo, home


# --------------------------------------------------------------------------- #
# Secrets + .env
# --------------------------------------------------------------------------- #
def test_secrets_generated_strong(tmp_env):
    from cli.utils import tryn_config as cfg

    generated = cfg.ensure_strong_secrets()
    # Every dev-default secret was replaced.
    assert "POSTGRES_PASSWORD" in generated
    assert "LITELLM_MASTER_KEY" in generated
    assert "TRYN_APPROVAL_SECRET" in generated

    env = cfg.read_env()
    assert env["POSTGRES_PASSWORD"].startswith("tryn-")
    assert "CHANGE_ME" not in env["POSTGRES_PASSWORD"]
    assert len(env["LITELLM_MASTER_KEY"]) == 64  # hex(32)
    assert len(env["WEBHOOK_SECRET"]) == 64


def test_secret_generation_is_idempotent(tmp_env):
    from cli.utils import tryn_config as cfg

    cfg.ensure_strong_secrets()
    first = cfg.read_env()["POSTGRES_PASSWORD"]
    # A second run must not rotate already-strong secrets.
    assert cfg.ensure_strong_secrets() == {}
    assert cfg.read_env()["POSTGRES_PASSWORD"] == first


def test_set_env_updates_in_place_and_appends(tmp_env):
    from cli.utils import tryn_config as cfg

    cfg.set_env({"GROQ_API_KEY": "sk-abc", "NEW_KEY": "v"})
    env = cfg.read_env()
    assert env["GROQ_API_KEY"] == "sk-abc"
    assert env["NEW_KEY"] == "v"
    # Existing unrelated keys survive.
    assert "POSTGRES_PASSWORD" in env


# --------------------------------------------------------------------------- #
# config.yml + creds
# --------------------------------------------------------------------------- #
def test_config_yaml_roundtrip(tmp_env):
    from cli.utils import tryn_config as cfg

    assert cfg.is_configured() is False
    cfg.save_config({"admin": {"email": "a@b.com"}, "configured": True})
    assert cfg.is_configured() is True
    assert cfg.load_config()["admin"]["email"] == "a@b.com"


def test_write_init_creds(tmp_env):
    from cli.utils import tryn_config as cfg

    path = cfg.write_init_creds("a@b.com", [("Grafana", "tryn-xyz")])
    assert path.exists()
    body = path.read_text()
    assert "a@b.com" in body and "tryn-xyz" in body


# --------------------------------------------------------------------------- #
# LLM provider mapping + codegen
# --------------------------------------------------------------------------- #
def test_full_model_name_groq_keeps_routing_prefix(tmp_env):
    from cli.utils import llm

    g = llm.provider_by_key("groq")
    # Groq's default already contains a slash but still needs the groq/ prefix.
    assert llm.full_model_name(g, "openai/gpt-oss-120b") == "groq/openai/gpt-oss-120b"
    assert llm.full_model_name(g, "groq/openai/gpt-oss-120b") == "groq/openai/gpt-oss-120b"
    assert llm.raw_model_name(g, "groq/openai/gpt-oss-120b") == "openai/gpt-oss-120b"

    o = llm.provider_by_key("openai")
    assert llm.full_model_name(o, "gpt-4o-mini") == "openai/gpt-4o-mini"


def test_provider_registry_integrity(tmp_env):
    from cli.utils import llm

    assert {p.key for p in llm.PROVIDERS} == {
        "openai", "groq", "together", "mistral", "cohere", "custom"
    }
    assert llm.provider_by_label("Groq").env_key == "GROQ_API_KEY"
    assert llm.provider_by_label("Custom (OpenAI-compatible endpoint)").needs_base_url


def test_litellm_config_codegen(tmp_env):
    from cli.utils import llm

    g = llm.provider_by_key("groq")
    llm.write_litellm_config(g, g.default_model)
    txt = llm.litellm_config_path().read_text()
    assert "model: groq/openai/gpt-oss-120b" in txt
    assert "os.environ/GROQ_API_KEY" in txt
    assert "tryn-default" in txt and "tryn-fast" in txt

    custom = llm.provider_by_key("custom")
    llm.write_litellm_config(custom, "my-model", base_url="https://llm.internal/v1")
    txt = llm.litellm_config_path().read_text()
    assert "model: openai/my-model" in txt
    assert "api_base: https://llm.internal/v1" in txt

    llm.write_litellm_config(llm.OLLAMA, "llama3.2:3b", base_url="http://ollama:11434")
    txt = llm.litellm_config_path().read_text()
    assert "model: ollama/llama3.2:3b" in txt
    assert "api_base: http://ollama:11434" in txt


# --------------------------------------------------------------------------- #
# Command tree
# --------------------------------------------------------------------------- #
def test_all_commands_registered(tmp_env):
    from cli import tryn

    names = {c.name for c in tryn.app.registered_commands}
    assert names == {
        "install", "start", "stop", "restart", "status", "logs",
        "config", "update", "backup", "restore", "reset", "resetpassword",
        "doctor",
    }
