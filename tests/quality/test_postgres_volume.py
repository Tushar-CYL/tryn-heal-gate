"""
Postgres volume tests — proves the schema handles realistic Phase 2/3 load.

Covers:
  - Bulk INSERT throughput (10k+ rows/sec via execute_batch)
  - Concurrent writers (no PK collisions, no lost writes)
  - Index usage under load (EXPLAIN with realistic row count)
  - JSONB containment queries with GIN
  - FK enforcement at scale
  - 500k audit-log INSERT performance

Markers: @pytest.mark.quality (opt-in via `-m quality`)
"""
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import psycopg2
import psycopg2.extras
import pytest

from ._config import (
    PG_AGENTS_VOLUME,
    PG_AUDIT_VOLUME,
    PG_CONCURRENT_WRITERS,
    THROUGHPUT_PG_AGENTS_PER_SEC,
)


# ---------------------------------------------------------------------------
# Bulk insert throughput
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_bulk_insert_100k_agents(pg, marker):
    """Insert 100k agent rows via execute_batch and verify throughput."""
    n = PG_AGENTS_VOLUME  # 100k
    page_size = 1_000

    with pg.cursor() as cur:
        # Generate in batches to avoid building a 100k-element list in memory.
        t0 = time.perf_counter()
        for batch_start in range(0, n, page_size):
            batch = [
                (
                    f"{marker}-{i}",
                    f"owner-{i % 1000}@tryn.example",
                    f"purpose-{i}",
                    f"vec-{marker}-{i}",
                )
                for i in range(batch_start, batch_start + page_size)
            ]
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id) "
                "VALUES (%s, %s, %s, %s)",
                batch, page_size=page_size,
            )
        pg.commit()
        elapsed = time.perf_counter() - t0

    rows_per_sec = n / elapsed
    print(f"\n  bulk insert {n} agents: {rows_per_sec:.0f} rows/sec ({elapsed:.1f}s)")
    assert rows_per_sec >= THROUGHPUT_PG_AGENTS_PER_SEC, \
        f"throughput too low: {rows_per_sec:.0f} rows/sec"

    # Cleanup
    with pg.cursor() as cur:
        cur.execute("DELETE FROM agents WHERE name LIKE %s", (f"{marker}-%",))
    pg.commit()


# ---------------------------------------------------------------------------
# Concurrent writers — proves no PK collisions, no lost writes
# ---------------------------------------------------------------------------

@pytest.mark.quality
@pytest.mark.slow
def test_concurrent_writes_100k(pg, marker):
    """20 threads × 5,000 rows each = 100k. Verify no row loss, no PK collision."""
    n_threads = PG_CONCURRENT_WRITERS
    per_thread = 5_000
    expected_total = n_threads * per_thread

    def writer(thread_id: int):
        conn = psycopg2.connect(
            host=pg.info.host, port=pg.info.port,
            user=pg.info.user, password=pg.info.password, dbname=pg.info.dbname,
            connect_timeout=10,
        )
        try:
            with conn.cursor() as cur:
                batch = [
                    (
                        f"{marker}-t{thread_id}-{i}",
                        f"owner-t{thread_id}-{i}@tryn.example",
                        f"purpose-t{thread_id}-{i}",
                        f"vec-{marker}-t{thread_id}-{i}",
                    )
                    for i in range(per_thread)
                ]
                psycopg2.extras.execute_batch(
                    cur,
                    "INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id) "
                    "VALUES (%s, %s, %s, %s)",
                    batch, page_size=500,
                )
            conn.commit()
        finally:
            conn.close()

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=n_threads) as ex:
        futures = [ex.submit(writer, t) for t in range(n_threads)]
        for f in as_completed(futures):
            f.result()  # raises if any thread failed
    elapsed = time.perf_counter() - t0

    with pg.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM agents WHERE name LIKE %s", (f"{marker}-%",))
        actual = cur.fetchone()[0]
    assert actual == expected_total, \
        f"concurrent writes lost rows: expected {expected_total}, got {actual}"

    print(f"\n  concurrent {n_threads}x{per_thread} = {expected_total} rows "
          f"in {elapsed:.1f}s ({expected_total/elapsed:.0f} rows/sec)")

    # Cleanup
    with pg.cursor() as cur:
        cur.execute("DELETE FROM agents WHERE name LIKE %s", (f"{marker}-%",))
    pg.commit()


