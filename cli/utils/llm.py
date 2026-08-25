"""LLM provider registry, live connection test, and LiteLLM config codegen.

The setup wizard collects a provider + model + API key. This module:

  * maps the friendly provider choice to LiteLLM's ``<prefix>/<model>``
    syntax, the ``.env`` key the API key lives under, and the provider's
    OpenAI-compatible base URL used for the pre-flight connection test;
  * runs a real ``/chat/completions`` ping so the operator gets the
    "✓ Connection successful · response time 310ms" feedback the spec shows;
  * regenerates ``infra/configs/litellm/config.yaml`` so the running stack
    actually routes to the chosen provider/model (not just Groq).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from cli.utils import docker as docker_utils


@dataclass
class Provider:
    key: str            # internal id stored in config.yml
    label: str          # shown in the menu
    litellm_prefix: str  # LiteLLM model prefix, e.g. "groq"
    env_key: str        # .env var holding the API key
    base_url: str       # OpenAI-compatible endpoint for the connection test
    default_model: str  # default model name (without prefix)
    needs_base_url: bool = False  # Custom / OpenAI-compatible endpoints


# Ordered to match the spec's numbered menu.
PROVIDERS: list[Provider] = [
    Provider("openai", "OpenAI", "openai", "OPENAI_API_KEY",
             "https://api.openai.com/v1", "gpt-4o-mini"),
    # Groq's llama-3.3-70b was decommissioned; gpt-oss-120b is the validated
    # working default on the current Groq lineup. The operator can override.
    Provider("groq", "Groq", "groq", "GROQ_API_KEY",
             "https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    Provider("together", "Together AI", "together_ai", "TOGETHERAI_API_KEY",
             "https://api.together.xyz/v1", "meta-llama/Llama-3.3-70B-Instruct-Turbo"),
    Provider("mistral", "Mistral AI", "mistral", "MISTRAL_API_KEY",
             "https://api.mistral.ai/v1", "mistral-large-latest"),
    Provider("cohere", "Cohere", "cohere", "COHERE_API_KEY",
             "https://api.cohere.ai/compatibility/v1", "command-r-plus"),
    Provider("custom", "Custom (OpenAI-compatible endpoint)", "openai", "OPENAI_API_KEY",
             "", "gpt-4o-mini", needs_base_url=True),
]

# Offline (Ollama) is handled separately — no API key, local base URL.
OLLAMA = Provider("ollama", "Ollama (offline)", "ollama", "",
                  "http://localhost:11434", "llama3.2:3b")


def provider_by_label(label: str) -> Provider:
    for p in PROVIDERS:
        if p.label == label:
            return p
    raise KeyError(label)


def provider_by_key(key: str) -> Provider:
    for p in [*PROVIDERS, OLLAMA]:
        if p.key == key:
            return p
    raise KeyError(key)


def full_model_name(provider: Provider, model: str) -> str:
    """LiteLLM ``<prefix>/<model>`` name for routing.

    The prefix is prepended unless the model already carries it. Note the
    prefix is NOT implied by any ``/`` in the model — e.g. Groq's
    ``openai/gpt-oss-120b`` still needs the ``groq/`` prefix to route
    through Groq (→ ``groq/openai/gpt-oss-120b``).
    """
    prefix = provider.litellm_prefix + "/"
    return model if model.startswith(prefix) else f"{provider.litellm_prefix}/{model}"


def raw_model_name(provider: Provider, model: str) -> str:
    """Bare model id the provider's own API expects (LiteLLM prefix stripped)."""
    prefix = provider.litellm_prefix + "/"
    return model[len(prefix):] if model.startswith(prefix) else model


def test_connection(
    provider: Provider, api_key: str, model: str, base_url: Optional[str] = None
) -> tuple[bool, str]:
    """Ping the provider's ``/chat/completions`` with a 1-token request.

    Returns ``(ok, detail)``. Best-effort: any transport/HTTP error yields
    ``ok=False`` with a short reason so the caller can warn-and-continue
    rather than hard-fail (the client's key may be region-locked, etc.).
    """
    import httpx

    base = (base_url or provider.base_url).rstrip("/")
    if not base:
        return False, "no base URL configured"

    # Ollama isn't OpenAI-compatible on this path; just check it's reachable.
    if provider.key == "ollama":
        try:
            r = httpx.get(base.replace("/v1", "") + "/api/tags", timeout=5.0)
            return (r.status_code == 200, f"HTTP {r.status_code}")
        except httpx.HTTPError as exc:
            return False, f"{exc!r}"

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    # LiteLLM prefixes are for LiteLLM; the raw provider API wants the bare
    # model name. Strip a leading "<prefix>/" if the operator typed one.
    raw_model = raw_model_name(provider, model)
    payload = {
        "model": raw_model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "temperature": 0,
    }
    start = time.time()
    try:
        r = httpx.post(f"{base}/chat/completions", json=payload, headers=headers, timeout=20.0)
    except httpx.HTTPError as exc:
        return False, f"{exc!r}"
    elapsed_ms = int((time.time() - start) * 1000)
    if r.status_code == 200:
        return True, f"response time {elapsed_ms}ms"
    # Surface the provider's error message compactly.
    reason = ""
    try:
        reason = r.json().get("error", {}).get("message", "")[:120]
    except Exception:  # noqa: BLE001
        reason = r.text[:120]
    return False, f"HTTP {r.status_code} {reason}".strip()


def litellm_config_path() -> object:
    return docker_utils.repo_root() / "infra" / "configs" / "litellm" / "config.yaml"


def write_litellm_config(
    provider: Provider, model: str, base_url: Optional[str] = None
) -> None:
    """Regenerate ``infra/configs/litellm/config.yaml`` for the chosen provider.

    Both ``tryn-default`` and ``tryn-fast`` point at the selected model. The
    API key is referenced via ``os.environ/<env_key>`` so the secret stays in
    ``.env`` and is injected at container runtime — never written to disk here.
    """
    full_model = full_model_name(provider, model)

    api_key_line = ""
    if provider.env_key:
        api_key_line = f"\n      api_key: os.environ/{provider.env_key}"

    api_base_line = ""
    if provider.needs_base_url and base_url:
        api_base_line = f"\n      api_base: {base_url.rstrip('/')}"
    elif provider.key == "ollama":
        api_base_line = f"\n      api_base: {(base_url or 'http://ollama:11434').rstrip('/')}"

    def _block(name: str) -> str:
        return (
            f"  - model_name: {name}\n"
            f"    litellm_params:\n"
            f"      model: {full_model}{api_key_line}{api_base_line}"
        )

    content = (
        "# LiteLLM routing config — generated by `tryn start` / `tryn config`.\n"
        f"# Provider: {provider.label} · Model: {full_model}\n"
        "# Edit via `tryn config` rather than by hand (re-runs the wizard).\n\n"
        "model_list:\n"
        f"{_block('tryn-default')}\n\n"
        f"{_block('tryn-fast')}\n\n"
        "general_settings:\n"
        "  master_key: os.environ/LITELLM_MASTER_KEY\n"
        "  telemetry: false\n\n"
        "litellm_settings:\n"
        "  drop_params: true\n"
        "  set_verbose: false\n"
        "  request_timeout: 60\n"
    )
    path = litellm_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
