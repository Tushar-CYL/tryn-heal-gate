"""
Pydantic request/response models for Tryn-Heal.

All endpoint payloads conform to doc §10.3. Healing IDs are UUID v4 strings.
Timestamps are ISO 8601 UTC.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Failure webhook (doc §10.3)
# ---------------------------------------------------------------------------

FailureCategory = Literal[
    "transient",
    "resource_exhaustion",
    "config_drift",
    "code_regression",
    "data_schema_change",
    "dependency_failure",
    "network_partition",
    "unknown",
]


class FailureEvent(BaseModel):
    """A pipeline component failure report — webhook payload shape."""

    component_id: str = Field(..., description="Component ID registered in pipeline_components")
    pipeline_id: str = Field(..., description="Owning pipeline ID")
    error_message: str = Field("", description="Raw error message from the failing component")
    error_class: str = Field("", description="Exception class name, if any")
    timestamp: Optional[str] = Field(None, description="ISO 8601 failure timestamp (UTC)")
    metadata: dict[str, Any] = Field(default_factory=dict)


class FailureAck(BaseModel):
    """Immediate response from the webhook — the healing runs async in the LangGraph."""

    healing_id: str
    component_id: str
    status: Literal["healing_started"] = "healing_started"


# ---------------------------------------------------------------------------
# Healing status (doc §10.3)
# ---------------------------------------------------------------------------

StageName = Literal[
    "received",
    "isolated",
    "graph_queried",
    "rca_done",
    "simulated",
    "fix_applied",
    "drained",
    "verified",
    "memory_written",
    "completed",
    "failed",
    "escalated",
]


class HealingStatus(BaseModel):
    healing_id: str
    component_id: str
    pipeline_id: str
    stage: StageName
    decision: Optional[str] = None  # final decision: resolved / rolled_back / escalated
    failure_category: Optional[FailureCategory] = None
    rca_summary: Optional[str] = None
    fix_action: Optional[dict[str, Any]] = None
    risk_score: Optional[float] = None
    started_at: str
    updated_at: str
    elapsed_ms: int


# ---------------------------------------------------------------------------
# Graph (doc §10.3)
# ---------------------------------------------------------------------------


class GraphNode(BaseModel):
    component_id: str
    name: Optional[str] = None
    component_type: Optional[str] = None
    health: Literal["healthy", "degraded", "isolated", "failed", "healing"] = "healthy"


class GraphEdge(BaseModel):
    source: str
    target: str
    data_type: Optional[str] = None
    transfer_volume: int = 0
    last_seen: str


class DependencyGraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    generated_at: str


class ComponentGraphView(BaseModel):
    component_id: str
    predecessors: list[str]
    successors: list[str]
    blast_radius: list[str]
    active_healing_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Healing history (doc §10.3)
# ---------------------------------------------------------------------------


class HealingRecord(BaseModel):
    healing_id: str
    component_id: str
    pipeline_id: str
    failure_category: Optional[FailureCategory] = None
    rca_summary: Optional[str] = None
    fix_action: Optional[dict[str, Any]] = None
    fix_memory_id: Optional[str] = None
    simulation_pass: bool
    success: bool
    duration_ms: int
    before_snapshot: Optional[dict[str, Any]] = None
    otel_trace_id: Optional[str] = None
    created_at: str


# ---------------------------------------------------------------------------
# Fix memory search (doc §10.3)
# ---------------------------------------------------------------------------


class FixMemoryHit(BaseModel):
    fix_memory_id: str
    similarity: float
    component_id: Optional[str] = None
    failure_category: Optional[FailureCategory] = None
    fix_action: dict[str, Any]
    payload: dict[str, Any] = Field(default_factory=dict)


class FixMemorySearchResponse(BaseModel):
    query_signature: str
    hits: list[FixMemoryHit]
