"""
Qdrant client for Tryn-Heal.

The `fix_memory` collection stores one vector per successful healing cycle
(payload carries the full causal context). Doc §9.2.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from heal.config import SETTINGS


log = logging.getLogger("heal.qdrant")

_CLIENT: Optional[QdrantClient] = None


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
    client = get_client()
    if any(c.name == name for c in client.get_collections().collections):
        return
    client.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=SETTINGS.embedding_dim, distance=Distance.COSINE),
    )


def ensure_collections() -> None:
    _ensure_collection("fix_memory")


def upsert_fix_memory(vector: np.ndarray, payload: dict[str, Any], point_id: Optional[str] = None) -> str:
    """Upsert a fix-memory vector. Returns the Qdrant point ID.

    `payload` should include the causal context required for retrieval:
    component_id, pipeline_id, failure_category, rca_summary, fix_action,
    graph_state_hash, success, etc. (per doc §9.2).
    """
    pid = point_id or str(uuid.uuid4())
    get_client().upsert(
        collection_name="fix_memory",
        points=[PointStruct(id=pid, vector=vector.tolist(), payload=payload)],
    )
    return pid


def search_fix_memory(vector: np.ndarray, limit: int = 5) -> list[Any]:
    """Return the top-k similar past fixes for the supplied failure signature."""
    return get_client().query_points(
        collection_name="fix_memory",
        query=vector.tolist(),
        limit=limit,
        with_payload=True,
    ).points


def delete_fix_memory(point_id: str) -> None:
    try:
        get_client().delete(collection_name="fix_memory", points_selector=[point_id])
    except Exception as exc:  # noqa: BLE001
        log.warning("delete_fix_memory(%s) failed: %r", point_id, exc)
