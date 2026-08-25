"""Status endpoint router for Tryn-Heal (doc §10.3)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from heal.schemas import HealingStatus
from heal.services import postgres as _pg


router = APIRouter(tags=["status"])


@router.get("/heal/status/{healing_id}", response_model=HealingStatus)
def get_status(healing_id: str) -> HealingStatus:
    s = _pg.get_status(healing_id)
    if s is None:
        # Try the persistent record (for already-completed cycles).
        rec = _pg.get_healing_record(healing_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="healing_id not found")
        return HealingStatus(
            healing_id=rec["healing_id"],
            component_id=rec["component_id"],
            pipeline_id=rec["pipeline_id"],
            stage="completed" if rec["success"] else "failed",
            decision="resolved" if rec["success"] else "rolled_back",
            failure_category=rec.get("failure_category"),
            rca_summary=rec.get("rca_summary"),
            fix_action=rec.get("fix_action"),
            started_at=str(rec["created_at"]),
            updated_at=str(rec["created_at"]),
            elapsed_ms=rec.get("duration_ms", 0),
        )
    started = float(s.get("started_at") or 0.0)
    updated = float(s.get("updated_at") or started)
    return HealingStatus(
        healing_id=s["healing_id"],
        component_id=s["component_id"],
        pipeline_id=s.get("pipeline_id", ""),
        stage=s.get("stage", "received"),
        decision=s.get("decision"),
        failure_category=s.get("failure_category"),
        rca_summary=s.get("rca_summary"),
        fix_action=s.get("fix_action"),
        started_at=str(started),
        updated_at=str(updated),
        elapsed_ms=int((updated - started) * 1000),
    )
