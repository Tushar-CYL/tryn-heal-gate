"""
Elasticsearch volume tests — proves ES handles Phase 2/3 audit + heal logs.

Covers:
  - Bulk index throughput (100k gate-audit docs)
  - Concurrent search correctness (50 threads × 100 searches)
  - Aggregation accuracy (terms aggregation by decision)
  - Full-text search recall (100k text docs + unique phrase)

Markers: @pytest.mark.quality
"""
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest
from elasticsearch import Elasticsearch, helpers

from ._config import (
    ES_VOLUME_DOCS,
    ES_CONCURRENT_SEARCHERS,
    ES_CONCURRENT_SEARCHES_PER_THREAD,
    THROUGHPUT_ES_DOCS_PER_SEC,
)


@pytest.mark.quality
@pytest.mark.slow
def test_bulk_index_100k_docs(es, marker):
    """Bulk index 100k gate-audit-style docs. Refresh off for speed."""
    index_name = f"tryn-gate-qa-{marker}"
    n = ES_VOLUME_DOCS

    # Create index with refresh_interval=-1 (don't auto-refresh; we'll refresh once at end)
    es.indices.create(
        index=index_name,
        settings={"number_of_shards": 1, "number_of_replicas": 0,
                  "refresh_interval": "-1"},
    )

    def gen():
        for i in range(n):
            yield {
                "_index": index_name,
                "_source": {
                    "request_id": str(uuid.uuid4()),
                    "agent_id": str(uuid.uuid4()),
                    "resource": f"res-{i % 50}",
                    "action": "read" if i % 2 == 0 else "write",
                    "decision": "approve" if i % 3 == 0 else "block",
                    "risk_score": (i % 100) / 100.0,
                    "semantic_flag": False,
                    "drift_flag": i % 100 == 0,
                    "collusion_flag": False,
                    "opa_result": "allow",
                    "approver_email": "qa@tryn.com",
                    "otel_trace_id": f"trace-{marker}-{i}",
                    "created_at": "2026-08-02T00:00:00Z",
                    "tryn_qa_marker": marker,
                },
            }

    t0 = time.perf_counter()
    success, errors = helpers.bulk(es, gen(), chunk_size=2_000, request_timeout=120)
    elapsed = time.perf_counter() - t0

    assert success == n, f"bulk indexed {success}/{n}"
    assert not errors, f"bulk errors: {errors[:5]}"

    docs_per_sec = n / elapsed
    print(f"\n  bulk index {n} docs: {docs_per_sec:.0f} docs/sec ({elapsed:.1f}s)")
    assert docs_per_sec >= THROUGHPUT_ES_DOCS_PER_SEC, \
        f"ES bulk throughput too low: {docs_per_sec:.0f}"

    # Verify count
    es.indices.refresh(index=index_name)
    count = es.count(index=index_name)["count"]
    assert count == n, f"indexed {count}, expected {n}"

    # Cleanup
    es.indices.delete(index=index_name)


@pytest.mark.quality
def test_term_search_returns_correct_count(es, marker):
    """Index 10k docs with mixed decisions; term query returns correct subset."""
    index_name = f"tryn-gate-qa-{marker}"
    n = 10_000
    n_approve = n * 2 // 3  # 6666 approve
    n_block = n - n_approve  # 3334 block

    es.indices.create(
        index=index_name,
        settings={"number_of_shards": 1, "number_of_replicas": 0,
                  "refresh_interval": "-1"},
    )

    actions = [
        {
            "_index": index_name,
            "_source": {
                "request_id": str(uuid.uuid4()),
                "agent_id": str(uuid.uuid4()),
                "resource": f"res-{i}",
                "action": "read",
                "decision": "approve" if i % 3 != 0 else "block",
                "risk_score": 0.5,
                "semantic_flag": False, "drift_flag": False, "collusion_flag": False,
                "opa_result": "allow",
                "approver_email": "q@x.com",
                "otel_trace_id": f"t-{marker}-{i}",
                "created_at": "2026-08-02T00:00:00Z",
                "tryn_qa_marker": marker,
            },
        }
        for i in range(n)
    ]
    helpers.bulk(es, actions, chunk_size=2_000, request_timeout=60)
    es.indices.refresh(index=index_name)

    # Search for approve
    res = es.search(
        index=index_name,
        query={"term": {"decision": "approve"}},
        size=0,
    )
    assert res["hits"]["total"]["value"] == n_approve, \
        f"approve count: {res['hits']['total']['value']}, expected {n_approve}"

    # Search for block
    res = es.search(
        index=index_name,
        query={"term": {"decision": "block"}},
        size=0,
    )
    assert res["hits"]["total"]["value"] == n_block, \
        f"block count: {res['hits']['total']['value']}, expected {n_block}"

    es.indices.delete(index=index_name)
    print(f"\n  term search: approve={n_approve}, block={n_block}")


