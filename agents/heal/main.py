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

from middleware.rate_limit import RateLimitMiddleware as HealRateLimitMiddleware
from observability import init_tracing
from routers import components, failures, graph, health, history, memory, metrics as metrics_router, status
from services import qdrant


log = logging.getLogger("heal.main")


def create_app() -> FastAPI:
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
        try:
            qdrant.ensure_collections()
        except Exception as exc:  # noqa: BLE001
            log.warning("qdrant ensure_collections failed: %r", exc)
        if os.environ.get("HEAL_OBSERVER_AUTOSTART", "0") == "1":
            from observer import get_observer
            get_observer().start()
        if os.environ.get("HEAL_FABRIC_AUTOSTART", "0") == "1":
            try:
                from fabric import consumer_loop
                consumer_loop.start_loop()
            except Exception as exc:  # noqa: BLE001
                log.warning("fabric consumer loop start failed: %r", exc)

    @app.on_event("shutdown")
    def _shutdown() -> None:  # noqa: WPS430
        if os.environ.get("HEAL_FABRIC_AUTOSTART", "0") == "1":
            try:
                from fabric import consumer_loop
                consumer_loop.stop_loop()
            except Exception as exc:  # noqa: BLE001
                log.warning("fabric consumer loop stop failed: %r", exc)
        if os.environ.get("HEAL_OBSERVER_AUTOSTART", "0") == "1":
            from observer import get_observer
            get_observer().stop()

    return app


app = create_app()
