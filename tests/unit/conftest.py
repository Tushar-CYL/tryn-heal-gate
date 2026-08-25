"""
Top-level conftest for ``tests/unit/``.

Historically this file swapped ``sys.path``/``sys.modules`` per collected
module to work around Gate and Heal both using **bare-name** imports
(``from config import ...``, ``from services import ...``) whose top-level
module names collided in one process. That workaround is gone: the agents now
use **package-qualified** imports (``from gate.config import ...`` /
``from heal.config import ...``), so the two packages never collide and the
full ``pytest tests/unit`` run is deterministic without any path surgery.

All this conftest still does is force host-loopback endpoints BEFORE any test
module imports an agent, because ``agents/gate/config.py`` and
``agents/heal/config.py`` build frozen ``Settings`` dataclasses at import time
— if these aren't set early, the docker-internal hostnames get baked in.
"""

from __future__ import annotations

import os

# Host environment overrides — MUST run before any test module imports an
# agent (Settings is frozen at import time). IPv4 loopback also sidesteps the
# documented localhost/::1 hang on Docker Desktop for Windows.
HOST_ENV = {
    "PG_HOST": "127.0.0.1",
    "REDIS_HOST": "127.0.0.1",
    "QDRANT_HOST": "127.0.0.1",
    # Phase 8: ES runs with TLS + xpack auth. Host tests use the self-signed
    # dev cert, so verify_certs is off.
    "ELASTICSEARCH_URL": "https://127.0.0.1:9200",
    "ELASTICSEARCH_USERNAME": "elastic",
    "ELASTICSEARCH_PASSWORD": "tryn_dev_es_password_change_me",
    "ELASTICSEARCH_VERIFY_CERTS": "false",
    "LITELLM_URL": "http://127.0.0.1:4000",
    "VAULT_URL": "http://127.0.0.1:8200",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4317",
    # Host tests reach Redpanda via its EXTERNAL listener (advertises
    # 127.0.0.1:19092); the 9092 internal listener advertises redpanda:9092,
    # which does not resolve from the host. See docker-compose.dev.yml.
    "REDPANDA_BROKER": "127.0.0.1:19092",
}
for _k, _v in HOST_ENV.items():
    os.environ.setdefault(_k, _v)
