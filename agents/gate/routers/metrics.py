"""
Prometheus metrics endpoint for Tryn-Gate (Phase 5).

``GET /metrics`` returns the standard Prometheus text exposition format.
The metrics themselves live in ``services/metrics.py`` so decision code can
bump counters without importing this router.

The endpoint is intentionally NOT behind any auth: Prometheus needs to
scrape it from inside the docker network on every interval, and the
endpoint is bound to the same FastAPI port as the rest of the API. If
this is exposed externally, front it with the Nginx reverse-proxy (which
can be locked down) or with the existing /gate/* prefix.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest


log = logging.getLogger("gate.routers.metrics")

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
