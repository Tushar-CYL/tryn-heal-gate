"""
Pydantic schemas for the FastAPI gateway.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class RegisterAgentRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    purpose_text: str = Field(..., min_length=1)
    allowed_resources: list[str] = Field(default_factory=list)
    owner_email: str = Field("", max_length=320)
    roles: list[str] = Field(default_factory=lambda: ["tryn-agent"])
    metadata: dict[str, Any] = Field(default_factory=dict)


class RegisterAgentResponse(BaseModel):
    agent_id: str
    purpose_vector_id: str
    # Phase 8 — mTLS client cert issued by Vault PKI at registration.
    # The registering team installs certificate + private_key as their
    # TLS client identity for all subsequent calls to Gate.
    client_certificate: Optional[str] = None
    client_private_key: Optional[str] = None
    issuing_ca: Optional[str] = None
    cert_serial: Optional[str] = None
    cert_ttl: Optional[str] = None


class GateRequestPayload(BaseModel):
    agent_id: str
    resource: str
    action: str
    request_text: str
    request_id: Optional[str] = None


class GateRequestResponse(BaseModel):
    request_id: str
    decision: str
    risk_score: float
    reasons: list[str] = Field(default_factory=list)
    opa_result: Optional[str] = None
    llm_called: bool = False
    semantic_flag: bool = False
    drift_flag: bool = False
    collusion_flag: bool = False
    otel_trace_id: Optional[str] = None


class AgentProfileResponse(BaseModel):
    id: str
    name: str
    status: str
    purpose_text: str
    purpose_vec_id: Optional[str] = None
    allowed_resources: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    trust_score: float
    owner_email: str = ""
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class DecisionRow(BaseModel):
    id: str
    request_id: str
    agent_id: str
    resource: str
    action: str
    decision: str
    risk_score: float
    semantic_flag: bool
    drift_flag: bool
    collusion_flag: bool
    opa_result: Optional[str] = None
    llm_called: bool
    created_at: Optional[str] = None


class ApproveRequest(BaseModel):
    approver_email: str = Field(..., min_length=1)
    notes: str = ""


class RejectRequest(BaseModel):
    approver_email: str = Field(..., min_length=1)
    notes: str = ""


class ApproveResponse(BaseModel):
    request_id: str
    decision: str
    scope: dict[str, Any] = Field(default_factory=dict)
    time_box_min: int
    otel_trace_id: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    # Phase 6 — widened to ``dict[str, object]`` so the litellm check can
    # carry a nested dict (status + provider) alongside the other
    # components' string verdicts. Backward-compatible: a plain "ok"
    # string for postgres / qdrant / redis / opa still works.
    checks: dict[str, object] = {}
