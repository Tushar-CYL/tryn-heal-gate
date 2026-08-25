"""
Elasticsearch client for Tryn-Heal.

Two usage paths (per doc §17):
  - RCA: query logs for a component within a time window
  - Observer: query OTel spans describing data flows between components
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional

import httpx

from heal.config import SETTINGS


log = logging.getLogger("heal.elasticsearch")

_CLIENT: Optional[httpx.Client] = None
_LOCK = threading.Lock()


def _c() -> httpx.Client:
    global _CLIENT
    if _CLIENT is None:
        with _LOCK:
            if _CLIENT is None:
                # Phase 8 — ES now requires HTTPS + auth. The verify flag is
                # off in dev because the cert is self-signed; production
                # flips ELASTICSEARCH_VERIFY_CERTS=true and mounts the CA
                # bundle via the standard httpx CA_BUNDLE path.
                _CLIENT = httpx.Client(
                    timeout=10.0,
                    auth=(SETTINGS.elasticsearch_username, SETTINGS.elasticsearch_password),
                    verify=SETTINGS.elasticsearch_verify_certs,
                )
    return _CLIENT


def health_check() -> bool:
    try:
        r = _c().get(f"{SETTINGS.elasticsearch_url}/_cluster/health", timeout=5.0)
        return r.status_code == 200
    except Exception as exc:  # noqa: BLE001
        log.warning("elasticsearch health check failed: %r", exc)
        return False


def search_logs(
    component_id: str,
    window_start_iso: str,
    window_end_iso: str,
    size: int = 50,
    log_index: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Return up to `size` log hits for `component_id` in [start, end].

    Best-effort — returns [] on any failure (RCA must not crash on a missing
    log source; it falls back to fix-memory + LLM).
    """
    body = {
        "size": size,
        "sort": [{"@timestamp": {"order": "desc"}}],
        "query": {
            "bool": {
                "must": [
                    {"range": {"@timestamp": {"gte": window_start_iso, "lte": window_end_iso}}},
                ],
                "filter": [
                    {"term": {"component_id": component_id}},
                ],
            }
        },
    }
    try:
        r = _c().post(
            f"{SETTINGS.elasticsearch_url}/{log_index or SETTINGS.elasticsearch_logs_index}/_search",
            json=body,
            timeout=10.0,
        )
        if r.status_code != 200:
            return []
        hits = (r.json().get("hits") or {}).get("hits") or []
        return [h.get("_source", {}) for h in hits]
    except Exception as exc:  # noqa: BLE001
        log.warning("search_logs(%s) failed: %r", component_id, exc)
        return []


def search_data_flow_spans(
    window_start_iso: str,
    window_end_iso: str,
    size: int = 200,
    trace_index: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Return OTel data-flow spans in the time window.

    Each span is expected to carry `tryn.data_flow.source` and
    `tryn.data_flow.target` attributes (per doc §5.3). The observer reads
    these to build the live dependency graph.
    """
    body = {
        "size": size,
        "sort": [{"@timestamp": {"order": "desc"}}],
        "query": {
            "bool": {
                "must": [
                    {"range": {"@timestamp": {"gte": window_start_iso, "lte": window_end_iso}}},
                    {"exists": {"field": "tryn.data_flow.source"}},
                    {"exists": {"field": "tryn.data_flow.target"}},
                ],
            }
        },
    }
    try:
        r = _c().post(
            f"{SETTINGS.elasticsearch_url}/{trace_index or SETTINGS.elasticsearch_traces_index}/_search",
            json=body,
            timeout=10.0,
        )
        if r.status_code != 200:
            return []
        hits = (r.json().get("hits") or {}).get("hits") or []
        return [h.get("_source", {}) for h in hits]
    except Exception as exc:  # noqa: BLE001
        log.warning("search_data_flow_spans failed: %r", exc)
        return []
