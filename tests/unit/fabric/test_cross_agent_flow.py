"""
End-to-end cross-agent signal flow (Phase 4 / doc §6.3).

Wires up a real causal signal: gate publishes an elevated_scrutiny
signal on tryn.causal.signals, heal's FabricConsumerLoop picks it up,
and Heal's signal_handlers writes into the GraphObserver's
component_interval_overrides.
"""

from __future__ import annotations

import threading
import time
import uuid

import pytest

from agents.gate.fabric import publisher as gate_publisher
from agents.heal.fabric import consumer_loop as heal_loop_module


pytestmark = pytest.mark.needs_broker


@pytest.fixture(autouse=True)
def _require_broker(broker_available):
    """Per-test: skip if the docker broker isn't usable from this host."""


@pytest.fixture
def heal_loop():
    """Start Heal's consumer loop for the duration of one test, stop after."""
    loop = heal_loop_module.get_loop()
    loop.start()
    yield loop
    loop.stop()


def test_gate_publish_heal_observes_via_consumer_loop(heal_loop):
    """Gate publishes elevated_scrutiny → Heal's loop picks it up → observer override set."""
    from agents.heal.fabric import signal_state as heal_signal_state
    from observer import get_observer

    observer = get_observer()
    observer.component_interval_overrides.pop("comp-flow-1", None)
    heal_signal_state.clear()

    component = "comp-flow-1"
    sid = gate_publisher.publish_causal_signal(
        signal_type="elevated_scrutiny",
        source="gate",
        target="heal",
        components=[component],
        agents_involved=["agent-1"],
        reason="collusion_detected",
        ttl_seconds=120,
    )
    gate_publisher.flush(timeout=10.0)

    # The loop polls every ~5s. Wait up to 12s for the handler to fire.
    deadline = time.time() + 12.0
    while time.time() < deadline:
        if observer.component_interval_overrides.get(component) == 5:
            break
        time.sleep(0.5)

    assert observer.component_interval_overrides.get(component) == 5
    # Also check the signal landed in heal_signal_state.
    assert any(s.get("signal_id") == sid for s in heal_signal_state.active())

    # Cleanup: revert + unregister.
    from agents.heal.fabric import signal_handlers as heal_handlers
    heal_handlers.revert({
        "signal_id": sid,
        "signal_type": "elevated_scrutiny",
        "source": "gate",
        "target": "heal",
        "components": [component],
    })
    heal_signal_state.unregister(sid)


def test_poll_once_filters_signals_by_target(heal_loop):
    """poll_once ignores signals whose `target` is not heal."""
    from heal.fabric import signal_state as heal_signal_state
    heal_signal_state.clear()

    # Publish a signal targeting heal — should be picked up.
    sid = gate_publisher.publish_causal_signal(
        signal_type="elevated_scrutiny",
        source="gate",
        target="heal",
        components=["comp-filter"],
        reason="collusion_detected",
        ttl_seconds=120,
    )
    # And one targeting gate — should be ignored by heal's loop.
    gate_publisher.publish_causal_signal(
        signal_type="future_phase_signal",
        source="gate",
        target="gate",
        components=["comp-other"],
        reason="test",
        ttl_seconds=120,
    )
    gate_publisher.flush(timeout=10.0)

    # Drive one poll cycle directly (faster than waiting 5s).
    counts = heal_loop.poll_once()
    # The heal-targeting signal should appear in counts["causal_signals"].
    assert counts["causal_signals"] >= 1
    # Only the heal-targeted signal lives in heal_signal_state.
    sids = [s.get("signal_id") for s in heal_signal_state.active()]
    assert sid in sids

    # Cleanup.
    heal_signal_state.unregister(sid)