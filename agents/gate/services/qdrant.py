"""
Qdrant client for Tryn-Gate.

Two collections (per doc §9.2):
  - agent_purposes: purpose text vectors (one per agent, used for semantic intent)
  - agent_baselines: behavioral baseline vectors (one per agent, EMA-updated)

Both collections are 1024-dim cosine. Already created by `init-qdrant.sh`.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from gate.config import SETTINGS


log = logging.getLogger("gate.qdrant")


_CLIENT: QdrantClient | None = None


def get_client() -> QdrantClient:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = QdrantClient(host=SETTINGS.qdrant_host, port=SETTINGS.qdrant_port, timeout=10.0)
    return _CLIENT


def health_check() -> bool:
    try:
        return bool(get_client().get_collections())
    except Exception as exc:  # noqa: BLE001
        log.warning("qdrant health check failed: %r", exc)
        return False


def _ensure_collection(name: str) -> None:
    """Create collection if missing. Idempotent."""
    client = get_client()
    if any(c.name == name for c in client.get_collections().collections):
        return
    client.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=SETTINGS.embedding_dim, distance=Distance.COSINE),
    )


def ensure_collections() -> None:
    """Idempotently create both agent collections."""
    _ensure_collection("agent_purposes")
    _ensure_collection("agent_baselines")


# ---------------------------------------------------------------------------
# Purpose vectors
# ---------------------------------------------------------------------------


def upsert_purpose(agent_id: str, vector: np.ndarray, payload: dict[str, Any]) -> str:
    """Upsert an agent's purpose vector. Returns the Qdrant point ID."""
    pid = payload.get("purpose_vec_id") or str(uuid.uuid4())
    client = get_client()
    client.upsert(
        collection_name="agent_purposes",
        points=[PointStruct(id=pid, vector=vector.tolist(), payload={**payload, "agent_id": agent_id})],
    )
    return pid


def search_purpose(agent_id: str, vector: np.ndarray, limit: int = 1) -> list[Any]:
    """Search the agent's purpose vector and return top-k points for the agent."""
    client = get_client()
    # Use a filter to restrict to this agent's vector (each agent has one).
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    return client.query_points(
        collection_name="agent_purposes",
        query=vector.tolist(),
        query_filter=Filter(must=[FieldCondition(key="agent_id", match=MatchValue(value=agent_id))]),
        limit=limit,
        with_payload=True,
    ).points


# ---------------------------------------------------------------------------
# Behavioral baseline (EMA-updated)
# ---------------------------------------------------------------------------


def upsert_baseline(agent_id: str, vector: np.ndarray, alpha: float = 0.05) -> str:
    """EMA-update the agent's baseline vector. Returns the baseline point ID.

    `alpha` is the weight of the new sample. 0.05 means we move the baseline
    5% toward the new vector on each update (so it adapts slowly to legitimate
    drift but is not blown off by a single odd request).
    """
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    client = get_client()
    # Look up the existing baseline (if any)
    existing = client.scroll(
        collection_name="agent_baselines",
        scroll_filter=Filter(must=[FieldCondition(key="agent_id", match=MatchValue(value=agent_id))]),
        limit=1,
        with_vectors=True,
        with_payload=True,
    )
    points = existing[0]
    pid: str
    if points:
        old = np.asarray(points[0].vector, dtype=np.float32)
        merged = (1 - alpha) * old + alpha * vector
        pid = str(points[0].id)
    else:
        merged = vector
        pid = str(uuid.uuid4())

    client.upsert(
        collection_name="agent_baselines",
        points=[PointStruct(id=pid, vector=merged.tolist(), payload={"agent_id": agent_id})],
    )
    return pid


def search_baseline(agent_id: str, vector: np.ndarray) -> float:
    """Return cosine similarity to the agent's baseline. 1.0 = identical."""
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    client = get_client()
    hits = client.query_points(
        collection_name="agent_baselines",
        query=vector.tolist(),
        query_filter=Filter(must=[FieldCondition(key="agent_id", match=MatchValue(value=agent_id))]),
        limit=1,
        with_payload=False,
    ).points
    if not hits:
        return 1.0  # No baseline yet → assume no drift.
    return float(hits[0].score)