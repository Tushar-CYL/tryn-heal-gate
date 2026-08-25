"""
PostgreSQL client for Tryn-Gate.

Uses psycopg2 with a small connection pool. All queries are parameterized.
The audit log table is written via INSERT only — UPDATE/DELETE are blocked
at the role layer (per doc §9.1).
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from typing import Any, Iterator, Optional

import psycopg2
import psycopg2.extras
import psycopg2.pool

from gate.config import SETTINGS


log = logging.getLogger("gate.postgres")

_POOL: Optional[psycopg2.pool.ThreadedConnectionPool] = None
_POOL_LOCK = threading.Lock()


def _get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    """Lazy-init the connection pool. Min 1, max 10 connections."""
    global _POOL
    if _POOL is None:
        with _POOL_LOCK:
            if _POOL is None:
                _POOL = psycopg2.pool.ThreadedConnectionPool(
                    minconn=1,
                    maxconn=10,
                    host=SETTINGS.pg_host,
                    port=SETTINGS.pg_port,
                    user=SETTINGS.pg_user,
                    password=SETTINGS.pg_password,
                    dbname=SETTINGS.pg_db,
                )
    return _POOL


@contextlib.contextmanager
def get_conn() -> Iterator[psycopg2.extensions.connection]:
    """Borrow a connection from the pool. Auto-returns on exit."""
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
    finally:
        pool.putconn(conn)


@contextlib.contextmanager
def cursor(dict_rows: bool = True) -> Iterator[psycopg2.extensions.cursor]:
    """Borrow a cursor, commit on success, rollback on exception."""
    with get_conn() as conn:
        factory = psycopg2.extras.RealDictCursor if dict_rows else None
        cur = conn.cursor(cursor_factory=factory)
        try:
            yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()


def health_check() -> bool:
    """Returns True if Postgres responds to a SELECT 1."""
    try:
        with cursor(dict_rows=False) as cur:
            cur.execute("SELECT 1")
            return cur.fetchone() is not None
    except Exception as exc:  # noqa: BLE001
        log.warning("postgres health check failed: %r", exc)
        return False


# ---------------------------------------------------------------------------
# Agents table
# ---------------------------------------------------------------------------


def get_agent(agent_id: str) -> Optional[dict[str, Any]]:
    with cursor() as cur:
        cur.execute(
            "SELECT id, name, owner_email, purpose_text, purpose_vec_id, "
            "baseline_vec_id, status, trust_score, allowed_resources "
            "FROM agents WHERE id = %s",
            (agent_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        # RealDictCursor already returns dicts; ensure jsonb is parsed.
        if isinstance(row.get("allowed_resources"), str):
            row["allowed_resources"] = json.loads(row["allowed_resources"])
        return dict(row)


def insert_agent(
    agent_id: str,
    name: str,
    owner_email: str,
    purpose_text: str,
    purpose_vec_id: str,
    baseline_vec_id: Optional[str],
    allowed_resources: list[str],
) -> str:
    """Insert a new agent row, return the agent UUID.

    Phase 2 schema (per migration 001): no `roles` or `metadata` columns yet —
    those land in Phase 5. Owner email is the only required contact field.
    """
    with cursor() as cur:
        cur.execute(
            "INSERT INTO agents (id, name, owner_email, purpose_text, purpose_vec_id, "
            "baseline_vec_id, allowed_resources) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb) RETURNING id",
            (
                agent_id,
                name,
                owner_email,
                purpose_text,
                purpose_vec_id,
                baseline_vec_id,
                json.dumps(allowed_resources),
            ),
        )
        row = cur.fetchone()
        return str(row["id"]) if row else ""


def list_agents() -> list[dict[str, Any]]:
    """List active agents (newest first, cap 200)."""
    with cursor() as cur:
        cur.execute(
            "SELECT id, name, owner_email, purpose_text, purpose_vec_id, "
            "baseline_vec_id, status, trust_score, allowed_resources, "
            "created_at, updated_at "
            "FROM agents WHERE status = 'active' "
            "ORDER BY created_at DESC LIMIT 200"
        )
        rows = cur.fetchall() or []
        for r in rows:
            if isinstance(r.get("allowed_resources"), str):
                r["allowed_resources"] = json.loads(r["allowed_resources"])
        return [dict(r) for r in rows]


def update_baseline_vec(agent_id: str, baseline_vec_id: str) -> None:
    with cursor() as cur:
        cur.execute(
            "UPDATE agents SET baseline_vec_id = %s WHERE id = %s",
            (baseline_vec_id, agent_id),
        )


def set_mtls_cert_id(agent_id: str, cert_serial: str) -> None:
    """Store the Vault PKI cert serial for an agent.

    The serial is used by the auto-suspend consumer (R3) to revoke the
    agent's mTLS cert in Vault when collusion is detected.
    """
    with cursor() as cur:
        cur.execute(
            "UPDATE agents SET mtls_cert_id = %s WHERE id = %s",
            (cert_serial, agent_id),
        )


def suspend_agent(
    agent_id: str,
    reason: str,
    *,
    revoked_by: Optional[str] = None,
) -> bool:
    """Flip an agent's status to 'suspended' and revoke its mTLS cert.

    Called by the auto-suspend-on-collusion consumer (R3). Returns True
    if the agent row was updated, False if it was already suspended or
    not found. Best-effort: the Vault revocation is logged on failure
    but does not block the status flip.
    """
    with cursor() as cur:
        cur.execute(
            "UPDATE agents SET status = 'suspended', "
            "mtls_cert_id = COALESCE(mtls_cert_id, '') "
            "WHERE id = %s AND status <> 'suspended' "
            "RETURNING id, mtls_cert_id",
            (agent_id,),
        )
        row = cur.fetchone()
    if not row:
        return False
    log.info(
        "suspended agent %s reason=%s suspended_by=%s",
        agent_id,
        reason,
        revoked_by or "auto",
    )
    # Revoke the mTLS cert in Vault if we know the serial.
    cert_serial = row.get("mtls_cert_id") if isinstance(row, dict) else None
    if cert_serial:
        try:
            from gate.services import vault

            vault.revoke_agent_certificate(cert_serial)
        except Exception as exc:  # noqa: BLE001
            log.warning("revoke_agent_certificate failed for %s: %r", agent_id, exc)
    return True


# ---------------------------------------------------------------------------
# Audit log (immutable INSERT-only)
# ---------------------------------------------------------------------------


def insert_audit_log(
    request_id: str,
    agent_id: str,
    resource: str,
    action: str,
    request_text: Optional[str],
    decision: str,
    risk_score: float,
    semantic_flag: bool,
    drift_flag: bool,
    collusion_flag: bool,
    opa_result: Optional[str],
    llm_called: bool,
    approver_email: Optional[str],
    scope: Optional[dict[str, Any]],
    time_box_min: Optional[int],
    otel_trace_id: Optional[str],
) -> str:
    """Insert a decision record. Returns the new audit log row UUID."""
    with cursor() as cur:
        cur.execute(
            "INSERT INTO gate_audit_log ("
            "request_id, agent_id, resource, action, request_text, decision, "
            "risk_score, semantic_flag, drift_flag, collusion_flag, opa_result, "
            "llm_called, approver_email, scope, time_box_min, otel_trace_id"
            ") VALUES ("
            "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s"
            ") RETURNING id",
            (
                request_id,
                agent_id,
                resource,
                action,
                request_text,
                decision,
                risk_score,
                semantic_flag,
                drift_flag,
                collusion_flag,
                opa_result,
                llm_called,
                approver_email,
                json.dumps(scope) if scope is not None else None,
                time_box_min,
                otel_trace_id,
            ),
        )
        row = cur.fetchone()
        return str(row["id"]) if row else ""


def list_decisions(
    agent_id: Optional[str] = None,
    decision: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List recent decisions, newest first. Filters are optional."""
    sql = "SELECT * FROM gate_audit_log WHERE 1=1"
    args: list[Any] = []
    if agent_id:
        sql += " AND agent_id = %s"
        args.append(agent_id)
    if decision:
        sql += " AND decision = %s"
        args.append(decision)
    sql += " ORDER BY created_at DESC LIMIT %s"
    args.append(limit)

    with cursor() as cur:
        cur.execute(sql, tuple(args))
        rows = cur.fetchall() or []
        for row in rows:
            if isinstance(row.get("scope"), str):
                row["scope"] = json.loads(row["scope"])
        return [dict(r) for r in rows]