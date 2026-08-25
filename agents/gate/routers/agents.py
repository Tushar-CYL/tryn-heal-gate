"""
Agent registry endpoints per doc §4.4.

  POST /gate/agents/register     -> register a new agent
  GET  /gate/agents              -> list active agents
  GET  /gate/agents/{id}/profile -> fetch one agent
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException

from gate.embedding import encode
from gate.schemas import (
    AgentProfileResponse,
    RegisterAgentRequest,
    RegisterAgentResponse,
)
from gate.services import postgres, qdrant, vault


log = logging.getLogger("gate.routers.agents")

router = APIRouter(prefix="/gate/agents", tags=["agents"])


@router.post("/register", response_model=RegisterAgentResponse)
def register_agent(payload: RegisterAgentRequest) -> RegisterAgentResponse:
    agent_id = str(uuid.uuid4())
    purpose_vec_id = f"purpose::{agent_id}"

    # Embed the purpose text and upsert into Qdrant agent_purposes.
    vec = encode(payload.purpose_text)
    qdrant.upsert_purpose(
        agent_id=agent_id,
        vector=vec,
        payload={"name": payload.name, "purpose_text": payload.purpose_text},
    )

    # Insert into PG.
    try:
        pg_id = postgres.insert_agent(
            agent_id=agent_id,
            name=payload.name,
            owner_email=payload.owner_email,
            purpose_text=payload.purpose_text,
            purpose_vec_id=purpose_vec_id,
            baseline_vec_id=None,
            allowed_resources=payload.allowed_resources,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("register_agent failed: %r", exc)
        raise HTTPException(status_code=500, detail=f"failed to register agent: {exc!r}")

    log.info("registered agent %s with purpose_vec_id %s", pg_id, purpose_vec_id)

    # Phase 8 — issue an mTLS client certificate via Vault PKI. The cert
    # is delivered to the registering team and used for every subsequent
    # request. Best-effort: if Vault is unreachable in dev, the agent is
    # still registered (it can be re-issued later via the admin API).
    client_cert: dict | None = None
    try:
        client_cert = vault.issue_agent_certificate(pg_id)
        # Persist the cert serial for revocation later.
        try:
            postgres.set_mtls_cert_id(pg_id, client_cert.get("serial_number", ""))
        except Exception as exc:  # noqa: BLE001
            log.warning("set_mtls_cert_id(%s) failed: %r", pg_id, exc)
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "issue_agent_certificate(%s) failed — agent registered without cert: %r",
            pg_id,
            exc,
        )

    return RegisterAgentResponse(
        agent_id=pg_id,
        purpose_vector_id=purpose_vec_id,
        client_certificate=(client_cert or {}).get("certificate"),
        client_private_key=(client_cert or {}).get("private_key"),
        issuing_ca=(client_cert or {}).get("issuing_ca"),
        cert_serial=(client_cert or {}).get("serial_number"),
        cert_ttl=(client_cert or {}).get("ttl"),
    )


@router.get("", response_model=list[AgentProfileResponse])
def list_agents() -> list[AgentProfileResponse]:
    rows = postgres.list_agents()
    out: list[AgentProfileResponse] = []
    for r in rows:
        out.append(_to_profile(r))
    return out


@router.get("/{agent_id}/profile", response_model=AgentProfileResponse)
def get_agent_profile(agent_id: str) -> AgentProfileResponse:
    row = postgres.get_agent(agent_id)
    if row is None:
        raise HTTPException(status_code=404, detail="agent not found")
    return _to_profile(row)


def _to_profile(row: dict[str, Any]) -> AgentProfileResponse:
    return AgentProfileResponse(
        id=str(row.get("id")),
        name=row.get("name", ""),
        status=row.get("status", "unknown"),
        purpose_text=row.get("purpose_text", ""),
        purpose_vec_id=row.get("purpose_vec_id"),
        allowed_resources=list(row.get("allowed_resources") or []),
        roles=list(row.get("roles") or []),
        trust_score=float(row.get("trust_score", 1.0) or 1.0),
        owner_email=row.get("owner_email", "") or "",
        created_at=str(row.get("created_at")) if row.get("created_at") else None,
        updated_at=str(row.get("updated_at")) if row.get("updated_at") else None,
    )
