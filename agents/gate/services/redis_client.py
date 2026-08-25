"""
Redis client for Tryn-Gate.

Used for:
  - Cross-agent collusion window (sorted set per agent, time-bounded)
  - Approval sessions (hash + TTL)
  - Rate-limit counters (key + TTL)
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

import redis

from gate.config import SETTINGS


log = logging.getLogger("gate.redis")


def get_client() -> redis.Redis:
    """Return a process-wide Redis client."""
    return redis.Redis(
        host=SETTINGS.redis_host,
        port=SETTINGS.redis_port,
        decode_responses=True,
        socket_timeout=2.0,
    )


_CLIENT: Optional[redis.Redis] = None


def _c() -> redis.Redis:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = get_client()
    return _CLIENT


def health_check() -> bool:
    try:
        return _c().ping()
    except Exception as exc:  # noqa: BLE001
        log.warning("redis health check failed: %r", exc)
        return False


# ---------------------------------------------------------------------------
# Collusion window (per doc §4.3 check_collusion)
# ---------------------------------------------------------------------------


def record_access(agent_id: str, resource: str, action: str, data_type: str = "default") -> None:
    """Record a single access event into the collusion sorted set.

    Score = unix timestamp; member = JSON-encoded access.
    The set auto-trims by score (timestamp) when queried.
    """
    member = json.dumps({"resource": resource, "action": action, "data_type": data_type})
    key = f"tryn:collusion:{agent_id}"
    pipe = _c().pipeline()
    pipe.zadd(key, {member: time.time()})
    # Keep the set bounded: discard entries older than the configured window.
    pipe.expire(key, max(SETTINGS.collusion_window_minutes * 60, 60))
    pipe.execute()


def recent_accesses(agent_id: str, since_ts: float) -> list[dict[str, Any]]:
    """Return all access events for an agent scored >= since_ts."""
    rows = _c().zrangebyscore(f"tryn:collusion:{agent_id}", since_ts, "+inf")
    out = []
    for r in rows:
        try:
            out.append(json.loads(r))
        except Exception:  # noqa: BLE001
            continue
    return out


def has_collusion_pattern(
    agent_ids: list[str], resource_types: set[str], window_minutes: int
) -> tuple[bool, list[dict[str, Any]]]:
    """Check whether the listed agents have collectively accessed a sensitive
    combination of resource types within the configured window.

    Returns (flag, evidence). Flag is True iff at least two distinct agents
    accessed different resource types that, in combination, form a sensitive
    record (PII, financial, etc.).
    """
    if len(agent_ids) < 2:
        return False, []
    since_ts = time.time() - window_minutes * 60
    # Per master-doc §337: collusion is when the *combined* accesses of two
    # or more agents reconstruct a sensitive record — i.e. different agents
    # each grab a different sensitive data_type (names + addresses + phones)
    # that together form a profile. The signal is therefore diversity in
    # data_type across distinct agents, not resource diversity.
    accessed_types: dict[str, set[str]] = {}
    evidence: list[dict[str, Any]] = []
    for aid in agent_ids:
        for evt in recent_accesses(aid, since_ts):
            rtype = evt.get("data_type", "default")
            if rtype in resource_types:
                accessed_types.setdefault(aid, set()).add(rtype)
                evidence.append({"agent_id": aid, **evt})
    # If at least two agents touched different sensitive data types
    # inside the window, that's a collusion flag.
    types_seen: set[str] = set()
    for types in accessed_types.values():
        types_seen.update(types)
    return len(types_seen) >= 2 and len(accessed_types) >= 2, evidence


# ---------------------------------------------------------------------------
# Approval sessions (per doc §4.3 wait_for_human)
# ---------------------------------------------------------------------------


def create_approval_session(
    request_id: str,
    agent_id: str,
    resource: str,
    action: str,
    risk_score: float,
    reasons: list[str],
    scope: dict[str, Any],
    time_box_min: int,
) -> None:
    """Create a Redis-backed approval session with the configured TTL."""
    payload = {
        "status": "pending",
        "agent_id": agent_id,
        "resource": resource,
        "action": action,
        "risk_score": risk_score,
        "reasons": reasons,
        "scope": scope,
        "time_box_min": time_box_min,
        "created_at": time.time(),
    }
    key = f"tryn:approval:{request_id}"
    _c().set(key, json.dumps(payload), ex=time_box_min * 60)


def read_approval_session(request_id: str) -> Optional[dict[str, Any]]:
    raw = _c().get(f"tryn:approval:{request_id}")
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return None


def update_approval_session(request_id: str, updates: dict[str, Any]) -> bool:
    """Patch an approval session with the supplied dictionary of updates.

    Preserves the remaining TTL so the session doesn't expire mid-decision.
    Returns False if the session is missing or expired.
    """
    key = f"tryn:approval:{request_id}"
    raw = _c().get(key)
    if raw is None:
        return False
    try:
        payload = json.loads(raw)
    except Exception:  # noqa: BLE001
        return False
    payload.update(updates)
    payload["decided_at"] = time.time()
    ttl = _c().ttl(key)
    if ttl is None or ttl < 0:
        ttl = SETTINGS.default_time_box_minutes * 60
    _c().set(key, json.dumps(payload), ex=ttl)
    return True


# ---------------------------------------------------------------------------
# Rate limiting (per agent, simple counter with TTL)
# ---------------------------------------------------------------------------


def rate_limit_check(agent_id: str, max_per_minute: int = 600) -> bool:
    """Token-bucket-ish counter. Returns True if the request is allowed."""
    key = f"tryn:ratelimit:{agent_id}"
    pipe = _c().pipeline()
    pipe.incr(key)
    pipe.expire(key, 60)
    count, _ = pipe.execute()
    return int(count) <= max_per_minute


# Phase 8 — middleware-friendly wrapper that returns Retry-After hints.
# When the request is rejected, the caller can populate the Retry-After
# header with the remaining TTL of the counter (seconds until the bucket
# rolls over). Falls back to 60s when TTL lookup fails (e.g. key just expired
# or Redis race). Returns (allowed, retry_after_seconds).
def rate_limit_check_headers(
    agent_id: str, max_per_minute: int = 600
) -> tuple[bool, int]:
    """Like rate_limit_check but also returns the seconds-until-bucket-resets."""
    key = f"tryn:ratelimit:{agent_id}"
    pipe = _c().pipeline()
    pipe.incr(key)
    pipe.expire(key, 60)
    pipe.ttl(key)
    count, _exp, ttl = pipe.execute()
    allowed = int(count) <= max_per_minute
    if allowed:
        return True, 0
    # TTL is the time until the counter resets — the earliest moment the
    # caller can retry. If TTL is -1 (no expiry) or -2 (key gone), fall back
    # to the configured window so the client always gets a sane hint.
    try:
        ttl_int = int(ttl)
    except (TypeError, ValueError):
        ttl_int = 60
    if ttl_int < 0:
        ttl_int = 60
    return False, ttl_int