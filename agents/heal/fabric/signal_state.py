"""
Process-wide signal store for Tryn-Heal (Phase 4 / doc §18).

Mirrors agents/gate/fabric/signal_state.py — keeps a dict of active
`tryn.causal.signals` records (those with `target=heal`) and a separate
observer-override dict that signal_handlers mutates. The 60s expiry
loop walks active signals and reverts their side effects when
`expires_at` passes.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional


log = logging.getLogger("heal.fabric.signal_state")

_SIGNALS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()


def register(signal: dict[str, Any]) -> None:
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


def clear() -> None:
    """Test helper — drop everything. Not used in production."""
    with _LOCK:
        _SIGNALS.clear()


# ---------------------------------------------------------------------------
# 60s expiry loop.
# ---------------------------------------------------------------------------


def start_expiry_loop(stop_event: threading.Event, revert_fn: Callable[[dict[str, Any]], None]) -> threading.Thread:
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
            for _ in range(120):  # 60 × 0.5s
                if stop_event.is_set():
                    return
                time.sleep(0.5)

    t = threading.Thread(target=_run, name="heal-signal-expiry", daemon=True)
    t.start()
    log.info("heal signal expiry loop started")
    return t


def _parse_iso(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    try:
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