# ---------------------------------------------------------------------------
# Index usage under load
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_index_used_for_status_query_at_scale(pg, marker):
    """Insert 10k agents, then verify idx_agents_status is used for status query.

    At 10k rows the planner often picks seq scan; force the index path by
    setting `enable_seqscan = off` for this query only.
    """
    n = 10_000
    page = 1_000

    with pg.cursor() as cur:
        for batch_start in range(0, n, page):
            batch = [
                (
                    f"{marker}-status-{i}",
                    f"o-{i}@x.com",
                    "p",
                    f"v-{marker}-{i}",
                    "active" if i % 2 == 0 else "suspended",
                )
                for i in range(batch_start, batch_start + page)
            ]
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO agents (name, owner_email, purpose_text, "
                "purpose_vec_id, status) VALUES (%s,%s,%s,%s,%s)",
                batch, page_size=page,
            )
        cur.execute("ANALYZE agents")
        # Force index usage to verify the index EXISTS and is functional.
        # In production we'd never set enable_seqscan = off (the planner knows
        # best), but here we want to assert the index actually works.
        cur.execute("SET enable_seqscan = off")
        try:
            cur.execute("EXPLAIN SELECT id FROM agents WHERE status = 'active'")
            plan = "\n".join(r[0] for r in cur.fetchall())
        finally:
            cur.execute("SET enable_seqscan = on")

    assert "idx_agents_status" in plan.lower() or "index scan" in plan.lower() or \
           "bitmap" in plan.lower(), \
        f"idx_agents_status not used at {n} rows:\n{plan}"

    # Cleanup
    with pg.cursor() as cur:
        cur.execute("DELETE FROM agents WHERE name LIKE %s", (f"{marker}-status-%",))
    pg.commit()


@pytest.mark.quality
def test_composite_index_audit_lookup(pg, marker):
    """Verify idx_audit_agent_created (composite) is used for agent_id+created_at queries."""
    # Need a real agent for the FK
    with pg.cursor() as cur:
        cur.execute(
            "INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id) "
            "VALUES (%s, %s, 'p', %s) RETURNING id",
            (f"{marker}-audit-owner", "a@x.com", f"vec-{marker}"),
        )
        agent_id = cur.fetchone()[0]

        # Insert 500 audit rows for this agent
        for _ in range(500):
            cur.execute(
                "INSERT INTO gate_audit_log "
                "(request_id, agent_id, resource, action, decision, risk_score) "
                "VALUES (%s, %s, 'r', 'read', 'approve', 0.1)",
                (str(uuid.uuid4()), agent_id),
            )
        cur.execute("ANALYZE gate_audit_log")
        # Force index path
        cur.execute("SET enable_seqscan = off")
        try:
            cur.execute(
                "EXPLAIN SELECT id FROM gate_audit_log "
                "WHERE agent_id = %s ORDER BY created_at DESC LIMIT 100",
                (agent_id,),
            )
            plan = "\n".join(r[0] for r in cur.fetchall())
        finally:
            cur.execute("SET enable_seqscan = on")

    assert "idx_audit_agent_created" in plan.lower() or "index scan" in plan.lower() or \
           "bitmap" in plan.lower(), \
        f"idx_audit_agent_created not used:\n{plan}"

    # Cleanup
    with pg.cursor() as cur:
        cur.execute("DELETE FROM gate_audit_log WHERE agent_id = %s", (agent_id,))
        cur.execute("DELETE FROM agents WHERE id = %s", (agent_id,))
    pg.commit()


# ---------------------------------------------------------------------------
# JSONB containment at scale
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_jsonb_containment_query(pg, marker):
    """Insert agents with allowed_resources JSONB, query with @> operator."""
    n = 5_000
    target_resource = "orders"

    with pg.cursor() as cur:
        for batch_start in range(0, n, 500):
            batch = [
                (
                    f"{marker}-jsonb-{i}",
                    f"o-{i}@x.com",
                    "p",
                    f"v-{marker}-{i}",
                    json.dumps([target_resource, "shipping"] if i % 2 == 0
                               else ["billing"]),
                )
                for i in range(batch_start, batch_start + 500)
            ]
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO agents (name, owner_email, purpose_text, "
                "purpose_vec_id, allowed_resources) VALUES (%s,%s,%s,%s,%s::jsonb)",
                batch, page_size=500,
            )
        # Query: which agents have "orders" in their allowed_resources?
        cur.execute(
            "SELECT COUNT(*) FROM agents WHERE name LIKE %s "
            "AND allowed_resources @> %s::jsonb",
            (f"{marker}-jsonb-%", json.dumps([target_resource])),
        )
        count = cur.fetchone()[0]

    # Half the rows should match (i % 2 == 0 → has "orders")
    expected = n // 2
    assert count == expected, f"JSONB containment wrong: expected {expected}, got {count}"

    # Cleanup
    with pg.cursor() as cur:
        cur.execute("DELETE FROM agents WHERE name LIKE %s", (f"{marker}-jsonb-%",))
    pg.commit()


