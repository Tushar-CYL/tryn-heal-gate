"""
PostgreSQL client for Tryn-Heal.

Uses psycopg2 with a small connection pool. All queries are parameterized.
Operates on the Heal-specific tables (pipeline_components, healing_records,
graph_snapshots) defined in migration 001.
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

from heal.config import SETTINGS


log = logging.getLogger("heal.postgres")

_POOL: Optional[psycopg2.pool.ThreadedConnectionPool] = None
_POOL_LOCK = threading.Lock()


def _get_pool() -> psycopg2.pool.ThreadedConnectionPool:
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
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
    finally:
        pool.putconn(conn)


@contextlib.contextmanager
def cursor(dict_rows: bool = True) -> Iterator[psycopg2.extensions.cursor]:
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
    try:
        with cursor(dict_rows=False) as cur:
            cur.execute("SELECT 1")
            return cur.fetchone() is not None
    except Exception as exc:  # noqa: BLE001
        log.warning("postgres health check failed: %r", exc)
        return False


# ---------------------------------------------------------------------------
# pipeline_components
# ---------------------------------------------------------------------------


def get_component(component_id: str) -> Optional[dict[str, Any]]:
    with cursor() as cur:
        cur.execute(
            "SELECT id, component_id, pipeline_id, name, component_type, "
            "input_schema, output_schema, health_endpoint "
            "FROM pipeline_components WHERE component_id = %s",
            (component_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        for k in ("input_schema", "output_schema"):
            v = row.get(k)
            if isinstance(v, str):
                row[k] = json.loads(v)
        return dict(row)


def upsert_component(
    component_id: str,
    pipeline_id: str,
    name: str,
    component_type: str,
    input_schema: dict[str, Any],
    output_schema: dict[str, Any],
    health_endpoint: Optional[str] = None,
) -> str:
    """Create-or-update a pipeline component row."""
    with cursor() as cur:
        cur.execute(
            "INSERT INTO pipeline_components "
            "(component_id, pipeline_id, name, component_type, input_schema, output_schema, health_endpoint) "
            "VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s) "
            "ON CONFLICT (component_id) DO UPDATE SET "
            "  pipeline_id = EXCLUDED.pipeline_id, "
            "  name = EXCLUDED.name, "
            "  component_type = EXCLUDED.component_type, "
            "  input_schema = EXCLUDED.input_schema, "
            "  output_schema = EXCLUDED.output_schema, "
            "  health_endpoint = EXCLUDED.health_endpoint "
            "RETURNING id",
            (
                component_id,
                pipeline_id,
                name,
                component_type,
                json.dumps(input_schema),
                json.dumps(output_schema),
                health_endpoint,
            ),
        )
        row = cur.fetchone()
        return str(row["id"]) if row else ""


def list_components(pipeline_id: Optional[str] = None, limit: int = 500) -> list[dict[str, Any]]:
    sql = (
        "SELECT component_id, pipeline_id, name, component_type, "
        "input_schema, output_schema, health_endpoint "
        "FROM pipeline_components"
    )
    args: list[Any] = []
    if pipeline_id:
        sql += " WHERE pipeline_id = %s"
        args.append(pipeline_id)
    sql += " ORDER BY created_at DESC LIMIT %s"
    args.append(limit)
    with cursor() as cur:
        cur.execute(sql, tuple(args))
        rows = cur.fetchall() or []
        for r in rows:
            for k in ("input_schema", "output_schema"):
                v = r.get(k)
                if isinstance(v, str):
                    r[k] = json.loads(v)
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# healing_records
# ---------------------------------------------------------------------------


def insert_healing_record(
    healing_id: str,
    component_id: str,
    pipeline_id: str,
    failure_category: Optional[str],
    rca_summary: Optional[str],
    fix_action: Optional[dict[str, Any]],
    fix_memory_id: Optional[str],
    simulation_pass: bool,
    success: bool,
    duration_ms: int,
    before_snapshot: Optional[dict[str, Any]],
    otel_trace_id: Optional[str],
) -> str:
    with cursor() as cur:
        cur.execute(
            "INSERT INTO healing_records ("
            "healing_id, component_id, pipeline_id, failure_category, rca_summary, "
            "fix_action, fix_memory_id, simulation_pass, success, duration_ms, "
            "before_snapshot, otel_trace_id"
            ") VALUES ("
            "%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s::jsonb, %s"
            ") RETURNING id",
            (
                healing_id,
                component_id,
                pipeline_id,
                failure_category,
                rca_summary,
                json.dumps(fix_action) if fix_action is not None else None,
                fix_memory_id,
                simulation_pass,
                success,
                duration_ms,
                json.dumps(before_snapshot) if before_snapshot is not None else None,
                otel_trace_id,
            ),
        )
        row = cur.fetchone()
        return str(row["id"]) if row else ""


def get_healing_record(healing_id: str) -> Optional[dict[str, Any]]:
    with cursor() as cur:
        cur.execute(
            "SELECT * FROM healing_records WHERE healing_id = %s",
            (healing_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        for k in ("fix_action", "before_snapshot"):
            v = row.get(k)
            if isinstance(v, str):
                row[k] = json.loads(v)
        return dict(row)


def list_healing_records(
    component_id: Optional[str] = None,
    pipeline_id: Optional[str] = None,
    success: Optional[bool] = None,
    failure_category: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM healing_records WHERE 1=1"
    args: list[Any] = []
    if component_id:
        sql += " AND component_id = %s"
        args.append(component_id)
    if pipeline_id:
        sql += " AND pipeline_id = %s"
        args.append(pipeline_id)
    if success is not None:
        sql += " AND success = %s"
        args.append(success)
    if failure_category:
        sql += " AND failure_category = %s"
        args.append(failure_category)
    sql += " ORDER BY created_at DESC LIMIT %s"
    args.append(limit)
    with cursor() as cur:
        cur.execute(sql, tuple(args))
        rows = cur.fetchall() or []
        for row in rows:
            for k in ("fix_action", "before_snapshot"):
                v = row.get(k)
                if isinstance(v, str):
                    row[k] = json.loads(v)
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# In-memory healing status (process-local; persisted by inserting a row in
# healing_records only when the cycle ends).
# ---------------------------------------------------------------------------


_STATUS: dict[str, dict[str, Any]] = {}
_STATUS_LOCK = threading.Lock()


def set_status(healing_id: str, status: dict[str, Any]) -> None:
    with _STATUS_LOCK:
        _STATUS[healing_id] = status


def get_status(healing_id: str) -> Optional[dict[str, Any]]:
    with _STATUS_LOCK:
        s = _STATUS.get(healing_id)
        return dict(s) if s else None


def list_active_healings() -> list[dict[str, Any]]:
    with _STATUS_LOCK:
        return [dict(v) for v in _STATUS.values() if v.get("stage") not in {"completed", "failed"}]


# ---------------------------------------------------------------------------
# graph_snapshots
# ---------------------------------------------------------------------------


def insert_graph_snapshot(graph_json: dict[str, Any], node_count: int, edge_count: int) -> str:
    with cursor() as cur:
        cur.execute(
            "INSERT INTO graph_snapshots (graph_json, node_count, edge_count) "
            "VALUES (%s::jsonb, %s, %s) RETURNING id",
            (json.dumps(graph_json), node_count, edge_count),
        )
        row = cur.fetchone()
        return str(row["id"]) if row else ""
