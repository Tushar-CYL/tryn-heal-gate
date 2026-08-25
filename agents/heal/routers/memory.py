"""Fix-memory search endpoint router for Tryn-Heal (doc §10.3)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from heal.embedding import encode
from heal.schemas import FixMemoryHit, FixMemorySearchResponse
from heal.services import qdrant


router = APIRouter(tags=["memory"])


class FixMemorySearchRequest(BaseModel):
    signature: str
    limit: int = 5


@router.post("/heal/memory/search", response_model=FixMemorySearchResponse)
def search_memory(req: FixMemorySearchRequest) -> FixMemorySearchResponse:
    if not req.signature.strip():
        raise HTTPException(status_code=400, detail="signature must not be empty")
    vec = encode(req.signature)
    hits = qdrant.search_fix_memory(vec, limit=req.limit)
    out = []
    for h in hits:
        payload = h.payload or {}
        fix_action = payload.get("fix_action") or {}
        out.append(FixMemoryHit(
            fix_memory_id=str(h.id),
            similarity=float(h.score),
            component_id=payload.get("component_id"),
            failure_category=payload.get("failure_category"),
            fix_action=fix_action,
            payload=payload,
        ))
    return FixMemorySearchResponse(query_signature=req.signature, hits=out)
