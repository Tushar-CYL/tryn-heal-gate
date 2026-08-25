"""History endpoint router for Tryn-Heal (doc §10.3)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query

from heal.schemas import HealingRecord
from heal.services import postgres as _pg


router = APIRouter(tags=["history"])


@router.get("/heal/history", response_model=list[HealingRecord])
def list_history(
    component_id: Optional[str] = None,
    pipeline_id: Optional[str] = None,
    success: Optional[bool] = None,
    failure_category: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
) -> list[HealingRecord]:
    rows = _pg.list_healing_records(
        component_id=component_id,
        pipeline_id=pipeline_id,
        success=success,
        failure_category=failure_category,
        limit=limit,
    )
    return [
        HealingRecord(
            healing_id=r["healing_id"],
            component_id=r["component_id"],
            pipeline_id=r["pipeline_id"],
            failure_category=r.get("failure_category"),
            rca_summary=r.get("rca_summary"),
            fix_action=r.get("fix_action"),
            fix_memory_id=r.get("fix_memory_id"),
            simulation_pass=bool(r.get("simulation_pass", False)),
            success=bool(r.get("success", False)),
            duration_ms=int(r.get("duration_ms", 0)),
            before_snapshot=r.get("before_snapshot"),
            otel_trace_id=r.get("otel_trace_id"),
            created_at=str(r["created_at"]),
        )
        for r in rows
    ]