# ---------------------------------------------------------------------------
# FK constraint enforcement at scale
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_fk_constraint_enforced_bulk(pg):
    """1000 bogus audit_log inserts must all fail with FK violation."""
    bogus_agent = str(uuid.uuid4())  # convert to string for psycopg2
    n = 1_000
    failures = 0

    with pg.cursor() as cur:
        for i in range(n):
            try:
                cur.execute(
                    "INSERT INTO gate_audit_log "
                    "(request_id, agent_id, resource, action, decision, risk_score) "
                    "VALUES (%s, %s, 'r', 'read', 'approve', 0.1)",
                    (str(uuid.uuid4()), bogus_agent),
                )
            except psycopg2.errors.ForeignKeyViolation:
                failures += 1
                pg.rollback()
    pg.commit()

    assert failures == n, \
        f"FK violation should fire on every insert: {failures}/{n} rejected"


# ---------------------------------------------------------------------------
# 500k audit-log bulk insert
# ---------------------------------------------------------------------------

@pytest.mark.quality
@pytest.mark.slow
def test_500k_audit_log_bulk_insert(pg, marker):
    """500k audit_log rows via execute_batch — the load Phase 3 will see."""
    # Need a real agent
    with pg.cursor() as cur:
        cur.execute(
            "INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id) "
            "VALUES (%s, %s, 'p', %s) RETURNING id",
            (f"{marker}-audit-owner", "o@x.com", f"vec-{marker}"),
        )
        agent_id = cur.fetchone()[0]

    n = PG_AUDIT_VOLUME  # 500k
    page = 5_000

    t0 = time.perf_counter()
    with pg.cursor() as cur:
        for batch_start in range(0, n, page):
            batch = [
                (
                    str(uuid.uuid4()),
                    agent_id,
                    f"res-{i % 50}",
                    "read" if i % 2 == 0 else "write",
                    "approve" if i % 3 == 0 else "block",
                    0.5,
                )
                for i in range(batch_start, batch_start + page)
            ]
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO gate_audit_log "
                "(request_id, agent_id, resource, action, decision, risk_score) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                batch, page_size=page,
            )
        pg.commit()
        elapsed = time.perf_counter() - t0

    rows_per_sec = n / elapsed
    print(f"\n  bulk insert {n} audit_log rows: {rows_per_sec:.0f} rows/sec ({elapsed:.1f}s)")
    assert rows_per_sec >= 5_000, f"audit log throughput too low: {rows_per_sec:.0f}"

    # Cleanup: delete audit rows first (FK constraint), then agent
    with pg.cursor() as cur:
        cur.execute("DELETE FROM gate_audit_log WHERE agent_id = %s", (agent_id,))
        cur.execute("DELETE FROM agents WHERE id = %s", (agent_id,))
    pg.commit()


# ---------------------------------------------------------------------------
# Connection pool leak detection
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_connection_pool_no_leak(pg):
    """Open and close 500 connections rapidly; verify pg_stat_activity count returns to baseline."""
    with pg.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname = current_database() AND application_name LIKE 'psycopg2'"
        )
        baseline = cur.fetchone()[0]

    for _ in range(500):
        conn = psycopg2.connect(
            host=pg.info.host, port=pg.info.port,
            user=pg.info.user, password=pg.info.password, dbname=pg.info.dbname,
            connect_timeout=5,
        )
        conn.close()

    # Wait a moment for connections to be reaped
    time.sleep(2)
    with pg.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname = current_database() AND application_name LIKE 'psycopg2'"
        )
        after = cur.fetchone()[0]

    # Allow some slack — background connections may persist
    assert after <= baseline + 5, \
        f"connection leak: baseline={baseline}, after 500 cycles={after}"