"""
Tryn-Gate service configuration.

All values come from environment variables. Defaults match the docker-compose
service hostnames so the service runs with zero env vars in dev.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # Postgres
    pg_host: str = os.environ.get("PG_HOST", "postgres")
    pg_port: int = int(os.environ.get("PG_PORT", "5432"))
    pg_user: str = os.environ.get("PG_USER", "tryn")
    pg_password: str = os.environ.get("PG_PASSWORD", "tryn_dev_password_change_me")
    pg_db: str = os.environ.get("PG_DB", "tryndb")

    # Redis
    redis_host: str = os.environ.get("REDIS_HOST", "redis")
    redis_port: int = int(os.environ.get("REDIS_PORT", "6379"))

    # Qdrant
    qdrant_host: str = os.environ.get("QDRANT_HOST", "qdrant")
    qdrant_port: int = int(os.environ.get("QDRANT_PORT", "6333"))

    # OPA
    opa_url: str = os.environ.get("OPA_URL", "http://opa:8181")
    opa_policy_path: str = os.environ.get("OPA_POLICY_PATH", "/v1/data/tryn/gate/decision")

    # Redpanda (per doc §6.2)
    redpanda_broker: str = os.environ.get("REDPANDA_BROKER", "redpanda:9092")
    redpanda_topic_decisions: str = os.environ.get("REDPANDA_TOPIC_DECISIONS", "tryn.gate.decisions")
    redpanda_topic_flags: str = os.environ.get("REDPANDA_TOPIC_FLAGS", "tryn.gate.flags")
    redpanda_topic_resolutions: str = os.environ.get("REDPANDA_TOPIC_RESOLUTIONS", "tryn.heal.resolutions")
    redpanda_topic_degraded: str = os.environ.get("REDPANDA_TOPIC_DEGRADED", "tryn.heal.degraded")
    redpanda_topic_causal: str = os.environ.get("REDPANDA_TOPIC_CAUSAL", "tryn.causal.signals")

    # Causal fabric tunables
    signal_default_ttl_seconds: int = int(os.environ.get("SIGNAL_DEFAULT_TTL_SECONDS", "900"))
    gate_threshold_uplift: float = float(os.environ.get("GATE_THRESHOLD_UPLIFT", "0.20"))

    # Vault — accept VAULT_ADDR (Vault's own convention, set by compose) and
    # fall back to the legacy VAULT_URL, then the dev default.
    vault_url: str = os.environ.get("VAULT_ADDR", os.environ.get("VAULT_URL", "http://vault:8200"))
    vault_token: str = os.environ.get("VAULT_TOKEN", "tryn-dev-root-token")

    # LiteLLM (OpenAI-compatible)
    litellm_url: str = os.environ.get("LITELLM_URL", "http://litellm:4000")
    litellm_model: str = os.environ.get("LITELLM_MODEL", "tryn-default")
    litellm_api_key: str = os.environ.get("LITELLM_MASTER_KEY", "sk-tryn-litellm-dev")
    # Phase 6 — which backing model provider LiteLLM is configured to use.
    # Set by docker-compose: "groq" in dev, "ollama" in offline mode.
    # Exposed via /gate/health so dashboards can label the runtime.
    litellm_provider: str = os.environ.get("LITELLM_PROVIDER", "groq")

    # OTel
    otel_endpoint: str = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317")
    otel_service_name: str = os.environ.get("OTEL_SERVICE_NAME", "tryn-gate")

    # Embedding
    embedding_dim: int = int(os.environ.get("EMBEDDING_DIM", "1024"))
    embedding_model_path: str = os.environ.get("EMBEDDING_MODEL_PATH", "/app/models/hf-bge-m3")

    # Approval defaults
    default_time_box_minutes: int = int(os.environ.get("DEFAULT_TIME_BOX_MINUTES", "60"))
    collusion_window_minutes: int = int(os.environ.get("COLLUSION_WINDOW_MINUTES", "10"))

    # Risk scoring thresholds (per doc §4.5)
    semantic_weight: float = float(os.environ.get("SEMANTIC_WEIGHT", "0.35"))
    drift_weight: float = float(os.environ.get("DRIFT_WEIGHT", "0.30"))
    collusion_weight: float = float(os.environ.get("COLLUSION_WEIGHT", "0.25"))
    sensitivity_weight: float = float(os.environ.get("SENSITIVITY_WEIGHT", "0.10"))
    low_threshold: float = float(os.environ.get("LOW_THRESHOLD", "0.35"))
    high_threshold: float = float(os.environ.get("HIGH_THRESHOLD", "0.65"))

    # Toggle the LiteLLM call (default: enabled when API key is set)
    llm_enabled: bool = os.environ.get("LLM_ENABLED", "true").lower() == "true"


SETTINGS = Settings()


# Dev-default sentinels that must never survive into production. Keep in sync
# with the defaults above.
_DEV_SECRET_DEFAULTS: dict[str, str] = {
    "pg_password": "tryn_dev_password_change_me",
    "vault_token": "tryn-dev-root-token",
    "litellm_api_key": "sk-tryn-litellm-dev",
}


def validate_production(settings: Settings = SETTINGS) -> None:
    """Fail fast if a production deploy is still running on dev secrets.

    Only enforced when TRYN_ENV=production, so dev/test runs with the baked
    defaults are unaffected. Called from the FastAPI startup event.
    """
    if os.environ.get("TRYN_ENV", "").lower() != "production":
        return
    leaked = [
        name
        for name, dev_value in _DEV_SECRET_DEFAULTS.items()
        if getattr(settings, name) == dev_value
    ]
    if leaked:
        raise RuntimeError(
            "TRYN_ENV=production but these secrets are still at their dev "
            f"defaults: {', '.join(sorted(leaked))}. Set them via .env / Vault "
            "before deploying."
        )