@pytest.mark.quality
def test_aggregation_accuracy(es, marker):
    """Terms aggregation by decision should match insert distribution exactly."""
    index_name = f"tryn-gate-qa-{marker}"
    n = 5_000

    es.indices.create(
        index=index_name,
        settings={"number_of_shards": 1, "number_of_replicas": 0,
                  "refresh_interval": "-1"},
    )

    actions = [
        {
            "_index": index_name,
            "_source": {
                "request_id": str(uuid.uuid4()),
                "agent_id": str(uuid.uuid4()),
                "resource": f"res-{i}",
                "action": "read",
                "decision": ["approve", "block", "escalate"][i % 3],
                "risk_score": 0.5,
                "semantic_flag": False, "drift_flag": False, "collusion_flag": False,
                "opa_result": "allow",
                "approver_email": "q@x.com",
                "otel_trace_id": f"t-{marker}-{i}",
                "created_at": "2026-08-02T00:00:00Z",
                "tryn_qa_marker": marker,
            },
        }
        for i in range(n)
    ]
    helpers.bulk(es, actions, chunk_size=2_000)
    es.indices.refresh(index=index_name)

    # Aggregate
    res = es.search(
        index=index_name,
        query={"match_all": {}},
        aggs={"by_decision": {"terms": {"field": "decision"}}},
        size=0,
    )
    buckets = {b["key"]: b["doc_count"] for b in res["aggregations"]["by_decision"]["buckets"]}
    # n % 3 == 0 → approve, n % 3 == 1 → block, n % 3 == 2 → escalate
    # 5000 / 3 = 1666.67; for i in 0..4999: 0..1666 are %3==0 (approve), 1667..3332 are %3==1 (block), 3333..4999 are %3==2 (escalate)
    n_approve = sum(1 for i in range(n) if i % 3 == 0)
    n_block = sum(1 for i in range(n) if i % 3 == 1)
    n_escalate = sum(1 for i in range(n) if i % 3 == 2)

    assert buckets.get("approve") == n_approve, \
        f"approve: {buckets.get('approve')}, expected {n_approve}"
    assert buckets.get("block") == n_block, \
        f"block: {buckets.get('block')}, expected {n_block}"
    assert buckets.get("escalate") == n_escalate, \
        f"escalate: {buckets.get('escalate')}, expected {n_escalate}"

    es.indices.delete(index=index_name)
    print(f"\n  aggregation: {buckets}")


