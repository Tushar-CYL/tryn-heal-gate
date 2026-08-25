"""Graph endpoint router for Tryn-Heal (doc §10.3)."""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException

from heal.graph import DependencyGraph, load_from_cache
from heal.schemas import ComponentGraphView, DependencyGraph as DGSchema, GraphEdge, GraphNode
from heal.services import postgres as _pg


router = APIRouter(tags=["graph"])


@router.get("/heal/graph", response_model=DGSchema)
def full_graph() -> DGSchema:
    g = load_from_cache() or DependencyGraph()
    data = g.to_dict()
    nodes = [
        GraphNode(component_id=n["id"], name=n.get("name"), component_type=n.get("component_type"))
        for n in data.get("nodes", [])
    ]
    edges = [
        GraphEdge(
            source=e["source"],
            target=e["target"],
            data_type=e.get("data_type"),
            transfer_volume=int(e.get("transfer_volume", 0)),
            last_seen=str(e.get("last_seen", "")),
        )
        for e in data.get("edges", [])
    ]
    return DGSchema(nodes=nodes, edges=edges, generated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


@router.get("/heal/graph/{component_id}", response_model=ComponentGraphView)
def component_graph(component_id: str) -> ComponentGraphView:
    g = load_from_cache() or DependencyGraph()
    if not g.has_node(component_id):
        raise HTTPException(status_code=404, detail=f"component {component_id!r} not in graph")
    preds = sorted(g.predecessors(component_id))
    succs = sorted(g.successors(component_id))
    blast = sorted(g.blast_radius(component_id))
    active = next((s["healing_id"] for s in _pg.list_active_healings() if s.get("component_id") == component_id), None)
    return ComponentGraphView(
        component_id=component_id,
        predecessors=preds,
        successors=succs,
        blast_radius=blast,
        active_healing_id=active,
    )
