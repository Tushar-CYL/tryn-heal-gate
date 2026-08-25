"""
Qdrant connectivity + collection + vector roundtrip tests.
Verifies the 3 collections from doc §9.2 exist with 1024-dim Cosine vectors.
"""

import os
import time
import pytest
from qdrant_client import QdrantClient
from qdrant_client.http import models

QDRANT_URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")

EXPECTED_COLLECTIONS = ["agent_purposes", "agent_baselines", "fix_memory"]
EXPECTED_VECTOR_SIZE = 1024


@pytest.fixture
def client():
    # Qdrant 1.9 has slow first-request performance on low-memory docker
    # hosts (collections list can take >10s under memory pressure).
    return QdrantClient(url=QDRANT_URL, timeout=30)


def test_qdrant_reachable(client):
    info = client.get_collections()
    # Qdrant returns a CollectionsResponse; just ensure no error
    assert info is not None


@pytest.mark.parametrize("name", EXPECTED_COLLECTIONS)
def test_collection_exists(client, name):
    collections = {c.name for c in client.get_collections().collections}
    assert name in collections, f"Collection {name!r} missing. Found: {collections}"


@pytest.mark.parametrize("name", EXPECTED_COLLECTIONS)
def test_collection_vector_config(client, name):
    info = client.get_collection(collection_name=name)
    vectors = info.config.params.vectors
    if hasattr(vectors, "size"):
        # Single vector config
        assert vectors.size == EXPECTED_VECTOR_SIZE, f"{name}: expected size {EXPECTED_VECTOR_SIZE}, got {vectors.size}"
        assert vectors.distance == models.Distance.COSINE
    else:
        # Named vectors — shouldn't happen in our config
        pytest.fail(f"{name} has named vectors, expected single vector config")


def test_vector_upsert_and_search_roundtrip(client):
    """Insert a 1024-dim vector into fix_memory and retrieve it."""
    import uuid
    # Use a UUID-based payload marker so we can filter search results to ours
    # even if other test runs left vectors in the shared collection.
    marker = str(uuid.uuid4())
    point_id = str(uuid.uuid4())

    vector = [0.001] * EXPECTED_VECTOR_SIZE
    vector[0] = 0.5  # distinguish it

    client.upsert(
        collection_name="fix_memory",
        points=[
            models.PointStruct(
                id=point_id,
                vector=vector,
                payload={
                    "failure_category": "transient_failure",
                    "component_id": "tryn-test",
                    "pipeline_id": "tryn-test-pipeline",
                    "rca_summary": "Test insert",
                    "fix_action": {"action_type": "restart_component"},
                    "success": True,
                    "created_at": "2026-07-31T00:00:00Z",
                    "tryn_test_marker": marker,
                },
            )
        ],
    )

    # Search filtered to our marker so leftover vectors from prior runs
    # don't win the nearest-neighbor slot.
    time.sleep(0.5)  # Qdrant indexing is near-realtime
    hits = client.query_points(
        collection_name="fix_memory",
        query=vector,
        limit=10,
        query_filter=models.Filter(
            must=[
                models.FieldCondition(
                    key="tryn_test_marker",
                    match=models.MatchValue(value=marker),
                ),
            ],
        ),
    ).points
    assert len(hits) == 1, f"expected exactly 1 hit (ours), got {len(hits)}: {hits}"
    assert hits[0].id == point_id
    assert hits[0].score > 0.999, f"expected near-perfect cosine sim, got {hits[0].score}"

    # Clean up
    client.delete(collection_name="fix_memory", points_selector=models.PointIdsList(points=[point_id]))
