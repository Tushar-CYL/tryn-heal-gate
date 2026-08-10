"""
Verify the consumer_loop / signal_handlers / signal_state triad applies
side effects correctly when signals arrive.

Tests run synchronously — we don't start the threaded loop in these
tests; we exercise `FabricConsumerLoop.poll_once()` directly (in
test_cross_agent_flow.py).
"""

from __future__ import annotations

import uuid

import pytest

from gate.fabric import signal_handlers as gate_handlers
from gate.fabric import signal_state as gate_signal_state


@pytest.fixture(autouse=True)
def _reset_state():
    """Drop any active signals + per-resource uplifts before/after each test."""
    gate_signal_state._SIGNALS.clear()
    gate_signal_state._RESOURCE_UPLIFTS.clear()
    yield
    gate_signal_state._SIGNALS.clear()
    gate_signal_state._RESOURCE_UPLIFTS.clear()


def test_security_investigation_applies_uplift_to_resource():
    """Apply: signal_state.set_uplift writes +uplift for the resource."""
    from agents.gate.config import SETTINGS
    resource = f"res-{uuid.uuid4().hex[:6]}"
    signal = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "security_investigation",
        "source": "heal",
        "target": "gate",
        "resource": resource,
        "components": [],
        "reason": "suspicious_failure_pattern",
    }
    # Baseline: uplift is 0.
    assert gate_signal_state.get_uplift(resource) == 0.0
    gate_handlers.apply(signal)
    expected = SETTINGS.gate_threshold_uplift
    assert gate_signal_state.get_uplift(resource) == pytest.approx(expected)
    # Cleanup.
    gate_signal_state.set_uplift(resource, -expected)


def test_security_investigation_revert_clears_uplift():
    resource = f"res-{uuid.uuid4().hex[:6]}"
    signal = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "security_investigation",
        "source": "heal",
        "target": "gate",
        "resource": resource,
    }
    gate_handlers.apply(signal)
    assert gate_signal_state.get_uplift(resource) > 0.0
    gate_handlers.revert(signal)
    assert gate_signal_state.get_uplift(resource) == 0.0


def test_effective_threshold_applies_uplift_and_caps_at_one():
    """signal_state.effective_threshold raises the base and caps at 1.0."""
    from agents.gate.config import SETTINGS
    resource = f"res-{uuid.uuid4().hex[:6]}"
    base = 0.5
    uplift = SETTINGS.gate_threshold_uplift
    sig_a = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "security_investigation",
        "source": "heal",
        "target": "gate",
        "resource": resource,
    }
    gate_handlers.apply(sig_a)
    # Effective = min(1.0, 0.5 + 0.20) = 0.70
    assert gate_signal_state.effective_threshold(resource, base) == pytest.approx(0.5 + uplift)
    # Three more applies → effective saturates at 1.0.
    for _ in range(3):
        gate_handlers.apply({
            "signal_id": str(uuid.uuid4()),
            "signal_type": "security_investigation",
            "source": "heal",
            "target": "gate",
            "resource": resource,
        })
    assert gate_signal_state.effective_threshold(resource, base) == pytest.approx(1.0)


def test_signal_state_register_and_active():
    """register/unregister/active behave correctly."""
    sig = {
        "signal_id": "sid-1",
        "signal_type": "security_investigation",
        "source": "heal",
        "target": "gate",
        "resource": "r1",
    }
    gate_signal_state.register(sig)
    assert any(s.get("signal_id") == "sid-1" for s in gate_signal_state.active())
    popped = gate_signal_state.unregister("sid-1")
    assert popped is not None
    assert popped["signal_id"] == "sid-1"
    assert not any(s.get("signal_id") == "sid-1" for s in gate_signal_state.active())


def test_heal_elevated_scrutiny_writes_to_observer_overrides():
    """Heal's apply handler writes into observer.component_interval_overrides."""
    from agents.heal.fabric import signal_handlers as heal_handlers
    from observer import get_observer
    observer = get_observer()
    # Pre-clean.
    observer.component_interval_overrides.pop("comp-test", None)
    signal = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "elevated_scrutiny",
        "source": "gate",
        "target": "heal",
        "components": ["comp-test"],
    }
    heal_handlers.apply(signal)
    assert observer.component_interval_overrides.get("comp-test") == 5  # default 5s
    # Revert removes the override.
    heal_handlers.revert(signal)
    assert "comp-test" not in observer.component_interval_overrides


def test_apply_unknown_signal_type_is_noop():
    """Unknown signal_type logs a debug and applies nothing (no crash)."""
    signal = {
        "signal_id": str(uuid.uuid4()),
        "signal_type": "future_phase_signal",
        "source": "x",
        "target": "gate",
        "resource": "r1",
    }
    gate_handlers.apply(signal)
    # No uplift, no exception.
    assert gate_signal_state.get_uplift("r1") == 0.0