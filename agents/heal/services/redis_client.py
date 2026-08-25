"""
Redis client for Tryn-Heal.

Per doc §9.3:
  - `tryn:queue:{component_id}` — FIFO list used during component isolation
  - `tryn:heal:graph`           — NetworkX graph JSON cache (TTL=120s)
  - approval/collusion keys    — owned by Gate; Heal does not touch them
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any, Optional

import redis

from heal.config import SETTINGS


log = logging.getLogger("heal.redis")

_CLIENT: Optional[redis.Redis] = None
_LOCK = threading.Lock()


def _c() -> redis.Redis:
    global _CLIENT
    if _CLIENT is None:
        with _LOCK:
            if _CLIENT is None:
                _CLIENT = redis.Redis(
                    host=SETTINGS.redis_host,
                    port=SETTINGS.redis_port,
                    decode_responses=True,
                    socket_timeout=2.0,
                )
    return _CLIENT


def health_check() -> bool:
    try:
        return bool(_c().ping())
    except Exception as exc:  # noqa: BLE001
        log.warning("redis health check failed: %r", exc)
        return False


# ---------------------------------------------------------------------------
# Isolation queue (doc §5.2)
# ---------------------------------------------------------------------------


def queue_push(component_id: str, payload: dict[str, Any]) -> int:
    """Push an upstream-routed payload onto the isolation queue. Returns new length."""
    return int(_c().rpush(f"tryn:queue:{component_id}", json.dumps(payload)))


def queue_length(component_id: str) -> int:
    return int(_c().llen(f"tryn:queue:{component_id}"))


def queue_pop_all(component_id: str) -> list[dict[str, Any]]:
    """Drain the queue in FIFO order, returning parsed payloads."""
    out: list[dict[str, Any]] = []
    while True:
        raw = _c().lpop(f"tryn:queue:{component_id}")
        if raw is None:
            break
        try:
            out.append(json.loads(raw))
        except Exception:  # noqa: BLE001
            continue
    return out


def queue_peek(component_id: str, count: int = 10) -> list[dict[str, Any]]:
    """Non-destructive head read, useful for tests and dashboards."""
    raws = _c().lrange(f"tryn:queue:{component_id}", 0, max(0, count - 1))
    out: list[dict[str, Any]] = []
    for r in raws:
        try:
            out.append(json.loads(r))
        except Exception:  # noqa: BLE001
            continue
    return out


def queue_delete(component_id: str) -> int:
    return int(_c().delete(f"tryn:queue:{component_id}"))


def queue_exists(component_id: str) -> bool:
    return bool(_c().exists(f"tryn:queue:{component_id}"))


# ---------------------------------------------------------------------------
# Dependency-graph cache (doc §9.3)
# ---------------------------------------------------------------------------


GRAPH_KEY = "tryn:heal:graph"


def graph_cache_put(graph_json: dict[str, Any]) -> None:
    _c().set(GRAPH_KEY, json.dumps(graph_json), ex=SETTINGS.graph_cache_ttl_seconds)


def graph_cache_get() -> Optional[dict[str, Any]]:
    raw = _c().get(GRAPH_KEY)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return None


def graph_cache_clear() -> None:
    _c().delete(GRAPH_KEY)
