"""
Audit-log immutability — Phase 8 hardening test.

The migration ``001_initial_schema.sql`` issues
``REVOKE UPDATE, DELETE ON TABLE gate_audit_log FROM tryn``.
In dev ``tryn`` is the DB owner so the REVOKE is a no-op; this test
exercises the production-style role layer by creating a dedicated role,
granting only INSERT, and asserting UPDATE/DELETE are rejected.

Skips cleanly when Postgres isn't reachable.
"""

from __future__ import annotations

import os
import uuid

import pytest

PG_HOST = os.environ.get("PG_HOST", "postgres")
PG_PORT = int(os.environ.get("PG_PORT", "5432"))
PG_USER = os.environ.get("PG_USER", "tryn")
PG_PASSWORD = os.environ.get("PG_PASSWORD", "tryn_dev_password_change_me")
PG_DB = os.environ.get("PG_DB", "tryndb")
ROLE_NAME = "tryn_audit_role_test"


def _drop_role_clean(cur) -> None:
    """Drop ROLE_NAME robustly.

    A bare ``DROP ROLE`` fails when the role still holds grants
    (``DependentObjectsStillExist``). ``DROP OWNED BY`` first strips every
    privilege the role owns in this database, so the subsequent ``DROP ROLE``
    always succeeds. Guarded by an existence check because ``DROP OWNED BY``
    errors when the role doesn't exist.
    """
    cur.execute(
        "DO $$ BEGIN "
        f"IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE_NAME}') THEN "
        f"  DROP OWNED BY {ROLE_NAME}; "
        "END IF; END $$;"
    )
    cur.execute(f"DROP ROLE IF EXISTS {ROLE_NAME}")


@pytest.fixture
def audit_role(postgres_host_env):
    """Create a role with INSERT only on gate_audit_log, plus the
    SELECT grant we need to confirm the row exists. Yields the role
    name; cleans up after."""
    if not postgres_host_env:
        pytest.skip("Postgres not reachable")
    import psycopg2
    conn = psycopg2.connect(
        host=PG_HOST, port=PG_PORT, user=PG_USER,
        password=PG_PASSWORD, dbname=PG_DB,
    )
    conn.autocommit = True
    cur = conn.cursor()
    # Idempotent: drop if exists from a prior failed test, then create.
    _drop_role_clean(cur)
    cur.execute(f"CREATE ROLE {ROLE_NAME} LOGIN PASSWORD '{ROLE_NAME}_pw'")
    # INSERT + SELECT, NO UPDATE/DELETE.
    cur.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE_NAME}")
    cur.execute(f"GRANT INSERT, SELECT ON TABLE gate_audit_log TO {ROLE_NAME}")
    # INSERT into agents is needed for the FK, so grant that too.
    cur.execute(f"GRANT INSERT, SELECT ON TABLE agents TO {ROLE_NAME}")
    cur.close()
    conn.close()

    yield ROLE_NAME

    # Cleanup.
    conn = psycopg2.connect(
        host=PG_HOST, port=PG_PORT, user=PG_USER,
        password=PG_PASSWORD, dbname=PG_DB,
    )
    conn.autocommit = True
    cur = conn.cursor()
    _drop_role_clean(cur)
    cur.close()
    conn.close()


def _open_as(role: str):
    import psycopg2
    return psycopg2.connect(
        host=PG_HOST, port=PG_PORT, user=role,
        password=f"{role}_pw", dbname=PG_DB,
    )


def test_audit_role_can_insert_and_select(audit_role):
    """The role can write rows and read them back."""
    import psycopg2
    aid = str(uuid.uuid4())
    rid = str(uuid.uuid4())
    conn = _open_as(audit_role)
    conn.autocommit = True
    cur = conn.cursor()
    # We need an agent row first (FK).
    cur.execute(
        "INSERT INTO agents (id, name, owner_email, purpose_text, purpose_vec_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        (aid, "audit-insert-test", "a@b.com", "x", f"purpose::{aid}"),
    )
    cur.execute(
        "INSERT INTO gate_audit_log "
        "(request_id, agent_id, resource, action, decision, risk_score) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (rid, aid, "orders", "read", "approve", 0.1),
    )
    cur.execute(
        "SELECT decision FROM gate_audit_log WHERE request_id = %s", (rid,)
    )
    assert cur.fetchone()[0] == "approve"
    cur.close()
    conn.close()
    # Best-effort cleanup so the table doesn't bloat. We need the tryn
    # user (with DELETE privilege) for this — done in fixture cleanup.


def test_audit_role_cannot_update(audit_role):
    """UPDATE on gate_audit_log must be rejected by the role layer."""
    import psycopg2
    aid = str(uuid.uuid4())
    rid = str(uuid.uuid4())
    conn = _open_as(audit_role)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO agents (id, name, owner_email, purpose_text, purpose_vec_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        (aid, "audit-update-test", "a@b.com", "x", f"purpose::{aid}"),
    )
    cur.execute(
        "INSERT INTO gate_audit_log "
        "(request_id, agent_id, resource, action, decision, risk_score) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (rid, aid, "orders", "read", "approve", 0.1),
    )
    # The actual test — UPDATE must fail.
    with pytest.raises(psycopg2.errors.InsufficientPrivilege):
        cur.execute(
            "UPDATE gate_audit_log SET decision = 'tampered' "
            "WHERE request_id = %s",
            (rid,),
        )
    cur.close()
    conn.close()


def test_audit_role_cannot_delete(audit_role):
    """DELETE on gate_audit_log must be rejected by the role layer."""
    import psycopg2
    aid = str(uuid.uuid4())
    rid = str(uuid.uuid4())
    conn = _open_as(audit_role)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO agents (id, name, owner_email, purpose_text, purpose_vec_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        (aid, "audit-delete-test", "a@b.com", "x", f"purpose::{aid}"),
    )
    cur.execute(
        "INSERT INTO gate_audit_log "
        "(request_id, agent_id, resource, action, decision, risk_score) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (rid, aid, "orders", "read", "approve", 0.1),
    )
    with pytest.raises(psycopg2.errors.InsufficientPrivilege):
        cur.execute(
            "DELETE FROM gate_audit_log WHERE request_id = %s", (rid,)
        )
    cur.close()
    conn.close()
