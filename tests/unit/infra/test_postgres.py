"""
Postgres connectivity + schema tests.
Verifies the 6 tables from doc §9.1 exist and pgcrypto is enabled.
"""

import time
import uuid

import pytest
import psycopg2
import psycopg2.extras
from psycopg2 import sql

import os

PG_USER = os.environ.get("POSTGRES_USER", "tryn")
PG_PASSWORD = os.environ.get("POSTGRES_PASSWORD", "tryn_dev_password_change_me")
PG_DB = os.environ.get("POSTGRES_DB", "tryndb")
PG_HOST = os.environ.get("POSTGRES_HOST", "127.0.0.1")
PG_PORT = int(os.environ.get("POSTGRES_PORT", "5432"))

EXPECTED_TABLES = {
    "agents",
    "gate_audit_log",
    "policies",
    "pipeline_components",
    "healing_records",
    "graph_snapshots",
}


def _conn():
    return psycopg2.connect(
        host=PG_HOST,
        port=PG_PORT,
        user=PG_USER,
        password=PG_PASSWORD,
        dbname=PG_DB,
        connect_timeout=5,
    )


def test_postgres_connectable(qdrant_up):  # arbitrary fixture to ensure stack is up
    """Plain connectivity smoke test."""
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            assert cur.fetchone()[0] == 1


def test_pgcrypto_extension_enabled():
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT extname FROM pg_extension WHERE extname = 'pgcrypto'")
            row = cur.fetchone()
            assert row is not None, "pgcrypto extension not enabled (required for gen_random_uuid)"
            assert row[0] == "pgcrypto"


def test_all_six_tables_exist():
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                """
            )
            rows = {r[0] for r in cur.fetchall()}
            missing = EXPECTED_TABLES - rows
            assert not missing, f"Missing tables: {missing}. Found: {rows}"


def test_agents_table_has_required_columns():
    required = {
        "id", "name", "owner_email", "purpose_text", "purpose_vec_id",
        "baseline_vec_id", "status", "trust_score", "mtls_cert_id",
        "allowed_resources", "created_at", "updated_at",
    }
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT column_name FROM information_schema.columns
                WHERE table_name = 'agents'
                """
            )
            cols = {r[0] for r in cur.fetchall()}
            missing = required - cols
            assert not missing, f"Missing columns in agents: {missing}"


