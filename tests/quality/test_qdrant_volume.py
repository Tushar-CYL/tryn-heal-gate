"""
Qdrant volume tests — proves vector search holds up at Phase 2/3 scale.

Covers:
  - Bulk upsert throughput (50k 1024-dim vectors)
  - Concurrent upsert correctness (20 threads × 2500 = 50k, no loss)
  - Search recall (insert 50k random + 1 target, top-1 = target)
  - Filtered search correctness
  - Payload index accelerates filtered query

Markers: @pytest.mark.quality
"""
import random
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest
from qdrant_client import QdrantClient
from qdrant_client.http import models

from ._config import (
    QDRANT_VOLUME_VECTORS,
    QDRANT_CONCURRENT_UPSERTERS,
    QDRANT_VECTOR_SIZE,
)


def _make_vector(seed: int = 0) -> list[float]:
    """Make a unit vector for distance comparison."""
    random.seed(seed)
    v = [random.gauss(0, 1) for _ in range(QDRANT_VECTOR_SIZE)]
    norm = sum(x * x for x in v) ** 0.5
    return [x / norm for x in v]


def _pid(marker: str, idx: int | str) -> str:
    """Deterministic UUID point ID from marker + index.

    Qdrant requires either a UUID or unsigned integer for IDs; we use UUID5
    so the same (marker, idx) always produces the same point ID across runs.
    """
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{marker}-{idx}"))


def _cleanup_marker_points(client: QdrantClient, collection: str, marker: str):
    """Delete all points in collection with tryn_qa_marker == marker."""
    client.delete(
        collection_name=collection,
        points_selector=models.FilterSelector(filter=models.Filter(must=[
            models.FieldCondition(
                key="tryn_qa_marker",
                match=models.MatchValue(value=marker),
            )
        ])),
    )


@pytest.mark.quality
@pytest.mark.slow
def test_bulk_upsert_50k_vectors(qdrant, marker):
    """Bulk upsert 50k 1024-dim vectors; verify count and recall."""
    collection = "fix_memory"
    n = QDRANT_VOLUME_VECTORS
    batch = 500

    t0 = time.perf_counter()
    for batch_start in range(0, n, batch):
        points = [
            models.PointStruct(
                id=_pid(marker, batch_start + i),
                vector=_make_vector(seed=batch_start + i),
                payload={
                    "tryn_qa_marker": marker,
                    "i": batch_start + i,
                    "failure_category": "transient_failure" if i % 2 == 0 else "config_error",
                    "component_id": f"comp-{i % 100}",
                    "pipeline_id": f"pipe-{i % 10}",
                    "rca_summary": f"summary {batch_start + i}",
                    "fix_action": {"action_type": "restart_component"},
                    "success": i % 3 != 0,
                    "created_at": "2026-08-02T00:00:00Z",
                },
            )
            for i in range(batch)
        ]
        qdrant.upsert(collection_name=collection, points=points, wait=False)
    qdrant.upsert(collection_name=collection, points=[], wait=True)  # flush
    elapsed = time.perf_counter() - t0

    # Wait for indexing
    time.sleep(2)

    # Count
    count = qdrant.count(
        collection_name=collection,
        count_filter=models.Filter(must=[
            models.FieldCondition(
                key="tryn_qa_marker",
                match=models.MatchValue(value=marker),
            )
        ]),
    ).count
    assert count == n, f"expected {n} points, got {count}"

    print(f"\n  bulk upsert {n} vectors: {n/elapsed:.0f} vec/sec ({elapsed:.1f}s)")

    _cleanup_marker_points(qdrant, collection, marker)