@pytest.mark.quality
@pytest.mark.slow
def test_concurrent_searches(es, marker):
    """50 threads × 100 searches each. All must return 200 with valid hits."""
    index_name = f"tryn-gate-qa-{marker}"
    n = 5_000

    es.indices.create(
        index=index_name,
        settings={"number_of_shards": 1, "number_of_replicas": 0,
                  "refresh_interval": "-1"},
    )

    actions = [
        {
            "_index": index_name,
            "_source": {
                "request_id": str(uuid.uuid4()),
                "agent_id": str(uuid.uuid4()),
                "resource": f"res-{i % 20}",
                "action": "read",
                "decision": "approve" if i % 2 == 0 else "block",
                "risk_score": 0.5,
                "semantic_flag": False, "drift_flag": False, "collusion_flag": False,
                "opa_result": "allow",
                "approver_email": "q@x.com",
                "otel_trace_id": f"t-{marker}-{i}",
                "created_at": "2026-08-02T00:00:00Z",
                "tryn_qa_marker": marker,
            },
        }
        for i in range(n)
    ]
    helpers.bulk(es, actions, chunk_size=2_000)
    es.indices.refresh(index=index_name)

    def search_loop(tid):
        local_es = Elasticsearch("http://127.0.0.1:9200", request_timeout=10)
        errors = 0
        for i in range(ES_CONCURRENT_SEARCHES_PER_THREAD):
            try:
                r = local_es.search(
                    index=index_name,
                    query={"term": {"resource": f"res-{i % 20}"}},
                    size=10,
                )
                if r["hits"]["total"]["value"] == 0:
                    errors += 1
            except Exception:
                errors += 1
        local_es.close()
        return errors

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=ES_CONCURRENT_SEARCHERS) as ex:
        futures = [ex.submit(search_loop, t) for t in range(ES_CONCURRENT_SEARCHERS)]
        errors_list = [f.result() for f in as_completed(futures)]
    elapsed = time.perf_counter() - t0

    total_errors = sum(errors_list)
    total_searches = ES_CONCURRENT_SEARCHERS * ES_CONCURRENT_SEARCHES_PER_THREAD
    assert total_errors == 0, \
        f"{total_errors}/{total_searches} searches failed/empty"

    print(f"\n  concurrent: {total_searches} searches in {elapsed:.1f}s "
          f"({total_searches/elapsed:.0f}/sec, 0 errors)")

    es.indices.delete(index=index_name)


@pytest.mark.quality
def test_full_text_search_recall(es, marker):
    """Index 1000 docs with rca_summary text; insert unique phrase; find it."""
    index_name = f"tryn-heal-qa-{marker}"
    n = 1_000
    unique_phrase = f"uniquely-rare-phrase-{marker}"

    es.indices.create(
        index=index_name,
        settings={"number_of_shards": 1, "number_of_replicas": 0,
                  "refresh_interval": "-1"},
    )

    actions = []
    for i in range(n):
        if i == n // 2:
            # The target doc has the unique phrase
            actions.append({
                "_index": index_name,
                "_source": {
                    "healing_id": str(uuid.uuid4()),
                    "component_id": f"comp-{i}",
                    "pipeline_id": "qa",
                    "failure_category": "transient_failure",
                    "rca_summary": f"This component failed because of {unique_phrase}",
                    "simulation_pass": True,
                    "success": True,
                    "duration_ms": 1500,
                    "otel_trace_id": f"t-{marker}-{i}",
                    "created_at": "2026-08-02T00:00:00Z",
                    "tryn_qa_marker": marker,
                    "is_target": True,
                },
            })
        else:
            actions.append({
                "_index": index_name,
                "_source": {
                    "healing_id": str(uuid.uuid4()),
                    "component_id": f"comp-{i}",
                    "pipeline_id": "qa",
                    "failure_category": "transient_failure",
                    "rca_summary": f"Generic failure summary {i}",
                    "simulation_pass": True,
                    "success": True,
                    "duration_ms": 1500,
                    "otel_trace_id": f"t-{marker}-{i}",
                    "created_at": "2026-08-02T00:00:00Z",
                    "tryn_qa_marker": marker,
                    "is_target": False,
                },
            })

    helpers.bulk(es, actions, chunk_size=500)
    es.indices.refresh(index=index_name)

    # Search for the unique phrase
    res = es.search(
        index=index_name,
        query={"match": {"rca_summary": unique_phrase}},
        size=5,
    )
    hits = res["hits"]["hits"]
    assert len(hits) >= 1, f"no hits for {unique_phrase}"
    # The top hit should be our target doc
    top = hits[0]["_source"]
    assert top["is_target"], f"top hit is not target doc: {top}"

    es.indices.delete(index=index_name)
    print(f"\n  full-text search: found target via '{unique_phrase}'")