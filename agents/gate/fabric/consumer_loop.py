"""
Background consumer loop for Tryn-Gate (Phase 4 / doc §6.3).

Polls three topics in a single daemon thread:
  - tryn.heal.resolutions      — every completed heal cycle
  - tryn.heal.degraded         — components entering isolated state
  - tryn.causal.signals        — filtered to `target=gate`

Each poll cycle:
  1. Reads up to N messages from each topic via the helpers in
     consumer.py (assign+seek+poll, no consumer-group coordination).
  2. Calls the right handler from signal_handlers / registers signals in
     signal_state so the agent's risk-scoring path sees them.
  3. Sleeps `poll_interval_seconds` (default 5s) before the next cycle.

Also starts signal_state.start_expiry_loop on a separate daemon thread —
it walks active signals every 60s and reverts any whose expires_at has
passed.

Wiring: started/stopped from agents/gate/main.py on FastAPI startup /
shutdown events.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Optional

from agents.gate.config import SETTINGS

from . import consumer, signal_handlers, signal_state


log = logging.getLogger("gate.fabric.consumer_loop")


class FabricConsumerLoop:
    """Threaded consumer + signal-expiry background loop."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._expiry_thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._group_id = f"tryn-gate-fabric-{int(time.time())}"

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="gate-fabric-consumer", daemon=True)
        self._thread.start()
        # Expiry loop on its own thread (separate stop_event would be tidier;
        # they share the same one to keep start/stop symmetric).
        self._expiry_thread = signal_state.start_expiry_loop(self._stop, signal_handlers.revert_for_signal)
        log.info("gate fabric consumer loop started (group_id=%s)", self._group_id)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)
            self._thread = None
        if self._expiry_thread:
            self._expiry_thread.join(timeout=2.0)
            self._expiry_thread = None
        log.info("gate fabric consumer loop stopped")

    # ------------------------------------------------------------------
    # Per-cycle poll (exposed for tests so they don't need a thread).
    # ------------------------------------------------------------------
    def poll_once(self) -> dict[str, int]:
        """Run one poll cycle across all topics. Returns counts per topic."""
        counts = {
            "resolutions": self._poll_topic(SETTINGS.redpanda_topic_resolutions, self._on_resolution),
            "degraded": self._poll_topic(SETTINGS.redpanda_topic_degraded, self._on_degraded),
            "causal_signals": self._poll_topic(
                SETTINGS.redpanda_topic_causal, self._on_causal_signal,
            ),
            # Phase 8 / R3 — auto-suspend on collusion: drain tryn.gate.flags
            # and act on collusion_detected by suspending involved agents.
            "flags": self._poll_topic(SETTINGS.redpanda_topic_flags, self._on_flag),
        }
        return counts

    def _poll_topic(self, topic: str, handler) -> int:
        """Drain the tail of `topic` via consumer.consume_messages and call handler on each."""
        # Only read what hasn't been seen. Without group coordination we read
        # the most recent N messages each cycle — handlers are idempotent so
        # duplicates are harmless within the window.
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

    # ------------------------------------------------------------------
    # Per-topic handlers.
    # ------------------------------------------------------------------
    def _on_resolution(self, msg: dict[str, Any]) -> None:
        log.debug(
            "heal resolution received: healing_id=%s component=%s success=%s",
            msg.get("healing_id"), msg.get("component_id"), msg.get("success"),
        )

    def _on_degraded(self, msg: dict[str, Any]) -> None:
        log.debug(
            "heal degraded received: component=%s state=%s",
            msg.get("component_id"), msg.get("state"),
        )

    def _on_causal_signal(self, msg: dict[str, Any]) -> None:
        # Only process signals targeting gate.
        if msg.get("target") != "gate":
            return
        sid = msg.get("signal_id") or ""
        # Idempotency: if already registered, skip the apply step.
        existing = signal_state.active()
        if any(s.get("signal_id") == sid for s in existing):
            return
        signal_state.register(msg)
        signal_handlers.apply(msg)

    def _on_flag(self, msg: dict[str, Any]) -> None:
        """Handle a high-priority flag event from Gate's collusion detector.

        For signal_type=collusion_detected, the message payload includes a
        list of `agents_involved`. We flip each agent's status to
        'suspended' in PostgreSQL and revoke its mTLS cert via Vault.
        Other signal types are logged and ignored — the auto-suspend
        scope is collusion only.
        """
        signal_type = msg.get("signal_type", "")
        if signal_type != "collusion_detected":
            log.debug("ignoring flag signal_type=%s", signal_type)
            return
        agents_involved = msg.get("agents_involved") or []
        reason = msg.get("reason", "collusion_detected")
        flag_id = msg.get("flag_id", "")
        if not agents_involved:
            log.warning("collusion flag %s arrived with empty agents_involved", flag_id)
            return
        try:
            from services import postgres
        except ImportError:
            postgres = None  # type: ignore[assignment]
        suspended = []
        for agent_id in agents_involved:
            try:
                if postgres is not None:
                    ok = postgres.suspend_agent(
                        agent_id=agent_id,
                        reason=f"collusion:{flag_id}:{reason}",
                        revoked_by="auto-suspend-consumer",
                    )
                    if ok:
                        suspended.append(agent_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("auto-suspend failed for %s: %r", agent_id, exc)
        if suspended:
            log.warning(
                "auto-suspended agents %s due to collusion flag %s",
                suspended, flag_id,
            )
            # Publish the suspension event so UI/Slack/Heal see it in real
            # time. The publisher wraps a kafka producer; failures here
            # are best-effort and don't block the suspend.
            try:
                from . import publisher
                publisher.publish(
                    SETTINGS.redpanda_topic_decisions,
                    {
                        "decision": "auto_suspended",
                        "agents_involved": suspended,
                        "flag_id": flag_id,
                        "reason": reason,
                    },
                    key="auto-suspend",
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("publish auto-suspend decision failed: %r", exc)

    # ------------------------------------------------------------------
    # The loop.
    # ------------------------------------------------------------------
    def _loop(self) -> None:
        interval = 5.0  # seconds between cycles
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception as exc:  # noqa: BLE001
                log.warning("consumer poll cycle failed: %r", exc)
            # Sleep in short increments so stop() is responsive.
            for _ in range(int(interval * 2)):
                if self._stop.is_set():
                    return
                time.sleep(0.5)


_LOOP: Optional[FabricConsumerLoop] = None
_LOOP_LOCK = threading.Lock()


def get_loop() -> FabricConsumerLoop:
    """Process-global singleton — started once from main.py."""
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