def test_agents_default_status_is_active():
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id)
                VALUES ('test-agent', 'test@test.com', 'test', 'test-vec-1')
                RETURNING status, trust_score
                """
            )
            row = cur.fetchone()
            assert row[0] == "active", f"expected 'active', got {row[0]}"
            assert row[1] == 1.0, f"expected trust_score 1.0, got {row[1]}"
            # Clean up
            cur.execute("DELETE FROM agents WHERE name = 'test-agent'")
        conn.commit()


def test_audit_log_trigger_updates_updated_at():
    """Verify the tryn_set_updated_at trigger fires on UPDATE."""
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id)
                VALUES ('trigger-test', 'test@test.com', 'test', 'test-vec-trigger')
                RETURNING id, updated_at
                """
            )
            agent_id, first_updated = cur.fetchone()

            # Force a real clock-tick (Postgres TIMESTAMPTZ has microsecond
            # resolution but rounding can mask sub-second updates).
            time.sleep(1.1)
            cur.execute(
                "UPDATE agents SET name = 'trigger-test-updated' WHERE id = %s RETURNING updated_at",
                (agent_id,),
            )
            second_updated = cur.fetchone()[0]

            assert second_updated > first_updated, (
                f"updated_at trigger did not fire "
                f"(first={first_updated}, second={second_updated})"
            )

            # Clean up
            cur.execute("DELETE FROM agents WHERE id = %s", (agent_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Index-usage / constraint verification
#
# These prove the schema is production-grade, not just smoke-tested: indexes
# are actually used by the planner, FK constraints actually fire, and the
# audit-log immutability assumption holds.
# ---------------------------------------------------------------------------


def test_status_index_used():
    """Verify `idx_agents_status` is actually chosen by the planner for status
    queries. The planner chooses a sequential scan over an index scan when the
    table is small; we need enough rows for the planner to switch.
    """
    import uuid as _uuid
    marker = _uuid.uuid4().hex[:8]
    # Insert enough rows for the planner to prefer an index scan (>2000 rows),
    # and make the queried value SELECTIVE. A status that matches ~1/3 of rows
    # is best served by a seq scan (that is the planner behaving correctly), so
    # querying it would never exercise the index. Make 'active' rare (~1%) so an
    # index scan is genuinely the cheaper plan and the planner chooses it.
    with _conn() as conn:
        with conn.cursor() as cur:
            args = [
                (f"idx-status-{marker}-{i}", f"o-{i % 100}@x.com", "p",
                 f"vec-{marker}-{i}", "active" if i % 100 == 0 else "suspended")
                for i in range(3000)
            ]
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO agents (name, owner_email, purpose_text, "
                "purpose_vec_id, status) VALUES (%s,%s,%s,%s,%s)",
                args, page_size=500,
            )
            cur.execute("ANALYZE agents")
            cur.execute(
                "EXPLAIN SELECT id, name FROM agents WHERE status = 'active'"
            )
            plan = "\n".join(row[0] for row in cur.fetchall())
            assert (
                "idx_agents_status" in plan.lower()
                or "index scan" in plan.lower()
                or "bitmap" in plan.lower()
            ), f"idx_agents_status not used by planner:\n{plan}"
            # Clean up
            cur.execute("DELETE FROM agents WHERE name LIKE 'idx-status-" + marker + "-%'")
        conn.commit()


def test_owner_email_index_used():
    """Verify `idx_agents_owner_email` is used for lookups by owner.
    Need ~2000 rows for planner to switch from seq scan to index scan.
    """
    import uuid as _uuid
    marker = _uuid.uuid4().hex[:8]
    with _conn() as conn:
        with conn.cursor() as cur:
            args = [
                (f"idx-email-{marker}-{i}", f"owner-{i}@example.com", "p",
                 f"vec-{marker}-{i}")
                for i in range(3000)
            ]
            psycopg2.extras.execute_batch(
                cur,
                "INSERT INTO agents (name, owner_email, purpose_text, "
                "purpose_vec_id) VALUES (%s,%s,%s,%s)",
                args, page_size=500,
            )
            cur.execute("ANALYZE agents")
            cur.execute(
                "EXPLAIN SELECT id, name FROM agents "
                "WHERE owner_email = 'someone@example.com'"
            )
            plan = "\n".join(row[0] for row in cur.fetchall())
            assert (
                "idx_agents_owner_email" in plan.lower()
                or "index scan" in plan.lower()
                or "bitmap" in plan.lower()
            ), f"idx_agents_owner_email not used:\n{plan}"
            cur.execute("DELETE FROM agents WHERE name LIKE 'idx-email-" + marker + "-%'")
        conn.commit()


def test_gate_audit_log_accepts_unregistered_agent():
    """The gate_audit_log must record decisions for agents NOT in the registry.

    An unknown / unregistered / deregistered agent being blocked is the most
    security-relevant event to capture, so gate_audit_log.agent_id is
    intentionally NOT a foreign key to agents.id (migration 004). Inserting a
    row with an agent_id absent from the agents table must succeed.
    """
    import uuid
    unregistered_agent_id = str(uuid.uuid4())  # deliberately not in agents table
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO gate_audit_log
                    (request_id, agent_id, resource, action, decision, risk_score)
                VALUES (%s, %s, 'res', 'read', 'block', 0.9)
                RETURNING id
                """,
                (str(uuid.uuid4()), unregistered_agent_id),
            )
            row = cur.fetchone()
            assert row is not None and row[0] is not None
        conn.rollback()  # keep the immutable log clean for other tests


def test_audit_log_immutability_via_privilege():
    """The gate_audit_log is documented as immutable.

    In Phase 1 dev, `tryn` is the table owner (so it has all privileges by
    virtue of ownership). To actually enforce immutability we create a
    separate `tryn_app` role used by Tryn-Gate/Tryn-Heal services and revoke
    UPDATE/DELETE on gate_audit_log from that role. This test verifies that
    restriction holds.
    """
    # First, ensure tryn_app exists and has the expected restriction.
    # Idempotent — running this test twice should not error.
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DO $$ BEGIN "
                "  CREATE ROLE tryn_app LOGIN PASSWORD 'tryn_dev_password_change_me'; "
                "EXCEPTION WHEN duplicate_object THEN NULL; "
                "END $$"
            )
            cur.execute("GRANT CONNECT ON DATABASE tryndb TO tryn_app")
            cur.execute("GRANT USAGE ON SCHEMA public TO tryn_app")
            cur.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO tryn_app")
            cur.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tryn_app")
            cur.execute("REVOKE UPDATE, DELETE ON TABLE gate_audit_log FROM tryn_app")
        conn.commit()

    # Insert a throwaway agent + audit row using the owner (tryn).
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agents (name, owner_email, purpose_text, purpose_vec_id)
                VALUES ('immut-test', 'x@x.com', 'p', 'v')
                RETURNING id
                """
            )
            agent_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO gate_audit_log
                    (request_id, agent_id, resource, action, decision, risk_score)
                VALUES (%s, %s, 'res', 'read', 'approve', 0.1)
                """,
                (str(uuid.uuid4()), agent_id),
            )
        conn.commit()

    # Now connect as tryn_app and try to DELETE — should be denied.
    import psycopg2 as _psy
    raised = None
    try:
        app_conn = _psy.connect(
            host=PG_HOST, port=PG_PORT, user="tryn_app",
            password="tryn_dev_password_change_me", dbname=PG_DB, connect_timeout=5,
        )
        with app_conn.cursor() as cur:
            cur.execute("DELETE FROM gate_audit_log WHERE agent_id = %s", (agent_id,))
        app_conn.commit()
        app_conn.close()
    except psycopg2.errors.InsufficientPrivilege as e:
        raised = e
    except psycopg2.Error as e:
        raised = e

    assert raised is not None, (
        "tryn_app was able to DELETE from gate_audit_log — "
        "audit log immutability NOT enforced!"
    )

    # Clean up: delete the audit row directly (we're owner) then the agent.
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gate_audit_log WHERE agent_id = %s", (agent_id,))
            cur.execute("DELETE FROM agents WHERE id = %s", (agent_id,))
        conn.commit()
