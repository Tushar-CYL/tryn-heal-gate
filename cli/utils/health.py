"""HTTP health probes for the CLI's status commands.

The CLI talks to the operator-facing endpoints only:
  * http://localhost:8000/gate/health
  * http://localhost:8001/heal/health
  * http://localhost:3100/  (the UI stub)

Internal services (postgres, redis, qdrant, vault, opa, redpanda) are
not probed from the host because they don't have host-port mappings
after Phase 8 — the user checks those via ``docker compose ps`` or
``docker exec`` (see security.md §12).
"""

from __future__ import annotations

import httpx
from typing import Optional


def gate_health(base: str = "http://localhost:8000") -> dict[str, object]:
    return _probe(f"{base}/gate/health")


def heal_health(base: str = "http://localhost:8001") -> dict[str, object]:
    return _probe(f"{base}/heal/health")


def ui_health(base: str = "http://localhost:3100") -> dict[str, object]:
    return _probe(f"{base}/")


def _probe(url: str) -> dict[str, object]:
    """Return a small dict suitable for printing as a table row.

    Format: ``{"url": ..., "status": ..., "http_code": ..., "http_ok": ...}``.
    """
    try:
        r = httpx.get(url, timeout=5.0, follow_redirects=True)
        return {
            "url": url,
            "status": "ok" if r.status_code == 200 else f"http_{r.status_code}",
            "http_code": r.status_code,
            "http_ok": r.status_code == 200,
        }
    except httpx.HTTPError as exc:
        return {"url": url, "status": f"error: {exc!r}", "http_code": None, "http_ok": False}
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "status": f"unexpected: {exc!r}", "http_code": None, "http_ok": False}


def all_health() -> list[dict[str, object]]:
    """Return health rows for the three operator-facing endpoints."""
    return [gate_health(), heal_health(), ui_health()]
