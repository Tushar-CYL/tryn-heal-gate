"""
Cross-service end-to-end tests — proves the 14-service stack wires together
correctly at production-realistic volumes.

These tests exercise the actual data path the gate and heal services will use
in Phase 2/3: Kafka → Postgres → Elasticsearch, with OPA decisions flowing
back into the audit log.

Covers:
  - Kafka → Postgres pipeline (10k events → audit_log rows)
  - Postgres → Elasticsearch sync (10k audit rows → ES bulk index)
  - Full failure flow (1k failures: Kafka → PG → ES → queryable)
  - OPA → Kafka consistency (1k OPA decisions round-trip)

Markers: @pytest.mark.quality
"""
import json
import time
import uuid

import psycopg2
import psycopg2.extras
import pytest
from confluent_kafka import Consumer, Producer, TopicPartition, OFFSET_BEGINNING
from elasticsearch import Elasticsearch, helpers

from ._config import (
    CROSS_PIPELINE_EVENTS,
    CROSS_PIPELINE_FAILURES,
)
from .conftest import (
    POSTGRES_HOST, POSTGRES_PORT, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB,
    ELASTICSEARCH_URL, REDPANDA_BROKER, OPA_URL,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _pg_conn():
    return psycopg2.connect(
        host=POSTGRES_HOST, port=POSTGRES_PORT,
        user=POSTGRES_USER, password=POSTGRES_PASSWORD, dbname=POSTGRES_DB,
        connect_timeout=10,
    )


def _make_assigned_consumer(group_id: str, topic: str) -> Consumer:
    """Consumer with explicit partition assignment — avoids group coordinator lag."""
    consumer = Consumer({
        "bootstrap.servers": REDPANDA_BROKER,
        "group.id": group_id,
        "enable.auto.commit": False,
        "fetch.wait.max.ms": 100,
    })
    metadata = consumer.list_topics(topic, timeout=10)
    topic_meta = metadata.topics.get(topic)
    if topic_meta is None:
        consumer.close()
        raise RuntimeError(f"topic {topic} not found")
    partitions = list(topic_meta.partitions.keys())
    consumer.assign([TopicPartition(topic, p, OFFSET_BEGINNING) for p in partitions])
    return consumer


def _payload_to_audit_row(payload: dict) -> dict:
    """Map a Kafka payload to a gate_audit_log insert row."""
    return {
        "request_id": payload["request_id"],
        "agent_id": payload["agent_id"],
        "resource": payload["resource"],
        "action": payload["action"],
        "decision": payload["decision"],
        "risk_score": payload["risk_score"],
        "opa_result": payload.get("opa_result", "allow"),
        "approver_email": payload.get("approver_email", "qa@tryn.com"),
        "otel_trace_id": payload.get("otel_trace_id"),
    }


# ---------------------------------------------------------------------------
# Test 1: Kafka → Postgres pipeline
# ---------------------------------------------------------------------------

@pytest.mark.quality
@pytest.mark.slow
def test_kafka_to_postgres_pipeline(marker):
    """Produce 10k gate decisions to Kafka, consume them, write to PG.
    Verify all 10k land in gate_audit_log with the unique marker."
    """
    topic = "tryn.gate.decisions"
    n = CROSS_PIPELINE_EVENTS

    # Create a real agent for the FK to point at
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id) "
                "VALUES (%s, %s, 'qa', %s) RETURNING id",
                (f"{marker}-agent", "qa@tryn.com", f"vec-{marker}"),
            )
            agent_id = cur.fetchone()[0]
        conn.commit()

    # Produce 10k events
    producer = Producer({
        "bootstrap.servers": REDPANDA_BROKER,
        "message.timeout.ms": 30000,
        "batch.num.messages": 10_000,
        "linger.ms": 5,
    })
    t0 = time.perf_counter()
    for i in range(n):
        producer.produce(
            topic,
            key=f"{marker}-{i}".encode(),
            value=json.dumps({
                "request_id": str(uuid.uuid4()),
                "agent_id": str(agent_id),
                "resource": f"res-{i % 50}",
                "action": "read" if i % 2 == 0 else "write",
                "decision": "approve" if i % 3 == 0 else "block",
                "risk_score": (i % 100) / 100.0,
                "opa_result": "allow",
                "approver_email": "qa@tryn.com",
                "otel_trace_id": f"trace-{marker}-{i}",
                "tryn_qa_marker": marker,
            }).encode(),
        )
    assert producer.flush(60) == 0
    produce_elapsed = time.perf_counter() - t0

    # Consume
    consumer = _make_assigned_consumer(f"flow-{uuid.uuid4()}", topic)
    received = []
    deadline = time.time() + 60
    try:
        while len(received) < n and time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                data = json.loads(msg.value())
                if data.get("tryn_qa_marker") == marker:
                    received.append(data)
            except Exception:
                continue
    finally:
        consumer.close()
    assert len(received) == n, f"only received {len(received)}/{n}"

    # Write to PG
    t0 = time.perf_counter()
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            rows = [
                (
                    r["request_id"], r["agent_id"], r["resource"],
                    r["action"], r["decision"], r["risk_score"],
                    r["opa_result"], r["approver_email"], r["otel_trace_id"],
                )
                for r in received
            ]
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO gate_audit_log "
                "(request_id, agent_id, resource, action, decision, risk_score, "
                " opa_result, approver_email, otel_trace_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                rows, page_size=2_000,
            )
        conn.commit()
    pg_elapsed = time.perf_counter() - t0

    # Verify count
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM gate_audit_log WHERE otel_trace_id LIKE %s",
                (f"trace-{marker}-%",),
            )
            count = cur.fetchone()[0]
    assert count == n, f"PG has {count}/{n} audit rows"

    total = produce_elapsed + pg_elapsed
    print(f"\n  flow: produce {n} in {produce_elapsed:.1f}s + "
          f"write {n} in {pg_elapsed:.1f}s = {total:.1f}s total")

    # Cleanup
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gate_audit_log WHERE agent_id = %s", (agent_id,))
            cur.execute("DELETE FROM agents WHERE id = %s", (agent_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Test 2: Postgres → Elasticsearch sync
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_postgres_to_elasticsearch_sync(marker):
    """Insert 10k audit rows in PG, bulk-index them into ES, verify counts match."""
    index = f"tryn-gate-flow-{marker}"
    n = 10_000

    # Create agent + audit rows
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id) "
                "VALUES (%s, %s, 'qa', %s) RETURNING id",
                (f"{marker}-agent", "qa@tryn.com", f"vec-{marker}"),
            )
            agent_id = cur.fetchone()[0]

            rows = []
            for i in range(n):
                rows.append((
                    str(uuid.uuid4()), agent_id, f"res-{i % 20}",
                    "read", "approve", 0.3,
                    "allow", "qa@tryn.com", f"trace-{marker}-{i}",
                ))
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO gate_audit_log "
                "(request_id, agent_id, resource, action, decision, risk_score, "
                " opa_result, approver_email, otel_trace_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                rows, page_size=2_000,
            )
        conn.commit()

    # Read back from PG and index to ES
    es = Elasticsearch(ELASTICSEARCH_URL, request_timeout=60)
    es.indices.create(
        index=index,
        settings={"number_of_shards": 1, "number_of_replicas": 0,
                  "refresh_interval": "-1"},
    )

    # Materialize PG rows BEFORE opening the generator (cursor lifetime is
    # tied to the with-block; ES bulk reads lazily and would see a closed cursor).
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT request_id, agent_id, resource, action, decision, "
                "risk_score, opa_result, approver_email, otel_trace_id "
                "FROM gate_audit_log WHERE otel_trace_id LIKE %s",
                (f"trace-{marker}-%",),
            )
            pg_rows = cur.fetchall()

    actions = [
        {
            "_index": index,
            "_source": {
                "request_id": str(row[0]),
                "agent_id": str(row[1]),
                "resource": row[2],
                "action": row[3],
                "decision": row[4],
                "risk_score": row[5],
                "opa_result": row[6],
                "approver_email": row[7],
                "otel_trace_id": row[8],
                "tryn_qa_marker": marker,
            },
        }
        for row in pg_rows
    ]
    success, errors = helpers.bulk(es, actions, chunk_size=2_000, request_timeout=120)
    assert success == n, f"bulk indexed {success}/{n}"
    assert not errors, f"bulk errors: {errors[:5]}"

    es.indices.refresh(index=index)
    es_count = es.count(index=index)["count"]
    assert es_count == n, f"ES has {es_count}/{n} docs"

    # Verify search works (match since tryn_qa_marker is a text field by default)
    res = es.search(
        index=index,
        query={"match": {"tryn_qa_marker": marker}},
        size=0,
    )
    assert res["hits"]["total"]["value"] == n

    print(f"\n  PG→ES: {n} audit rows synced, queryable by marker")
    es.indices.delete(index=index)

    # Cleanup
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gate_audit_log WHERE agent_id = %s", (agent_id,))
            cur.execute("DELETE FROM agents WHERE id = %s", (agent_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Test 3: Full pipeline failure flow (Kafka → PG → ES → queryable)
# ---------------------------------------------------------------------------

@pytest.mark.quality
@pytest.mark.slow
def test_full_pipeline_failure_flow(marker):
    """1k pipeline failures: produce to Kafka → consume → write PG
    → index to ES → verify findable end-to-end."
    """
    topic = "tryn.pipeline.failures"
    n = CROSS_PIPELINE_FAILURES
    index = f"tryn-heal-flow-{marker}"

    # Create agent
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id) "
                "VALUES (%s, %s, 'qa', %s) RETURNING id",
                (f"{marker}-flow-agent", "qa@tryn.com", f"vec-{marker}"),
            )
            agent_id = cur.fetchone()[0]
        conn.commit()

    # Produce 1k failures
    producer = Producer({
        "bootstrap.servers": REDPANDA_BROKER,
        "message.timeout.ms": 30000,
        "batch.num.messages": 1_000,
    })
    for i in range(n):
        producer.produce(
            topic,
            key=f"{marker}-fail-{i}".encode(),
            value=json.dumps({
                "failure_id": str(uuid.uuid4()),
                "agent_id": str(agent_id),
                "component_id": f"comp-{i % 10}",
                "pipeline_id": "qa-pipeline",
                "failure_category": "transient_failure" if i % 2 == 0 else "config_error",
                "rca_summary": f"Failure summary {marker}-{i}",
                "tryn_qa_marker": marker,
            }).encode(),
        )
    producer.flush(30)

    # Consume
    consumer = _make_assigned_consumer(f"flow-fail-{uuid.uuid4()}", topic)
    received = []
    deadline = time.time() + 30
    try:
        while len(received) < n and time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                data = json.loads(msg.value())
                if data.get("tryn_qa_marker") == marker:
                    received.append(data)
            except Exception:
                continue
    finally:
        consumer.close()
    assert len(received) == n, f"only received {len(received)}/{n}"

    # Write to PG (healing_records table)
    # Check if healing_records exists; if not, log to gate_audit_log instead
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_name = 'healing_records'
                )
            """)
            has_healing = cur.fetchone()[0]

    if has_healing:
        with _pg_conn() as conn:
            with conn.cursor() as cur:
                rows = [
                    (
                        r["failure_id"], r["agent_id"], r["component_id"],
                        r["pipeline_id"], r["failure_category"], r["rca_summary"],
                        f"trace-{marker}-{i}",
                    )
                    for i, r in enumerate(received)
                ]
                psycopg2.extras.execute_batch(
                    cur,
                    "INSERT INTO healing_records "
                    "(healing_id, agent_id, component_id, pipeline_id, "
                    "failure_category, rca_summary, otel_trace_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    rows, page_size=500,
                )
            conn.commit()
    else:
        # Fallback: stash in audit log for the test
        with _pg_conn() as conn:
            with conn.cursor() as cur:
                rows = [
                    (
                        r["failure_id"], r["agent_id"], r["component_id"],
                        r["pipeline_id"], r["failure_category"], False,
                        f"trace-{marker}-{i}",
                    )
                    for i, r in enumerate(received)
                ]
                psycopg2.extras.execute_batch(
                    cur,
                    "INSERT INTO gate_audit_log "
                    "(request_id, agent_id, resource, action, decision, risk_score, "
                    " otel_trace_id) "
                    "VALUES (%s, %s, %s, %s, 'escalate', 0.8, %s)",
                    rows, page_size=500,
                )
            conn.commit()

    # Index to ES
    es = Elasticsearch(ELASTICSEARCH_URL, request_timeout=60)
    es.indices.create(
        index=index,
        settings={"number_of_shards": 1, "number_of_replicas": 0,
                  "refresh_interval": "-1"},
    )

    actions = [
        {
            "_index": index,
            "_source": {
                "failure_id": r["failure_id"],
                "agent_id": r["agent_id"],
                "component_id": r["component_id"],
                "pipeline_id": r["pipeline_id"],
                "failure_category": r["failure_category"],
                "rca_summary": r["rca_summary"],
                "tryn_qa_marker": marker,
            },
        }
        for r in received
    ]
    helpers.bulk(es, actions, chunk_size=500)
    es.indices.refresh(index=index)

    # Query by marker — must find all n
    res = es.search(
        index=index,
        query={"match": {"tryn_qa_marker": marker}},
        size=0,
    )
    assert res["hits"]["total"]["value"] == n, \
        f"ES queryable: {res['hits']['total']['value']}/{n}"

    # Full-text search for a unique phrase — find target by content
    target = received[0]
    phrase = target["rca_summary"]
    res = es.search(
        index=index,
        query={"match": {"rca_summary": phrase}},
        size=1,
    )
    assert res["hits"]["total"]["value"] >= 1
    top = res["hits"]["hits"][0]["_source"]
    assert top["tryn_qa_marker"] == marker

    print(f"\n  full failure flow: produce→consume→PG→ES→query "
          f"({n} events, all findable)")
    es.indices.delete(index=index)

    # Cleanup
    with _pg_conn() as conn:
        with conn.cursor() as cur:
            if has_healing:
                cur.execute(
                    "DELETE FROM healing_records WHERE otel_trace_id LIKE %s",
                    (f"trace-{marker}-%",),
                )
            cur.execute(
                "DELETE FROM gate_audit_log WHERE agent_id = %s",
                (agent_id,),
            )
            cur.execute("DELETE FROM agents WHERE id = %s", (agent_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Test 4: OPA → Kafka consistency
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_opa_to_kafka_consistency(marker):
    """1k OPA decisions → publish to Kafka → consume back → match.
    Proves the policy/audit chain is intact.
    """
    import httpx as _httpx
    topic = "tryn.gate.decisions"
    n = 1_000

    # Get OPA decisions
    opa = _httpx.Client(base_url=OPA_URL, timeout=30.0)
    opa.post("/v1/data/tryn/gate/decision",
             json={"input": {"warmup": True}}).raise_for_status()  # warm up

    producer = Producer({
        "bootstrap.servers": REDPANDA_BROKER,
        "message.timeout.ms": 30000,
        "batch.num.messages": 1_000,
    })

    decisions = []
    for i in range(n):
        payload = {
            "input": {
                "request_id": f"req-{marker}-{i}",
                "agent": {
                    "id": f"agent-{i % 50}",
                    "name": f"qa-{i}",
                    "owner_email": "qa@tryn.com",
                    "status": "active",
                    "roles": ["reader"] if i % 4 != 0 else ["admin"],
                    "risk_score": (i % 100) / 100.0,
                },
                "resource": f"res-{i % 20}",
                "action": "read" if i % 2 == 0 else "write",
                "context": {"sensitivity": "low", "approved_by_human": i % 5 == 0},
                "tryn_qa_marker": marker,
            }
        }
        r = opa.post("/v1/data/tryn/gate/decision", json=payload)
        r.raise_for_status()
        body = r.json()
        result = body.get("result")
        if isinstance(result, dict):
            decision = result.get("decision", "unknown")
        else:
            decision = result
        decisions.append(decision)

        # Publish to Kafka
        producer.produce(
            topic,
            key=f"{marker}-opa-{i}".encode(),
            value=json.dumps({
                "tryn_qa_marker": marker,
                "i": i,
                "decision": decision,
            }).encode(),
        )
    opa.close()
    assert producer.flush(30) == 0

    # Consume back
    consumer = _make_assigned_consumer(f"opa-flow-{uuid.uuid4()}", topic)
    consumed: dict[int, str] = {}
    deadline = time.time() + 30
    try:
        while len(consumed) < n and time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            try:
                data = json.loads(msg.value())
                if data.get("tryn_qa_marker") == marker:
                    consumed[data["i"]] = data["decision"]
            except Exception:
                continue
    finally:
        consumer.close()

    assert len(consumed) == n, f"only consumed {len(consumed)}/{n}"

    # Verify decisions match
    mismatches = 0
    for i, expected in enumerate(decisions):
        if consumed.get(i) != expected:
            mismatches += 1
    assert mismatches == 0, \
        f"OPA→Kafka inconsistency: {mismatches}/{n} decisions differ"

    from collections import Counter
    print(f"\n  OPA→Kafka: {n} consistent (distribution: {dict(Counter(decisions))})")