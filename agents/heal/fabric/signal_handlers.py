"""
Signal handlers for Tryn-Heal (Phase 4 / doc §18).

Pure functions that take a parsed causal-signal dict and mutate the
process's GraphObserver (`component_interval_overrides`).

Today we only act on `signal_type=elevated_scrutiny` — Gate's signal
that two or more agents touched distinct high-sensitivity resources
within the collusion window. We tighten the observer interval for the
named components (default 5s) for the duration of the signal. When the
signal expires, signal_state.start_expiry_loop calls `revert` to undo.
"""

from __future__ import annotations

import logging
from typing import Any

from heal.config import SETTINGS
from heal.observer import get_observer

from . import signal_state


log = logging.getLogger("heal.fabric.signal_handlers")


def apply(signal: dict[str, Any]) -> None:
    st = signal.get("signal_type")
    if st == "elevated_scrutiny":
        _apply_elevated_scrutiny(signal)
        # Phase 5 — bump the Prometheus counter. Lazy import so this
        # module is still importable on hosts that don't have the
        # prometheus_client library.
        try:
            from heal.services import metrics as _metrics  # type: ignore
            _metrics.record_signal_applied("elevated_scrutiny")
        except Exception:  # noqa: BLE001
            pass
    else:
        log.debug("heal: no apply handler for signal_type=%s", st)


def revert(signal: dict[str, Any]) -> None:
    st = signal.get("signal_type")
    if st == "elevated_scrutiny":
        _revert_elevated_scrutiny(signal)
    else:
        log.debug("heal: no revert handler for signal_type=%s", st)


def revert_for_signal(signal: dict[str, Any]) -> None:
    revert(signal)


# ---------------------------------------------------------------------------
# elevated_scrutiny — tighten observer interval for named components.
# ---------------------------------------------------------------------------


def _apply_elevated_scrutiny(signal: dict[str, Any]) -> None:
    observer = get_observer()
    components = signal.get("components") or []
    if not components:
        # Gate sends empty components on collusion; the signal's primary
        # meaning is "watch pipelines those agents touched harder". Phase 4
        # treats an empty list as a no-op until Heal learns to map
        # agents_involved -> component_ids via the graph. Future phases
        # can refine.
        log.debug("elevated_scrutiny signal with empty components — applying global bias only")
    tightened = SETTINGS.elevated_scrutiny_interval_seconds
    for cid in components:
        observer.component_interval_overrides[cid] = tightened
    log.info(
        "elevated_scrutiny applied: components=%s tightened_to=%ds signal_id=%s",
        components, tightened, signal.get("signal_id"),
    )


def _revert_elevated_scrutiny(signal: dict[str, Any]) -> None:
    observer = get_observer()
    for cid in signal.get("components") or []:
        observer.component_interval_overrides.pop(cid, None)
    log.info(
        "elevated_scrutiny reverted: components=%s signal_id=%s",
        signal.get("components"), signal.get("signal_id"),
    )