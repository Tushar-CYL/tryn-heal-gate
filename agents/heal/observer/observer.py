"""
Background graph observer for Tryn-Heal.

Per doc §5.3 — runs on a configurable interval (default 30s), reads OTel
data-flow spans from Elasticsearch over the last `lookback_seconds`
(default 35s with 5s overlap), refreshes the NetworkX dependency graph,
prunes edges older than `stale_after_seconds` (default 300s), and writes
the serialized graph to Redis (TTL 120s). Every `snapshot_interval_seconds`
(default 600s) it also writes a checkpoint row to PostgreSQL.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from heal.config import SETTINGS
from heal.graph import DependencyGraph, load_from_cache, save_to_cache
from heal.services import elasticsearch_client, metrics, postgres


log = logging.getLogger("heal.observer")


class GraphObserver:
    """Threaded observer loop. Call `start()` once at service boot."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._last_snapshot_at: float = 0.0
        # Phase 4 — per-component override of the base observer interval.
        # When a causal signal of type `elevated_scrutiny` arrives from
        # Gate, signal_handlers writes component_id -> tightened interval
        # into this dict; tick() consumes it. signal_state.start_expiry_loop
        # removes the override when expires_at passes.
        self.component_interval_overrides: dict[str, int] = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="heal-observer", daemon=True)
        self._thread.start()
        log.info("observer started (interval=%ds)", SETTINGS.observer_interval_seconds)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)
            self._thread = None

    # One cycle of the loop, exposed for tests.
    def tick(self) -> dict[str, int]:
        """Run a single observer cycle. Returns counts for assertions."""
        now = time.time()
        # Phase 5 — wrap the cycle body so the Prometheus tick counter and
        # duration histogram get bumped (success or error). Metrics failures
        # never crash the loop.
        with metrics.time_observer_tick() as tick_state:
            start_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - SETTINGS.observer_lookback_seconds))
            end_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
            try:
                spans = elasticsearch_client.search_data_flow_spans(start_iso, end_iso)
                graph = load_from_cache() or DependencyGraph()
                edges_added = 0
                for sp in spans:
                    attrs = sp.get("attributes") or sp  # ES sources vary
                    src = attrs.get("tryn.data_flow.source") or sp.get("tryn.data_flow.source")
                    tgt = attrs.get("tryn.data_flow.target") or sp.get("tryn.data_flow.target")
                    if not src or not tgt:
                        continue
                    data_type = attrs.get("tryn.data_flow.data_type") or sp.get("tryn.data_flow.data_type")
                    try:
                        volume = int(attrs.get("tryn.data_flow.volume") or sp.get("tryn.data_flow.volume") or 1)
                    except (TypeError, ValueError):
                        volume = 1
                    ts_raw = sp.get("@timestamp") or attrs.get("@timestamp")
                    try:
                        from datetime import datetime, timezone
                        if isinstance(ts_raw, str):
                            ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")).timestamp()
                        else:
                            ts = now
                    except Exception:  # noqa: BLE001
                        ts = now
                    graph.add_edge(src, tgt, data_type=data_type, ts=ts, volume=volume)
                    edges_added += 1
                pruned = graph.prune(now_ts=now)
                save_to_cache(graph)
                # Phase 5 — publish graph-size gauges so the dashboard can
                # show "currently tracked components" without hitting
                # Postgres on every Prometheus scrape.
                metrics.set_graph_metrics(graph.node_count(), graph.edge_count())

                snapshot_written = 0
                if now - self._last_snapshot_at >= SETTINGS.observer_snapshot_interval_seconds:
                    try:
                        postgres.insert_graph_snapshot(graph.to_dict(), graph.node_count(), graph.edge_count())
                        self._last_snapshot_at = now
                        snapshot_written = 1
                    except Exception as exc:  # noqa: BLE001
                        log.warning("graph snapshot insert failed: %r", exc)

                tick_state["outcome"] = "success"
            except Exception as exc:  # noqa: BLE001
                tick_state["outcome"] = "error"
                log.warning("observer tick failed: %r", exc)
                return {
                    "spans_read": 0,
                    "edges_added": 0,
                    "edges_pruned": 0,
                    "nodes": 0,
                    "edges": 0,
                    "snapshot_written": 0,
                    "active_overrides": len(self.component_interval_overrides),
                }

        return {
            "spans_read": len(spans),
            "edges_added": edges_added,
            "edges_pruned": pruned,
            "nodes": graph.node_count(),
            "edges": graph.edge_count(),
            "snapshot_written": snapshot_written,
            "active_overrides": len(self.component_interval_overrides),
        }

    # Phase 4 — return the tightened interval for a component if an
    # elevated_scrutiny signal is active, else the base interval.
    def interval_for(self, component_id: str) -> int:
        return self.component_interval_overrides.get(
            component_id, SETTINGS.observer_interval_seconds
        )

    def has_override(self, component_id: str) -> bool:
        return component_id in self.component_interval_overrides

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001
                log.warning("observer tick failed: %r", exc)
            # Sleep in short increments so stop() is responsive.
            for _ in range(SETTINGS.observer_interval_seconds * 2):
                if self._stop.is_set():
                    return
                time.sleep(0.5)


_OBSERVER: Optional[GraphObserver] = None


def get_observer() -> GraphObserver:
    global _OBSERVER
    if _OBSERVER is None:
        _OBSERVER = GraphObserver()
    return _OBSERVER
