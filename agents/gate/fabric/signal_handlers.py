"""
Signal handlers for Tryn-Gate (Phase 4 / doc §18).

Pure functions that take a parsed causal-signal dict and mutate
signal_state (which the agent's risk-scoring path reads on every
request).

Today we only act on `signal_type=security_investigation` — Heal's signal
that a failure pattern looks like an attack signature. We bump the
risk-threshold uplift for the named resource so the next Gate decision
on it is more cautious. When the signal expires, signal_state.start_expiry_loop
calls `revert_for_signal` to undo the bump.
"""

from __future__ import annotations

import logging
from typing import Any

from agents.gate.config import SETTINGS

from . import signal_state


log = logging.getLogger("gate.fabric.signal_handlers")


def apply(signal: dict[str, Any]) -> None:
    """Dispatch to the apply handler for the signal type. Idempotent."""
    st = signal.get("signal_type")
    if st == "security_investigation":
        _apply_security_investigation(signal)
        # Phase 5 — bump the Prometheus counter. Lazy import so this
        # module is still importable on hosts that don't have the
        # prometheus_client library (e.g. locked-down client machines).
        try:
            from services import metrics as _metrics  # type: ignore
            _metrics.record_signal_applied("security_investigation")
        except Exception:  # noqa: BLE001
            pass
    else:
        log.debug("gate: no apply handler for signal_type=%s", st)


def revert(signal: dict[str, Any]) -> None:
    """Dispatch to the revert handler for the signal type. Idempotent."""
    st = signal.get("signal_type")
    if st == "security_investigation":
        _revert_security_investigation(signal)
    else:
        log.debug("gate: no revert handler for signal_type=%s", st)


def revert_for_signal(signal: dict[str, Any]) -> None:
    """Public alias used by signal_state.start_expiry_loop's revert_fn param."""
    revert(signal)


# ---------------------------------------------------------------------------
# security_investigation — raise Gate's risk-threshold uplift for the resource
# named in the signal. The agent's _score_to_decision reads
# signal_state.effective_threshold(resource, base) before deciding.
# ---------------------------------------------------------------------------


def _apply_security_investigation(signal: dict[str, Any]) -> None:
    resource = signal.get("resource") or ""
    if not resource:
        log.debug("security_investigation signal missing resource — no-op")
        return
    uplift = float(SETTINGS.gate_threshold_uplift)
    signal_state.set_uplift(resource, uplift)
    log.info(
        "security_investigation applied: resource=%s uplift=%.2f signal_id=%s",
        resource, uplift, signal.get("signal_id"),
    )


def _revert_security_investigation(signal: dict[str, Any]) -> None:
    resource = signal.get("resource") or ""
    if not resource:
        return
    uplift = float(SETTINGS.gate_threshold_uplift)
    # Subtract (set_uplift with negative delta removes if <= 0).
    signal_state.set_uplift(resource, -uplift)
    log.info(
        "security_investigation reverted: resource=%s signal_id=%s",
        resource, signal.get("signal_id"),
    )