"""
FastAPI application entrypoint for Tryn-Gate per doc §4.4.

Run with:
    uvicorn main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI

from gate.middleware.rate_limit import RateLimitMiddleware as GateRateLimitMiddleware
from gate.middleware.mtls import MTLSMiddleware
from gate.observability import init_tracing
from gate.routers import agents, approvals, health, metrics as metrics_router, requests, slack


def _configure_logging() -> None:
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    log_level = getattr(logging, level, logging.INFO)
    # LOG_FORMAT=json emits structured logs for prod log shippers; anything
    # else keeps the human-readable text format used in dev.
    if os.environ.get("LOG_FORMAT", "text").lower() == "json":
        try:
            # python-json-logger moved JsonFormatter to .json in 3.1+; keep a
            # fallback to the legacy module for older pins.
            try:
                from pythonjsonlogger.json import JsonFormatter
            except ImportError:  # pragma: no cover
                from pythonjsonlogger.jsonlogger import JsonFormatter

            handler = logging.StreamHandler()
            handler.setFormatter(
                JsonFormatter(
                    "%(asctime)s %(levelname)s %(name)s %(message)s",
                    rename_fields={"asctime": "timestamp", "levelname": "level"},
                )
            )
            root = logging.getLogger()
            root.handlers.clear()
            root.addHandler(handler)
            root.setLevel(log_level)
            return
        except Exception:  # noqa: BLE001 — fall back to text on any import issue
            pass
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


# Initialize OTel tracing early so spans wrap everything.
init_tracing()
_configure_logging()
log = logging.getLogger("gate.main")

app = FastAPI(
    title="Tryn-Gate",
    version="0.2.0",
    description="Semantic intent firewall + behavioral drift + collusion detection + OPA + LiteLLM.",
)

# Phase 8 — mTLS client cert verification. Disabled by default
# (TRYN_REQUIRE_MTLS=false) for development; production deploys set
# TRYN_REQUIRE_MTLS=true and terminate TLS at Nginx with
# ssl_verify_client on. See middleware/mtls.py.
app.add_middleware(MTLSMiddleware)

# Phase 8 — per-agent rate limiting on the request path. Health and metrics
# endpoints are exempt (see middleware EXEMPT_PATHS).
app.add_middleware(GateRateLimitMiddleware)

# Mount routers (note: routers already carry their own prefixes).
app.include_router(health.router)
app.include_router(metrics_router.router)
app.include_router(agents.router)
app.include_router(requests.router)
app.include_router(approvals.router)
app.include_router(slack.router)  # Phase 10 — POST /gate/slack/action


@app.on_event("startup")
async def _on_startup() -> None:
    log.info("Tryn-Gate starting")
    # Fail fast if TRYN_ENV=production but secrets are still dev defaults.
    from gate.config import validate_production
    validate_production()
    # Phase 8 — ensure Vault PKI engine + agent role are configured.
    try:
        from gate.services import vault
        if vault.ensure_pki_engine():
            log.info("vault PKI ready (role=%s, ttl=%s)", vault.PKI_ROLE, vault.PKI_TTL)
        else:
            log.warning("vault PKI init had issues — mTLS cert issuance may fail")
    except Exception as exc:  # noqa: BLE001
        log.warning("vault PKI init failed: %r", exc)

    # Phase 4 — start the background consumer loop that listens to Heal's
    # resolutions / degraded / causal-signals emissions and applies
    # temporary behavioral changes (signal_handlers).
    try:
        from gate.fabric import consumer_loop
        consumer_loop.start_loop()
    except Exception as exc:  # noqa: BLE001
        log.warning("fabric consumer loop start failed: %r", exc)


@app.on_event("shutdown")
async def _on_shutdown() -> None:
    log.info("Tryn-Gate shutting down")
    # Phase 4 — stop the consumer loop before flushing the producer.
    try:
        from gate.fabric import consumer_loop
        consumer_loop.stop_loop()
    except Exception as exc:  # noqa: BLE001
        log.warning("fabric consumer loop stop failed: %r", exc)
    # Best-effort: flush outstanding Kafka messages.
    try:
        from gate.fabric import publisher

        remaining = publisher.flush(timeout=3.0)
        log.info("tryn-gate shutdown: flushed kafka, remaining=%d", remaining)
    except Exception as exc:  # noqa: BLE001
        log.warning("shutdown flush failed: %r", exc)
