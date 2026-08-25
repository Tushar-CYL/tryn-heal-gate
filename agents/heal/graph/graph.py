"""
In-memory dependency graph (NetworkX directed graph) for Tryn-Heal.

Doc §5.3 — the graph is built from OTel data-flow spans, edges are pruned
after `observer_stale_after_seconds`, the serialized form is cached in Redis
under `tryn:heal:graph`, and snapshots are checkpointed to PostgreSQL every
`observer_snapshot_interval_seconds`.

Public surface (used by both the agent and the observer):
  - DependencyGraph.add_edge(source, target, data_type, ts, volume)
  - DependencyGraph.predecessors(component_id) -> set[str]
  - DependencyGraph.successors(component_id) -> set[str]
  - DependencyGraph.blast_radius(component_id, max_hops) -> set[str]
  - DependencyGraph.prune(now_ts, stale_after_seconds) -> int
  - DependencyGraph.to_dict() / DependencyGraph.from_dict()
"""

from __future__ import annotations

import json
import time
from typing import Any, Iterable, Optional

import networkx as nx

from heal.config import SETTINGS


class DependencyGraph:
    """A directed dependency graph with edge timestamps + auto-pruning."""

    def __init__(self) -> None:
        self._g: nx.DiGraph = nx.DiGraph()

    # ----- construction --------------------------------------------------

    def add_edge(
        self,
        source: str,
        target: str,
        data_type: Optional[str] = None,
        ts: Optional[float] = None,
        volume: int = 1,
    ) -> None:
        if ts is None:
            ts = time.time()
        if self._g.has_edge(source, target):
            self._g[source][target]["last_seen"] = ts
            self._g[source][target]["transfer_volume"] += int(volume)
            if data_type is not None:
                self._g[source][target]["data_type"] = data_type
        else:
            self._g.add_edge(
                source,
                target,
                data_type=data_type,
                last_seen=ts,
                transfer_volume=int(volume),
            )
        # Make sure nodes exist even if seen only as source/target.
        for nid in (source, target):
            if not self._g.has_node(nid):
                self._g.add_node(nid, first_seen=ts)

    def add_node(self, node_id: str, **attrs: Any) -> None:
        if not self._g.has_node(node_id):
            self._g.add_node(node_id, first_seen=time.time(), **attrs)
        else:
            self._g.nodes[node_id].update(attrs)

    # ----- queries -------------------------------------------------------

    def predecessors(self, component_id: str) -> set[str]:
        if component_id not in self._g:
            return set()
        return set(self._g.predecessors(component_id))

    def successors(self, component_id: str) -> set[str]:
        if component_id not in self._g:
            return set()
        return set(self._g.successors(component_id))

    def blast_radius(self, component_id: str, max_hops: Optional[int] = None) -> set[str]:
        """All nodes within `max_hops` outgoing hops, EXCLUDING `component_id` itself."""
        if max_hops is None:
            max_hops = SETTINGS.blast_radius_max_hops
        if component_id not in self._g:
            return set()
        seen: set[str] = set()
        frontier: set[str] = set(self._g.successors(component_id))
        for _ in range(max_hops):
            new: set[str] = set()
            for n in frontier:
                if n == component_id:
                    continue
                if n not in seen:
                    seen.add(n)
                    new.update(self._g.successors(n))
            if not (new - seen):
                break
            frontier = new
        return seen

    def has_node(self, component_id: str) -> bool:
        return self._g.has_node(component_id)

    def node_count(self) -> int:
        return self._g.number_of_nodes()

    def edge_count(self) -> int:
        return self._g.number_of_edges()

    # ----- maintenance ---------------------------------------------------

    def prune(self, now_ts: Optional[float] = None, stale_after_seconds: Optional[int] = None) -> int:
        if now_ts is None:
            now_ts = time.time()
        if stale_after_seconds is None:
            stale_after_seconds = SETTINGS.observer_stale_after_seconds
        cutoff = now_ts - int(stale_after_seconds)
        stale = [
            (u, v)
            for u, v, data in self._g.edges(data=True)
            if data.get("last_seen", now_ts) < cutoff
        ]
        self._g.remove_edges_from(stale)
        # Drop isolated nodes too.
        isolated = [n for n in list(self._g.nodes) if self._g.degree(n) == 0]
        self._g.remove_nodes_from(isolated)
        return len(stale)

    # ----- serialization -------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [
                {"id": n, **self._g.nodes[n]} for n in self._g.nodes
            ],
            "edges": [
                {
                    "source": u,
                    "target": v,
                    "data_type": d.get("data_type"),
                    "transfer_volume": int(d.get("transfer_volume", 0)),
                    "last_seen": float(d.get("last_seen", 0.0)),
                }
                for u, v, d in self._g.edges(data=True)
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DependencyGraph":
        dg = cls()
        for n in data.get("nodes") or []:
            nid = n.get("id")
            if nid:
                dg.add_node(nid, **{k: v for k, v in n.items() if k != "id"})
        for e in data.get("edges") or []:
            src = e.get("source")
            tgt = e.get("target")
            if src and tgt:
                dg.add_edge(
                    src,
                    tgt,
                    data_type=e.get("data_type"),
                    ts=e.get("last_seen"),
                    volume=e.get("transfer_volume", 1),
                )
        return dg

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)

    @classmethod
    def from_json(cls, raw: str) -> "DependencyGraph":
        return cls.from_dict(json.loads(raw))


def load_from_cache() -> Optional[DependencyGraph]:
    """Return the graph from Redis cache, or None if missing or unreachable.

    Cache failures are best-effort; the agent must never crash because Redis
    is slow or down — the agent can rebuild from PG snapshots or from a fresh
    observer tick instead.
    """
    from heal.services import redis_client as r

    try:
        raw = r.graph_cache_get()
    except Exception:  # noqa: BLE001
        return None
    if not raw:
        return None
    try:
        return DependencyGraph.from_dict(raw)
    except Exception:  # noqa: BLE001
        return None


def save_to_cache(graph: DependencyGraph) -> None:
    """Write the graph to Redis with the configured TTL. Best-effort."""
    from heal.services import redis_client as r

    try:
        r.graph_cache_put(graph.to_dict())
    except Exception:  # noqa: BLE001
        pass
