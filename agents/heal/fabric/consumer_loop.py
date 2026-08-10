"""
Background consumer loop for Tryn-Heal (Phase 4 / doc §6.3).

Polls three topics in a single daemon thread:
  - tryn.gate.decisions    — every Gate decision (we use collusion_flag to
                             infer when to bias ourselves, even though the
                             primary causal-signal topic is the right one
                             for explicit cross-agent comms)
  - tryn.gate.flags        — high-priority flags (collusion_detected,
                             drift_spike)
  - tryn.causal.signals    — filtered to `target=heal` (elevated_scrutiny)

Each cycle calls the right handler from signal_handlers / registers
signals in signal_state. The 60s expiry loop runs on a separate thread.

Wiring: started/stopped from agents/heal/main.py on FastAPI startup /
shutdown events when HEAL_FABRIC_AUTOSTART=1 (default ON in compose, OFF
in tests via the same env var pattern as HEAL_OBSERVER_AUTOSTART).
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional

from agents.heal.config import SETTINGS

from . import consumer, signal_handlers, signal_state


log = logging.getLogger("heal.fabric.consumer_loop")


class FabricConsumerLoop:
    """Threaded consumer + signal-expiry background loop."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._expiry_thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._group_id = f"tryn-heal-fabric-{int(time.time())}"

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="heal-fabric-consumer", daemon=True)
        self._thread.start()
        self._expiry_thread = signal_state.start_expiry_loop(self._stop, signal_handlers.revert_for_signal)
        log.info("heal fabric consumer loop started (group_id=%s)", self._group_id)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)
            self._thread = None
        if self._expiry_thread:
            self._expiry_thread.join(timeout=2.0)
            self._expiry_thread = None
        log.info("heal fabric consumer loop stopped")

    def poll_once(self) -> dict[str, int]:
        """Run one poll cycle. Returns counts per topic."""
        return {
            "gate_decisions": self._poll_topic(SETTINGS.redpanda_topic_decisions, self._on_gate_decision),
            "gate_flags": self._poll_topic(SETTINGS.redpanda_topic_flags, self._on_gate_flag),
            "causal_signals": self._poll_topic(SETTINGS.redpanda_topic_causal, self._on_causal_signal),
        }

    def _poll_topic(self, topic: str, handler) -> int:
        msgs = consumer.consume_messages(
            topic=topic,
            group_id=self._group_id,
            max_messages=20,
            timeout_seconds=2.0,
        )
        for m in msgs:
            try:
                handler(m)
            except Exception as exc:  # noqa: BLE001
                log.warning("handler error on topic=%s: %r", topic, exc)
        return len(msgs)

    def _on_gate_decision(self, msg: dict[str, Any]) -> None:
        # Decision events ride on tryn.gate.decisions. We don't act on them
        # directly (collusion + flags already cover the side-effect channel),
        # but log them so the bias handler can detect later changes.
        if msg.get("collusion_flag"):
            log.debug(
                "gate decision with collusion_flag: request_id=%s agent_id=%s",
                msg.get("request_id"), msg.get("agent_id"),
            )

    def _on_gate_flag(self, msg: dict[str, Any]) -> None:
        log.debug(
            "gate flag received: flag_type=%s request_id=%s agent_id=%s",
            msg.get("flag_type"), msg.get("request_id"), msg.get("agent_id"),
        )

    def _on_causal_signal(self, msg: dict[str, Any]) -> None:
        if msg.get("target") != "heal":
            return
        sid = msg.get("signal_id") or ""
        if any(s.get("signal_id") == sid for s in signal_state.active()):
            return
        signal_state.register(msg)
        signal_handlers.apply(msg)

    def _loop(self) -> None:
        interval = 5.0
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception as exc:  # noqa: BLE001
                log.warning("heal consumer poll cycle failed: %r", exc)
            for _ in range(int(interval * 2)):
                if self._stop.is_set():
                    return
                time.sleep(0.5)


_LOOP: Optional[FabricConsumerLoop] = None
_LOOP_LOCK = threading.Lock()


def get_loop() -> FabricConsumerLoop:
    global _LOOP
    if _LOOP is None:
        with _LOOP_LOCK:
            if _LOOP is None:
                _LOOP = FabricConsumerLoop()
    return _LOOP


def start_loop() -> None:
    get_loop().start()


def stop_loop() -> None:
    if _LOOP is not None:
        _LOOP.stop()