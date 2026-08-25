"""
FastAPI app entry point for Tryn-Heal (Phase 3 + Phase 4).

Boots:
  - OTel tracing
  - Qdrant fix_memory collection
  - Background graph observer (when HEAL_OBSERVER_AUTOSTART=1, default off in tests)
  - Phase 4 — background fabric consumer loop (HEAL_FABRIC_AUTOSTART=1).
    The consumer reads tryn.gate.decisions / tryn.gate.flags /
    tryn.causal.signals and applies behavioral side effects (e.g.
    tighter observer interval on elevated_scrutiny signals). A 60s
    expiry loop in signal_state.py reverses them when expires_at passes.
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI

from heal.middleware.rate_limit import RateLimitMiddleware as HealRateLimitMiddleware
from heal.observability import init_tracing
from heal.routers import components, failures, graph, health, history, memory, metrics as metrics_router, status
from heal.services import qdrant


log = logging.getLogger("heal.main")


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


def create_app() -> FastAPI:
    _configure_logging()
    init_tracing()
    app = FastAPI(title="tryn-heal", version="0.4.0")
    # Phase 8 — per-agent rate limiting on the request path. Health and
    # metrics endpoints are exempt (see middleware EXEMPT_PATHS).
    app.add_middleware(HealRateLimitMiddleware)
    app.include_router(health.router)
    app.include_router(metrics_router.router)
    app.include_router(failures.router)
    app.include_router(components.router)  # Phase 10 — POST /heal/components/register
    app.include_router(status.router)
    app.include_router(graph.router)
    app.include_router(history.router)
    app.include_router(memory.router)

    @app.on_event("startup")
    def _startup() -> None:  # noqa: WPS430
        # Fail fast if TRYN_ENV=production but secrets are still dev defaults.
        from heal.config import validate_production
        validate_production()
        try:
            qdrant.ensure_collections()
        except Exception as exc:  # noqa: BLE001
            log.warning("qdrant ensure_collections failed: %r", exc)
        if os.environ.get("HEAL_OBSERVER_AUTOSTART", "0") == "1":
            from heal.observer import get_observer
            get_observer().start()
        if os.environ.get("HEAL_FABRIC_AUTOSTART", "0") == "1":
            try:
                from heal.fabric import consumer_loop
                consumer_loop.start_loop()
            except Exception as exc:  # noqa: BLE001
                log.warning("fabric consumer loop start failed: %r", exc)

    @app.on_event("shutdown")
    def _shutdown() -> None:  # noqa: WPS430
        if os.environ.get("HEAL_FABRIC_AUTOSTART", "0") == "1":
            try:
                from heal.fabric import consumer_loop
                consumer_loop.stop_loop()
            except Exception as exc:  # noqa: BLE001
                log.warning("fabric consumer loop stop failed: %r", exc)
        if os.environ.get("HEAL_OBSERVER_AUTOSTART", "0") == "1":
            from heal.observer import get_observer
            get_observer().stop()

    return app


app = create_app()