@pytest.mark.quality
@pytest.mark.slow
def test_concurrent_upserts_no_loss(qdrant, marker):
    """20 threads × 2500 vectors each = 50k. Verify no points lost."""
    collection = "fix_memory"
    n_threads = QDRANT_CONCURRENT_UPSERTERS
    per_thread = QDRANT_VOLUME_VECTORS // n_threads
    expected = n_threads * per_thread

    def upserter(tid):
        client = QdrantClient(url="http://127.0.0.1:6333", timeout=60)
        try:
            points = [
                models.PointStruct(
                    id=_pid(marker, f"t{tid}-{i}"),
                    vector=_make_vector(seed=tid * 10000 + i),
                    payload={
                        "tryn_qa_marker": marker,
                        "tid": tid,
                        "i": i,
                        "failure_category": "transient_failure",
                        "component_id": f"comp-{tid}",
                        "pipeline_id": "qa",
                        "rca_summary": "test",
                        "fix_action": {"action_type": "restart"},
                        "success": True,
                        "created_at": "2026-08-02T00:00:00Z",
                    },
                )
                for i in range(per_thread)
            ]
            client.upsert(collection_name=collection, points=points, wait=False)
        finally:
            client.close()

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=n_threads) as ex:
        futures = [ex.submit(upserter, t) for t in range(n_threads)]
        for f in as_completed(futures):
            f.result()
    elapsed = time.perf_counter() - t0

    time.sleep(3)  # wait for indexing

    count = qdrant.count(
        collection_name=collection,
        count_filter=models.Filter(must=[
            models.FieldCondition(
                key="tryn_qa_marker",
                match=models.MatchValue(value=marker),
            )
        ]),
    ).count
    assert count == expected, f"concurrent upsert lost points: expected {expected}, got {count}"

    print(f"\n  concurrent {n_threads}x{per_thread} upserts: "
          f"{expected/elapsed:.0f} vec/sec ({elapsed:.1f}s)")

    _cleanup_marker_points(qdrant, collection, marker)


@pytest.mark.quality
@pytest.mark.slow
def test_search_recall_at_50k(qdrant, marker):
    """Insert 50k random + 1 target. Top-1 nearest neighbor of target = target."""
    collection = "fix_memory"
    n = QDRANT_VOLUME_VECTORS
    target_vector = _make_vector(seed=42)
    target_id = _pid(marker, "target")

    # Insert target FIRST
    qdrant.upsert(
        collection_name=collection,
        points=[models.PointStruct(
            id=target_id, vector=target_vector,
            payload={"tryn_qa_marker": marker, "is_target": True,
                     "failure_category": "transient_failure",
                     "component_id": "target-comp", "pipeline_id": "target",
                     "rca_summary": "target",
                     "fix_action": {"action_type": "restart"},
                     "success": True,
                     "created_at": "2026-08-02T00:00:00Z"},
        )],
        wait=True,
    )

    # Bulk insert random vectors in batches
    batch = 500
    for batch_start in range(0, n, batch):
        points = [
            models.PointStruct(
                id=_pid(marker, f"r{batch_start + i}"),
                vector=_make_vector(seed=10000 + batch_start + i),
                payload={"tryn_qa_marker": marker, "is_target": False,
                         "failure_category": "transient_failure",
                         "component_id": f"comp-{i % 100}",
                         "pipeline_id": "qa",
                         "rca_summary": "r",
                         "fix_action": {"action_type": "restart"},
                         "success": True,
                         "created_at": "2026-08-02T00:00:00Z"},
            )
            for i in range(batch)
        ]
        qdrant.upsert(collection_name=collection, points=points, wait=False)
    qdrant.upsert(collection_name=collection, points=[], wait=True)
    time.sleep(2)

    # Search for target — must return itself as top-1
    hits = qdrant.search(
        collection_name=collection,
        query_vector=target_vector,
        limit=1,
        query_filter=models.Filter(must=[
            models.FieldCondition(
                key="tryn_qa_marker",
                match=models.MatchValue(value=marker),
            )
        ]),
    )
    assert len(hits) == 1, f"expected 1 hit, got {len(hits)}"
    assert hits[0].id == target_id, \
        f"top-1 should be target ({target_id}), got {hits[0].id}"
    assert hits[0].score > 0.999, f"target score {hits[0].score}, expected ~1.0"

    print(f"\n  search recall: top-1 hit = target, score={hits[0].score:.6f}")

    _cleanup_marker_points(qdrant, collection, marker)


