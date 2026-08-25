"""Pipeline component registry router for Tryn-Heal (doc §17.2).

POST /heal/components/register
  Body: { component_id, pipeline_id, name?, component_type, input_schema?, output_schema?, health_endpoint? }
  Returns: { component_id, id }

Seed/upsert a pipeline component so the dependency graph has it before
failures are reported. Without registration, components are inferred
purely from OTel traces by the background observer — this endpoint
gives explicit seeding for use cases like E2E tests and operator-driven
deployments.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from heal.services import postgres as _pg


log = logging.getLogger("heal.routers.components")

router = APIRouter(prefix="/heal", tags=["components"])


class ComponentRegisterRequest(BaseModel):
    """Request body for POST /heal/components/register."""

    component_id: str = Field(..., description="Stable component identifier (e.g. 'data-transformer-v2')")
    pipeline_id: str = Field(..., description="Owning pipeline ID")
    name: Optional[str] = Field(None, description="Human-readable component name")
    component_type: str = Field(..., description="extractor / transformer / loader / sink / generic")
    input_schema: dict[str, Any] = Field(default_factory=dict, description="JSON Schema describing the expected input")
    output_schema: dict[str, Any] = Field(default_factory=dict, description="JSON Schema describing the produced output")
    health_endpoint: Optional[str] = Field(None, description="HTTP URL for liveness/readiness probes")


class ComponentRegisterResponse(BaseModel):
    """Response body for POST /heal/components/register."""

    component_id: str
    id: str = Field(..., description="PostgreSQL row UUID (primary key of pipeline_components)")


@router.post("/components/register", response_model=ComponentRegisterResponse)
def register_component(payload: ComponentRegisterRequest) -> ComponentRegisterResponse:
    """Create-or-update a pipeline component record.

    The DB schema (see infra/migrations/001_initial_schema.sql) makes
    component_id the UNIQUE constraint, so this is an upsert. Idempotent
    — calling repeatedly with the same component_id returns the same row.
    """
    row_id = _pg.upsert_component(
        component_id=payload.component_id,
        pipeline_id=payload.pipeline_id,
        name=payload.name or payload.component_id,
        component_type=payload.component_type,
        input_schema=payload.input_schema,
        output_schema=payload.output_schema,
        health_endpoint=payload.health_endpoint,
    )
    return ComponentRegisterResponse(component_id=payload.component_id, id=row_id)
