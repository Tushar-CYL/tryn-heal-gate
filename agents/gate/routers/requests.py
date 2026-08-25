"""
Gate request endpoint per doc §4.4.

  POST /gate/request     -> run the LangGraph and return the decision
  GET  /gate/decisions   -> list recent audit log rows
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query

from gate.agent import invoke as graph_invoke
from gate.schemas import GateRequestPayload, GateRequestResponse, DecisionRow
from gate.services import postgres


log = logging.getLogger("gate.routers.requests")

router = APIRouter(prefix="/gate", tags=["requests"])


@router.post("/request", response_model=GateRequestResponse)
def post_request(payload: GateRequestPayload) -> GateRequestResponse:
    initial = {
        "request_id": payload.request_id,
        "agent_id": payload.agent_id,
        "resource": payload.resource,
        "action": payload.action,
        "request_text": payload.request_text,
    }
    try:
        final = graph_invoke(initial)
    except Exception as exc:  # noqa: BLE001
        log.exception("graph invoke failed: %r", exc)
        raise HTTPException(status_code=500, detail=f"gate failed: {exc!r}")

    return GateRequestResponse(
        request_id=final.get("request_id", ""),
        decision=final.get("decision", "block"),
        risk_score=float(final.get("risk_score", 0.0) or 0.0),
        reasons=list(final.get("decision_reasons", []) or []),
        opa_result=final.get("opa_result"),
        llm_called=bool(final.get("llm_called", False)),
        semantic_flag=bool(final.get("semantic_flag", False)),
        drift_flag=bool(final.get("drift_flag", False)),
        collusion_flag=bool(final.get("collusion_flag", False)),
        otel_trace_id=final.get("otel_trace_id"),
    )


@router.get("/decisions", response_model=list[DecisionRow])
def list_decisions(
    agent_id: str | None = Query(default=None),
    decision: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
) -> list[DecisionRow]:
    rows = postgres.list_decisions(agent_id=agent_id, decision=decision, limit=limit)
    out: list[DecisionRow] = []
    for r in rows:
        out.append(
            DecisionRow(
                id=str(r.get("id", "")),
                request_id=str(r.get("request_id", "")),
                agent_id=str(r.get("agent_id", "")),
                resource=r.get("resource", ""),
                action=r.get("action", ""),
                decision=r.get("decision", ""),
                risk_score=float(r.get("risk_score", 0.0) or 0.0),
                semantic_flag=bool(r.get("semantic_flag", False)),
                drift_flag=bool(r.get("drift_flag", False)),
                collusion_flag=bool(r.get("collusion_flag", False)),
                opa_result=r.get("opa_result"),
                llm_called=bool(r.get("llm_called", False)),
                created_at=str(r.get("created_at")) if r.get("created_at") else None,
            )
        )
    return out
