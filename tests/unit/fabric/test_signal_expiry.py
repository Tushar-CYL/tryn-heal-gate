"""
Verify the 60s signal-expiry loop reverts side effects when expires_at
passes.

The expiry loop runs in a daemon thread that sleeps 60s between cycles
— too slow for unit tests. We directly drive the loop body by calling
`_parse_iso` and walking `active()` the same way the loop does, and
also exercise the public `start_expiry_loop` with a stop event so we
can verify thread start/stop works without waiting a full minute.
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timezone, timedelta

import pytest

from gate.fabric import signal_handlers as gate_handlers
from gate.fabric import signal_state as gate_signal_state


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(autouse=True)
def _reset():
    gate_signal_state._SIGNALS.clear()
    gate_signal_state._RESOURCE_UPLIFTS.clear()
    yield
    gate_signal_state._SIGNALS.clear()
    gate_signal_state._RESOURCE_UPLIFTS.clear()


def _drive_one_expiry_cycle(now: float) -> None:
    """Replicates the body of signal_state.start_expiry_loop's inner block
    for a single cycle at the supplied wall time."""
    for sig in gate_signal_state.active():
        exp = gate_signal_state._parse_iso(sig.get("expires_at"))
        if exp is not None and exp < now:
            sid = sig.get("signal_id")
            gate_handlers.revert(sig)
            gate_signal_state.unregister(sid)


def test_expired_signal_is_reverted_and_unregistered():
    """A signal whose expires_at is in the past gets reverted."""
    resource = f"res-{uuid.uuid4().hex[:6]}"
    past = time.time() - 60
    sig = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "security_investigation",
        "source": "heal",
        "target": "gate",
        "resource": resource,
        "expires_at": _iso(past),
    }
    gate_signal_state.register(sig)
    gate_handlers.apply(sig)
    assert gate_signal_state.get_uplift(resource) > 0.0

    _drive_one_expiry_cycle(time.time())

    assert gate_signal_state.get_uplift(resource) == 0.0
    assert not any(s.get("signal_id") == sig["signal_id"] for s in gate_signal_state.active())


def test_future_signal_is_not_reverted():
    """A signal whose expires_at is in the future stays active."""
    resource = f"res-{uuid.uuid4().hex[:6]}"
    future = time.time() + 3600
    sig = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "security_investigation",
        "source": "heal",
        "target": "gate",
        "resource": resource,
        "expires_at": _iso(future),
    }
    gate_signal_state.register(sig)
    gate_handlers.apply(sig)

    _drive_one_expiry_cycle(time.time())

    assert gate_signal_state.get_uplift(resource) > 0.0
    assert any(s.get("signal_id") == sig["signal_id"] for s in gate_signal_state.active())


def test_expiry_loop_thread_starts_and_stops():
    """The real start_expiry_loop spawns a daemon thread and stop_event terminates it."""
    stop = threading.Event()
    thread = gate_signal_state.start_expiry_loop(stop, gate_handlers.revert_for_signal)
    assert thread.is_alive()
    # Give it a moment, then stop.
    time.sleep(0.2)
    stop.set()
    thread.join(timeout=2.0)
    assert not thread.is_alive()


def test_heal_expiry_loop_reverts_observer_override():
    """Heal's expiry loop reverts observer.component_interval_overrides."""
    from agents.heal.fabric import signal_state as heal_signal_state
    from agents.heal.fabric import signal_handlers as heal_handlers
    from observer import get_observer

    observer = get_observer()
    observer.component_interval_overrides.pop("comp-expire", None)
    heal_signal_state.clear()

    past = time.time() - 60
    sig = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "elevated_scrutiny",
        "source": "gate",
        "target": "heal",
        "components": ["comp-expire"],
        "expires_at": _iso(past),
    }
    heal_signal_state.register(sig)
    heal_handlers.apply(sig)
    assert observer.component_interval_overrides.get("comp-expire") == 5

    # Drive the expiry cycle (mirrors what the loop body does).
    for s in heal_signal_state.active():
        exp = heal_signal_state._parse_iso(s.get("expires_at"))
        if exp is not None and exp < time.time():
            heal_handlers.revert(s)
            heal_signal_state.unregister(s["signal_id"])

    assert "comp-expire" not in observer.component_interval_overrides