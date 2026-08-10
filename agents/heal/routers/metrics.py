"""
Prometheus metrics endpoint for Tryn-Heal (Phase 5).

``GET /metrics`` returns the standard Prometheus text exposition format.
The metrics themselves live in ``services/metrics.py`` so healing/observer
code can bump counters without importing this router.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest


log = logging.getLogger("heal.routers.metrics")

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
def metrics() -> Response:
    """Return all registered Counter / Gauge / Histogram series."""
    try:
        body = generate_latest()
    except Exception as exc:  # noqa: BLE001
        log.warning("generate_latest failed: %r", exc)
        body = b""
    return Response(content=body, media_type=CONTENT_TYPE_LATEST)