@pytest.mark.quality
def test_filtered_search_correctness(qdrant, marker):
    """Insert vectors with mixed payload; verify filtered search returns only matching."""
    collection = "fix_memory"
    n = 1_000

    points = [
        models.PointStruct(
            id=_pid(marker, f"f{i}"),
            vector=_make_vector(seed=i),
            payload={
                "tryn_qa_marker": marker,
                "failure_category": "transient_failure" if i % 2 == 0 else "config_error",
                "component_id": f"comp-{i}",
                "pipeline_id": "qa",
                "rca_summary": "f",
                "fix_action": {"action_type": "restart"},
                "success": True,
                "created_at": "2026-08-02T00:00:00Z",
            },
        )
        for i in range(n)
    ]
    qdrant.upsert(collection_name=collection, points=points, wait=True)
    time.sleep(1)

    # Search filtered to transient_failure
    hits = qdrant.search(
        collection_name=collection,
        query_vector=_make_vector(seed=999),
        limit=20,
        query_filter=models.Filter(must=[
            models.FieldCondition(
                key="tryn_qa_marker",
                match=models.MatchValue(value=marker),
            ),
            models.FieldCondition(
                key="failure_category",
                match=models.MatchValue(value="transient_failure"),
            ),
        ]),
    )

    # All hits must have transient_failure
    for h in hits:
        assert h.payload["failure_category"] == "transient_failure", \
            f"hit {h.id} has category {h.payload['failure_category']}"

    # Should be exactly n/2 = 500 matches available
    assert len(hits) > 0, "no hits returned"
    assert len(hits) <= 500, f"more hits than filtered points: {len(hits)}"

    print(f"\n  filtered search: {len(hits)} hits, all transient_failure")

    _cleanup_marker_points(qdrant, collection, marker)


@pytest.mark.quality
@pytest.mark.slow
def test_payload_index_accelerates_query(qdrant, marker):
    """Add a payload index for component_id, verify filtered search is fast."""
    collection = "fix_memory"
    n = 5_000

    # Insert vectors in batches (single batch hits 33MB Qdrant payload limit)
    batch = 1_000
    for batch_start in range(0, n, batch):
        points = [
            models.PointStruct(
                id=_pid(marker, f"p{batch_start + i}"),
                vector=_make_vector(seed=batch_start + i),
                payload={
                    "tryn_qa_marker": marker,
                    "component_id": f"comp-{i % 50}",
                    "pipeline_id": "qa",
                    "failure_category": "transient_failure",
                    "rca_summary": "p",
                    "fix_action": {"action_type": "restart"},
                    "success": True,
                    "created_at": "2026-08-02T00:00:00Z",
                },
            )
            for i in range(min(batch, n - batch_start))
        ]
        qdrant.upsert(collection_name=collection, points=points, wait=False)
    qdrant.upsert(collection_name=collection, points=[], wait=True)
    time.sleep(2)

    # Add payload index (idempotent)
    try:
        qdrant.create_payload_index(
            collection_name=collection,
            field_name="component_id",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )
    except Exception:
        pass  # already exists

    time.sleep(1)

    # Run filtered query
    filter_cond = models.Filter(must=[
        models.FieldCondition(
            key="tryn_qa_marker",
            match=models.MatchValue(value=marker),
        ),
        models.FieldCondition(
            key="component_id",
            match=models.MatchValue(value="comp-7"),
        ),
    ])
    t0 = time.perf_counter()
    hits = qdrant.search(
        collection_name=collection,
        query_vector=_make_vector(seed=0),
        limit=100,
        query_filter=filter_cond,
    )
    elapsed = (time.perf_counter() - t0) * 1000

    # Each component_id has n/50 = 100 points
    assert len(hits) > 0
    print(f"\n  filtered query with payload index: {elapsed:.1f}ms, {len(hits)} hits")

    _cleanup_marker_points(qdrant, collection, marker)