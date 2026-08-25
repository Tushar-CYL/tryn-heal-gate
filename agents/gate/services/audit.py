"""
Audit log writer for Tryn-Gate.

Wraps the gate_audit_log INSERT. Called from the approve/block/escalate-final
nodes. The audit log is immutable at the role layer (tryn has no UPDATE/DELETE
privilege per migration 001).
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from gate.services import postgres

log = logging.getLogger("gate.audit")


def write_decision(
    request_id: str,
    agent_id: str,
    resource: str,
    action: str,
    request_text: Optional[str],
    decision: str,
    risk_score: float,
    semantic_flag: bool,
    drift_flag: bool,
    collusion_flag: bool,
    opa_result: Optional[str],
    llm_called: bool,
    approver_email: Optional[str] = None,
    scope: Optional[dict[str, Any]] = None,
    time_box_min: Optional[int] = None,
    otel_trace_id: Optional[str] = None,
) -> str:
    """Insert a decision record into gate_audit_log. Returns the new UUID."""
    try:
        return postgres.insert_audit_log(
            request_id=request_id,
            agent_id=agent_id,
            resource=resource,
            action=action,
            request_text=request_text,
            decision=decision,
            risk_score=risk_score,
            semantic_flag=semantic_flag,
            drift_flag=drift_flag,
            collusion_flag=collusion_flag,
            opa_result=opa_result,
            llm_called=llm_called,
            approver_email=approver_email,
            scope=scope,
            time_box_min=time_box_min,
            otel_trace_id=otel_trace_id,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("audit log write failed: %r", exc)
        return ""