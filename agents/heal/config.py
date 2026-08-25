"""
Tryn-Heal service configuration.

All values come from environment variables. Defaults match the docker-compose
service hostnames so the service runs with zero env vars in dev.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # Postgres (shared with Gate)
    pg_host: str = os.environ.get("PG_HOST", "postgres")
    pg_port: int = int(os.environ.get("PG_PORT", "5432"))
    pg_user: str = os.environ.get("PG_USER", "tryn")
    pg_password: str = os.environ.get("PG_PASSWORD", "tryn_dev_password_change_me")
    pg_db: str = os.environ.get("PG_DB", "tryndb")

    # Redis (shared)
    redis_host: str = os.environ.get("REDIS_HOST", "redis")
    redis_port: int = int(os.environ.get("REDIS_PORT", "6379"))

    # Qdrant (shared)
    qdrant_host: str = os.environ.get("QDRANT_HOST", "qdrant")
    qdrant_port: int = int(os.environ.get("QDRANT_PORT", "6333"))

    # Elasticsearch — used for both RCA log queries and the observer's
    # OTel-span ingestion. Doc §17.
    elasticsearch_url: str = os.environ.get("ELASTICSEARCH_URL", "https://elasticsearch:9200")
    elasticsearch_username: str = os.environ.get("ELASTICSEARCH_USERNAME", "elastic")
    elasticsearch_password: str = os.environ.get(
        "ELASTICSEARCH_PASSWORD",
        os.environ.get("ELASTIC_PASSWORD", "tryn_dev_es_password_change_me"),
    )
    # In dev the cert is self-signed; production swaps in the internal CA
    # via CA_BUNDLE and flips this to "true".
    elasticsearch_verify_certs: bool = os.environ.get("ELASTICSEARCH_VERIFY_CERTS", "true").lower() == "true"
    elasticsearch_logs_index: str = os.environ.get("ELASTICSEARCH_LOGS_INDEX", "tryn-pipeline-events")
    elasticsearch_traces_index: str = os.environ.get("ELASTICSEARCH_TRACES_INDEX", "tryn-otel-spans")

    # Redpanda topics (per doc §6.2)
    redpanda_broker: str = os.environ.get("REDPANDA_BROKER", "redpanda:9092")
    redpanda_topic_failures: str = os.environ.get("REDPANDA_TOPIC_FAILURES", "tryn.pipeline.failures")
    redpanda_topic_resolutions: str = os.environ.get("REDPANDA_TOPIC_RESOLUTIONS", "tryn.heal.resolutions")
    redpanda_topic_degraded: str = os.environ.get("REDPANDA_TOPIC_DEGRADED", "tryn.heal.degraded")
    redpanda_topic_causal: str = os.environ.get("REDPANDA_TOPIC_CAUSAL", "tryn.causal.signals")
    redpanda_topic_flags: str = os.environ.get("REDPANDA_TOPIC_FLAGS", "tryn.gate.flags")
    redpanda_topic_decisions: str = os.environ.get("REDPANDA_TOPIC_DECISIONS", "tryn.gate.decisions")

    # Causal fabric tunables
    signal_default_ttl_seconds: int = int(os.environ.get("SIGNAL_DEFAULT_TTL_SECONDS", "900"))
    elevated_scrutiny_interval_seconds: int = int(os.environ.get("ELEVATED_SCRUTINY_INTERVAL_SECONDS", "5"))

    # LiteLLM (shared with Gate, for RCA reasoning prompts)
    litellm_url: str = os.environ.get("LITELLM_URL", "http://litellm:4000")
    litellm_model: str = os.environ.get("LITELLM_MODEL", "tryn-default")
    litellm_api_key: str = os.environ.get("LITELLM_MASTER_KEY", "sk-tryn-litellm-dev")
    # Phase 6 — which backing model provider LiteLLM is configured to use.
    # Set by docker-compose: "groq" in dev, "ollama" in offline mode.
    litellm_provider: str = os.environ.get("LITELLM_PROVIDER", "groq")

    # Vault (shared) — accept VAULT_ADDR (Vault's own convention, set by
    # compose) and fall back to the legacy VAULT_URL, then the dev default.
    vault_url: str = os.environ.get("VAULT_ADDR", os.environ.get("VAULT_URL", "http://vault:8200"))
    vault_token: str = os.environ.get("VAULT_TOKEN", "tryn-dev-root-token")

    # OTel
    otel_endpoint: str = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317")
    otel_service_name: str = os.environ.get("OTEL_SERVICE_NAME", "tryn-heal")

    # Embedding (shared encoder)
    embedding_dim: int = int(os.environ.get("EMBEDDING_DIM", "1024"))
    embedding_model_path: str = os.environ.get("EMBEDDING_MODEL_PATH", "/app/models/hf-bge-m3")

    # Graph / observer tuning (per doc §17)
    observer_interval_seconds: int = int(os.environ.get("OBSERVER_INTERVAL_SECONDS", "30"))
    observer_lookback_seconds: int = int(os.environ.get("OBSERVER_LOOKBACK_SECONDS", "35"))
    observer_stale_after_seconds: int = int(os.environ.get("OBSERVER_STALE_AFTER_SECONDS", "300"))
    observer_snapshot_interval_seconds: int = int(os.environ.get("OBSERVER_SNAPSHOT_INTERVAL_SECONDS", "600"))
    graph_cache_ttl_seconds: int = int(os.environ.get("GRAPH_CACHE_TTL_SECONDS", "120"))
    blast_radius_max_hops: int = int(os.environ.get("BLAST_RADIUS_MAX_HOPS", "3"))
    rca_log_window_seconds: int = int(os.environ.get("RCA_LOG_WINDOW_SECONDS", "300"))
    fix_health_timeout_seconds: int = int(os.environ.get("FIX_HEALTH_TIMEOUT_SECONDS", "30"))
    fix_max_candidates: int = int(os.environ.get("FIX_MAX_CANDIDATES", "3"))


SETTINGS = Settings()


# Dev-default sentinels that must never survive into production. Keep in sync
# with the defaults above.
_DEV_SECRET_DEFAULTS: dict[str, str] = {
    "pg_password": "tryn_dev_password_change_me",
    "vault_token": "tryn-dev-root-token",
    "litellm_api_key": "sk-tryn-litellm-dev",
    "elasticsearch_password": "tryn_dev_es_password_change_me",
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
