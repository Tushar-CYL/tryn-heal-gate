"""
Process-wide signal store for Tryn-Gate (Phase 4 / doc §18).

A signal is a dict emitted by Tryn-Heal on tryn.causal.signals with
`target=gate`. We keep them in memory keyed by signal_id so:
  - signal_handlers.apply / revert can mutate gate-side state in lockstep
  - the 60s expiry loop (consumer_loop) can reverse the side effects when
    `expires_at` passes
  - the agent's risk-scoring path can read the live overrides

This module is process-global (one set of dicts per agent process). The
container is started from consumer_loop.py and never persisted — losing
state on restart is acceptable because the producer (Heal) will re-emit
on the next observation cycle.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional


log = logging.getLogger("gate.fabric.signal_state")

# Active causal-signal records keyed by signal_id.
_SIGNALS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()

# Per-resource risk-threshold uplift (added to the base score's
# `low_threshold` band on Gate's `_score_to_decision` path).
# Set by signal_handlers.apply_security_investigation, cleared by revert.
_RESOURCE_UPLIFTS: dict[str, float] = {}
_RESOURCE_UPLIFT_LOCK = threading.Lock()


def register(signal: dict[str, Any]) -> None:
    """Add a signal to the active store. No-op if already present."""
    sid = signal.get("signal_id")
    if not sid:
        return
    with _LOCK:
        if sid not in _SIGNALS:
            _SIGNALS[sid] = signal


def unregister(signal_id: str) -> Optional[dict[str, Any]]:
    with _LOCK:
        return _SIGNALS.pop(signal_id, None)


def active() -> list[dict[str, Any]]:
    with _LOCK:
        return list(_SIGNALS.values())


def active_for_resource(resource: str) -> list[dict[str, Any]]:
    """Return active signals that target this resource (gate_action or components
    lists contain it). Used for the `apply_security_investigation` write."""
    with _LOCK:
        return [
            s for s in _SIGNALS.values()
            if s.get("resource") == resource or resource in (s.get("components") or [])
        ]


# ---------------------------------------------------------------------------
# Resource-uplift store (consumed by agent._score_to_decision).
# ---------------------------------------------------------------------------


def set_uplift(resource: str, delta: float) -> None:
    """Set the absolute uplift for a resource. Caller computes the delta."""
    with _RESOURCE_UPLIFT_LOCK:
        if delta <= 0:
            _RESOURCE_UPLIFTS.pop(resource, None)
        else:
            _RESOURCE_UPLIFTS[resource] = min(1.0, _RESOURCE_UPLIFTS.get(resource, 0.0) + delta)


def get_uplift(resource: str) -> float:
    """Read the active uplift for a resource. Defaults to 0.0."""
    with _RESOURCE_UPLIFT_LOCK:
        return _RESOURCE_UPLIFTS.get(resource, 0.0)


def effective_threshold(resource: str, base: float) -> float:
    """Apply the active uplift to a base threshold, capped at 1.0."""
    return min(1.0, base + get_uplift(resource))


# ---------------------------------------------------------------------------
# 60s expiry loop (run from consumer_loop).
# ---------------------------------------------------------------------------


def start_expiry_loop(stop_event: threading.Event, revert_fn) -> threading.Thread:
    """Spawn a daemon thread that every 60s walks active signals and reverts
    any whose `expires_at` has passed.

    `revert_fn(signal)` is signal_handlers.revert_for_signal — kept as a
    parameter so this module doesn't import the handler (which imports
    consumer → potential cycle).
    """
    def _run() -> None:
        while not stop_event.is_set():
            now = time.time()
            for sig in active():
                exp = _parse_iso(sig.get("expires_at"))
                if exp is not None and exp < now:
                    sid = sig.get("signal_id")
                    log.info("signal expired, reverting: signal_id=%s type=%s", sid, sig.get("signal_type"))
                    try:
                        revert_fn(sig)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("revert failed for %s: %r", sid, exc)
                    unregister(sid)
            # Sleep in short increments so stop() is responsive.
            for _ in range(120):  # 60 × 0.5s
                if stop_event.is_set():
                    return
                time.sleep(0.5)

    t = threading.Thread(target=_run, name="gate-signal-expiry", daemon=True)
    t.start()
    log.info("gate signal expiry loop started")
    return t


def _parse_iso(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    try:
        # Accept "2026-08-06T12:34:56Z" or "2026-08-06T12:34:56+00:00".
        from datetime import datetime, timezone
        if s.endswith("Z"):
            dt = datetime.fromisoformat(s[:-1]).replace(tzinfo=timezone.utc)
        else:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:  # noqa: BLE001
        return None