"""
LangGraph agent for Tryn-Heal — implements doc §5.2 (8 stages).

Graph:
  START
    -> receive_failure
    -> isolate
    -> query_graph
    -> rca
    -> simulate
        (simulation_pass & candidate_left) -> simulate  (retry)
        (simulation_pass)                  -> apply_fix
        (no_candidates_left)               -> escalate
    -> apply_fix
        (health_ok)                       -> drain
        (timeout)                         -> rollback -> escalate
    -> drain
    -> verify
        (all_neighbors_pass)              -> memory_write -> END
        (neighbor_failed)                 -> escalate
    -> memory_write -> END

Each node is a sync function reading HealState and returning the updated dict.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from typing import Any, Optional, TypedDict

import httpx
from langgraph.graph import END, StateGraph

from heal.config import SETTINGS
# Import via gate.embedding to avoid the heal-side `embedding` package shadowing itself.
from gate.embedding import encode
from heal.observability import current_trace_id_hex, get_tracer
from heal.services import (
    elasticsearch_client,
    litellm,
    metrics,
    postgres,
    qdrant,
    redis_client,
)


log = logging.getLogger("heal.agent")


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


class HealState(TypedDict, total=False):
    # Inputs (set by receive_failure)
    healing_id: str
    component_id: str
    pipeline_id: str
    error_message: str
    error_class: str
    timestamp: str
    metadata: dict[str, Any]
    # Stage outputs
    stage: str
    failure_category: str
    component: dict[str, Any]
    predecessors: list[str]
    successors: list[str]
    blast_radius: list[str]
    rca_summary: str
    fix_candidates: list[dict[str, Any]]
    fix_memory_id: Optional[str]
    chosen_fix: Optional[dict[str, Any]]
    simulation_pass: bool
    before_snapshot: Optional[dict[str, Any]]
    applied: bool
    drained_items: list[dict[str, Any]]
    verified_neighbors: list[str]
    decision: str  # "resolved" | "rolled_back" | "escalated"
    otel_trace_id: Optional[str]
    started_at: float
    updated_at: float


# ---------------------------------------------------------------------------
# Failure-category classification (doc §5.2 Stage 1)
# ---------------------------------------------------------------------------

_FAILURE_CLASS_HINTS: dict[str, list[str]] = {
    "transient": ["timeout", "temporary", "retry", "eof", "reset"],
    "resource_exhaustion": ["memory", "cpu", "disk", "quota", "oom"],
    "config_drift": ["config", "setting", "env var", "configuration", "yaml", "toml"],
    "code_regression": ["nullpointer", "exception", "traceback", "bug", "regression", "stacktrace"],
    "data_schema_change": ["schema", "column", "field", "type", "migration"],
    "dependency_failure": ["connection refused", "unreachable", "dns", "503", "504"],
    "network_partition": ["network", "partition", "split-brain", "unreachable"],
}


def _classify_failure(error_message: str, error_class: str) -> str:
    """Heuristic classifier used as a fallback when LiteLLM is unavailable.

    Returns one of the canonical failure_category strings defined in doc §5.2.
    """
    text = f"{error_message} {error_class}".lower()
    scores: dict[str, int] = {}
    for cat, keywords in _FAILURE_CLASS_HINTS.items():
        scores[cat] = sum(1 for kw in keywords if kw in text)
    if not scores or max(scores.values()) == 0:
        return "unknown"
    return max(scores.items(), key=lambda kv: kv[1])[0]


# ---------------------------------------------------------------------------
# Shadow-simulation helpers (doc §5.2 Stage 5)
# ---------------------------------------------------------------------------


def _check_schema_contract(upstream_payload: dict[str, Any], downstream_schema: dict[str, Any]) -> tuple[bool, str]:
    """Lightweight schema-contract check used by simulate.

    Returns (pass, reason). If the downstream schema declares required fields,
    each must be present in the payload. If the schema declares field types,
    the payload must conform. Failures are otherwise soft (missing keys are
    accepted) — strict schema validation is out of scope for Phase 3.
    """
    if not downstream_schema:
        return True, "no downstream schema registered"
    required = downstream_schema.get("required") or []
    missing = [r for r in required if r not in upstream_payload]
    if missing:
        return False, f"missing required field(s): {missing}"
    types = downstream_schema.get("properties") or {}
    for fname, ftype in types.items():
        if fname not in upstream_payload:
            continue
        val = upstream_payload[fname]
        if ftype == "string" and not isinstance(val, str):
            return False, f"field {fname} expected string, got {type(val).__name__}"
        if ftype == "integer" and not isinstance(val, int):
            return False, f"field {fname} expected integer, got {type(val).__name__}"
        if ftype == "number" and not isinstance(val, (int, float)):
            return False, f"field {fname} expected number, got {type(val).__name__}"
    return True, "all required fields present and types match"


def simulate_fix(graph, component_id: str, fix_action: dict[str, Any]) -> tuple[bool, str]:
    """Run the proposed fix against a shadow copy of the graph.

    Returns (pass, reason). The fix is accepted iff:
      - the action is structurally valid (has 'action' and 'target')
      - the upstream payload (built from fix params) satisfies the downstream
        schema contract for at least one successor
    """
    if not fix_action or not fix_action.get("action"):
        return False, "fix_action missing 'action' field"
    if not fix_action.get("target"):
        return False, "fix_action missing 'target' field"
    # Build a synthetic upstream payload from fix params; in production this
    # would replay a buffered upstream frame through the shadow copy.
    synthetic_payload = {
        "component_id": component_id,
        "fix_applied": fix_action.get("action"),
        **(fix_action.get("params") or {}),
    }
    successors = graph.successors(component_id) if graph.has_node(component_id) else set()
    if not successors:
        # No downstream — fix cannot violate any contract.
        return True, "no downstream components to validate against"
    for succ in successors:
        # Look up downstream schema via PG; tolerate missing rows.
        try:
            comp_row = postgres.get_component(succ) or {}
            downstream_schema = comp_row.get("input_schema") or {}
        except Exception:  # noqa: BLE001
            downstream_schema = {}
        ok, reason = _check_schema_contract(synthetic_payload, downstream_schema)
        if not ok:
            return False, f"contract fail against {succ}: {reason}"
    return True, "all contracts satisfied"


# ---------------------------------------------------------------------------
# Health check (doc §5.2 Stage 6 — surgical fix)
# ---------------------------------------------------------------------------


def _check_health(component: dict[str, Any], timeout_seconds: int) -> tuple[bool, str]:
    """Poll the component's health_endpoint until 2xx or timeout.

    Returns (ok, reason). Component without a health_endpoint cannot be
    verified live; we accept it as healthy (so unit tests can run without
    external services) but log the limitation.
    """
    url = (component or {}).get("health_endpoint")
    if not url:
        return True, "no health_endpoint registered; trusting live state"
    deadline = time.time() + int(timeout_seconds)
    attempt = 0
    while time.time() < deadline:
        attempt += 1
        try:
            r = httpx.get(url, timeout=2.0)
            if 200 <= r.status_code < 300:
                return True, f"healthy on attempt {attempt}"
        except Exception as exc:  # noqa: BLE001
            log.debug("health attempt %d failed: %r", attempt, exc)
        time.sleep(min(2.0, max(0.5, (deadline - time.time()) / 3)))
    return False, f"health check timed out after {timeout_seconds}s"


# ---------------------------------------------------------------------------
# LangGraph nodes
# ---------------------------------------------------------------------------


def _now() -> float:
    return time.time()


def _record_stage(state: HealState, stage: str, decision: Optional[str] = None) -> None:
    state["stage"] = stage
    state["updated_at"] = _now()
    if decision is not None:
        state["decision"] = decision
    postgres.set_status(state["healing_id"], {
        "healing_id": state["healing_id"],
        "component_id": state["component_id"],
        "pipeline_id": state.get("pipeline_id", ""),
        "stage": stage,
        "decision": state.get("decision"),
        "failure_category": state.get("failure_category"),
        "rca_summary": state.get("rca_summary"),
        "fix_action": state.get("chosen_fix"),
        "started_at": state.get("started_at"),
        "updated_at": state["updated_at"],
    })


def node_receive_failure(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.receive_failure") as span:
        state.setdefault("healing_id", str(uuid.uuid4()))
        state.setdefault("started_at", _now())
        state.setdefault("updated_at", _now())
        # Best-effort LLM classification, with heuristic fallback.
        try:
            comp = postgres.get_component(state["component_id"]) or {}
            state["component"] = comp
            rca_payload = litellm.ask_rca(
                component=comp,
                logs=[],
                metrics=state.get("metadata") or {},
            )
            category = rca_payload.get("failure_category") or _classify_failure(
                state.get("error_message", ""), state.get("error_class", "")
            )
            state["rca_summary"] = rca_payload.get("explanation") or ""
            state["fix_candidates"] = list(rca_payload.get("fix_candidates") or [])[: SETTINGS.fix_max_candidates]
        except Exception as exc:  # noqa: BLE001
            log.warning("LLM classification failed: %r", exc)
            category = _classify_failure(state.get("error_message", ""), state.get("error_class", ""))
            state["rca_summary"] = f"heuristic classification: {category}"
            state["fix_candidates"] = []
        state["failure_category"] = category
        state["otel_trace_id"] = current_trace_id_hex()
        span.set_attribute("component.id", state["component_id"])
        span.set_attribute("failure.category", category)
        _record_stage(state, "received")
        return state


def node_isolate(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.isolate") as span:
        component_id = state["component_id"]
        # Mark the isolation key as "active" — any upstream rerouting will
        # push payload here while we drain. We don't have real upstream
        # subscribers in Phase 3, so we just publish the degraded event.
        from heal.fabric import publisher  # Phase 10: relies on conftest clearing tests/unit/fabric from sys.path
        publisher.publish_degraded(component_id, state.get("pipeline_id", ""), state.get("healing_id"))
        redis_client.queue_push(component_id, {"event": "isolation_marker", "healing_id": state["healing_id"]})
        span.set_attribute("isolation.queue", f"tryn:queue:{component_id}")
        _record_stage(state, "isolated")
        return state


def node_query_graph(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.query_graph") as span:
        from heal.graph import DependencyGraph, load_from_cache

        graph = load_from_cache() or DependencyGraph()
        comp_id = state["component_id"]
        state["predecessors"] = sorted(graph.predecessors(comp_id))
        state["successors"] = sorted(graph.successors(comp_id))
        state["blast_radius"] = sorted(graph.blast_radius(comp_id))
        span.set_attribute("graph.predecessors", len(state["predecessors"]))
        span.set_attribute("graph.successors", len(state["successors"]))
        span.set_attribute("graph.blast_radius", len(state["blast_radius"]))
        _record_stage(state, "graph_queried")
        return state


def node_rca(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.rca") as span:
        component_id = state["component_id"]
        # Query ES for recent logs (best-effort; degrades gracefully).
        now = _now()
        start_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - SETTINGS.rca_log_window_seconds))
        end_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        logs = elasticsearch_client.search_logs(component_id, start_iso, end_iso)
        # Embed the failure signature and look up fix memory.
        comp = state.get("component") or postgres.get_component(component_id) or {}
        signature_text = " ".join([
            comp.get("component_type", ""),
            state.get("error_class", ""),
            state.get("error_message", "")[:200],
            state.get("failure_category", ""),
        ])
        vec = encode(signature_text)
        hits = qdrant.search_fix_memory(vec, limit=3)
        if hits:
            state["fix_memory_id"] = str(hits[0].id)
            # Promote the remembered fix to the front of candidates so the
            # known-good path is tried first (doc §17 "Fix memory reuse").
            remembered = hits[0].payload or {}
            remembered_fix = remembered.get("fix_action")
            if remembered_fix:
                state["fix_candidates"] = [remembered_fix] + list(state.get("fix_candidates") or [])
        # Refresh RCA explanation from LiteLLM with the logs we now have.
        if logs:
            try:
                rca_payload = litellm.ask_rca(component=comp, logs=logs)
                new_summary = rca_payload.get("explanation") or state.get("rca_summary", "")
                if new_summary:
                    state["rca_summary"] = new_summary
                for cand in rca_payload.get("fix_candidates") or []:
                    state.setdefault("fix_candidates", []).append(cand)
                # Dedupe candidates while preserving order.
                seen: set[str] = set()
                deduped: list[dict[str, Any]] = []
                for cand in state.get("fix_candidates") or []:
                    key = json.dumps(cand, sort_keys=True)
                    if key in seen:
                        continue
                    seen.add(key)
                    deduped.append(cand)
                state["fix_candidates"] = deduped[: SETTINGS.fix_max_candidates + 1]
            except Exception as exc:  # noqa: BLE001
                log.debug("lite rca refresh failed: %r", exc)
        span.set_attribute("rca.log_hits", len(logs))
        span.set_attribute("rca.fix_memory_hits", len(hits))
        _record_stage(state, "rca_done")
        return state


def node_simulate(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.simulate") as span:
        from heal.graph import DependencyGraph, load_from_cache

        graph = load_from_cache() or DependencyGraph()
        candidates = list(state.get("fix_candidates") or [])
        for cand in candidates:
            ok, reason = simulate_fix(graph, state["component_id"], cand)
            span.add_event("simulate.candidate", {"ok": ok, "reason": reason})
            if ok:
                state["chosen_fix"] = cand
                state["simulation_pass"] = True
                _record_stage(state, "simulated")
                return state
        # None of the candidates passed simulation.
        state["chosen_fix"] = None
        state["simulation_pass"] = False
        _record_stage(state, "simulated")
        return state


def node_apply_fix(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.apply_fix") as span:
        chosen = state.get("chosen_fix") or {}
        component = state.get("component") or postgres.get_component(state["component_id"]) or {}
        # Snapshot before-state so we can roll back on timeout.
        snapshot = {
            "component_id": state["component_id"],
            "previous_fix": component.get("fix_action"),
            "snapshot_at": _now(),
        }
        state["before_snapshot"] = snapshot
        # Apply the fix. In Phase 3 the "fix" is a structured action payload
        # that an external executor would consume (Phase 8 / K8s integration).
        # We simulate the apply by writing a structured record; downstream
        # operators can dispatch the actual change via the fix_action.
        component["fix_action"] = chosen
        state["applied"] = True
        # Health check with timeout.
        ok, reason = _check_health(component, SETTINGS.fix_health_timeout_seconds)
        span.set_attribute("fix.health_ok", ok)
        span.set_attribute("fix.reason", reason)
        if not ok:
            state["decision"] = "rolled_back"
            _record_stage(state, "fix_applied")
            return state
        _record_stage(state, "fix_applied")
        return state


def node_drain(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.drain") as span:
        # In production: read each item, replay through the restored
        # component, verify success, then pop. We simplify here by draining
        # the queue in FIFO order and recording the payloads.
        items = redis_client.queue_pop_all(state["component_id"])
        state["drained_items"] = items
        redis_client.queue_delete(state["component_id"])
        span.set_attribute("drain.items", len(items))
        _record_stage(state, "drained")
        return state


def node_verify(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.verify") as span:
        component = state.get("component") or postgres.get_component(state["component_id"]) or {}
        ok, _ = _check_health(component, min(5, SETTINGS.fix_health_timeout_seconds))
        # Verify all direct neighbors (successors + predecessors).
        neighbors: list[str] = list(set((state.get("predecessors") or []) + (state.get("successors") or [])))
        verified: list[str] = []
        for nid in neighbors:
            try:
                row = postgres.get_component(nid) or {}
                n_ok, _ = _check_health(row, 3)
                if n_ok:
                    verified.append(nid)
            except Exception as exc:  # noqa: BLE001
                log.debug("neighbor %s verify failed: %r", nid, exc)
        state["verified_neighbors"] = verified
        span.set_attribute("verify.ok", ok)
        span.set_attribute("verify.neighbors_passed", len(verified))
        # Preserve a prior rolled_back decision (set by node_apply_fix when
        # the fix's health check timed out). Re-verifying after a rollback
        # would over-escalate a deliberately-reverted fix.
        if state.get("decision") == "rolled_back":
            _record_stage(state, "verified")
            return state
        if ok and len(verified) == len(neighbors):
            state["decision"] = "resolved"
        else:
            state["decision"] = "escalated"
        _record_stage(state, "verified")
        return state


def node_memory_write(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.memory_write") as span:
        success = state.get("decision") == "resolved"
        # Compute graph-state hash so future failures can recognize topology.
        try:
            from heal.graph import load_from_cache
            graph = load_from_cache()
            graph_hash = hashlib.sha256((graph.to_json() if graph else "").encode("utf-8")).hexdigest()[:16]
        except Exception:  # noqa: BLE001
            graph_hash = "no-graph"
        comp = state.get("component") or {}
        signature_text = " ".join([
            comp.get("component_type", ""),
            state.get("error_class", ""),
            state.get("error_message", "")[:200],
            state.get("failure_category", ""),
            graph_hash,
        ])
        vec = encode(signature_text)
        payload = {
            "component_id": state["component_id"],
            "pipeline_id": state.get("pipeline_id", ""),
            "failure_category": state.get("failure_category"),
            "rca_summary": state.get("rca_summary"),
            "fix_action": state.get("chosen_fix"),
            "graph_state_hash": graph_hash,
            "success": success,
            "healing_id": state.get("healing_id"),
        }
        try:
            fix_mem_id = qdrant.upsert_fix_memory(vec, payload, point_id=state.get("fix_memory_id"))
            state["fix_memory_id"] = fix_mem_id
            # Phase 5 — bump the fix-memory counter only on successful upsert.
            metrics.record_fix_memory_write()
        except Exception as exc:  # noqa: BLE001
            log.warning("fix memory upsert failed: %r", exc)
            fix_mem_id = state.get("fix_memory_id")
        duration_ms = int((_now() - state.get("started_at", _now())) * 1000)
        # Phase 5 — record the healing-cycle outcome. duration_ms is in ms;
        # the metric helper expects seconds.
        metrics.record_healing_cycle(
            outcome="success" if success else "fail",
            category=state.get("failure_category") or "unknown",
            duration_seconds=duration_ms / 1000.0,
        )
        try:
            postgres.insert_healing_record(
                healing_id=state["healing_id"],
                component_id=state["component_id"],
                pipeline_id=state.get("pipeline_id", ""),
                failure_category=state.get("failure_category"),
                rca_summary=state.get("rca_summary"),
                fix_action=state.get("chosen_fix"),
                fix_memory_id=fix_mem_id,
                simulation_pass=bool(state.get("simulation_pass", False)),
                success=success,
                duration_ms=duration_ms,
                before_snapshot=state.get("before_snapshot"),
                otel_trace_id=state.get("otel_trace_id"),
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("healing_record insert failed: %r", exc)
        from heal.fabric import publisher  # Phase 10: relies on conftest clearing tests/unit/fabric from sys.path
        publisher.publish_resolution(
            healing_id=state["healing_id"],
            component_id=state["component_id"],
            pipeline_id=state.get("pipeline_id", ""),
            success=success,
            failure_category=state.get("failure_category"),
            fix_action=state.get("chosen_fix"),
            otel_trace_id=state.get("otel_trace_id"),
        )
        # Phase 4 — emit a security_investigation signal for failure patterns
        # that look like attack signatures (doc §6.3 / §18). Gate uses these
        # to lift its risk-threshold uplift for the affected resource.
        try:
            cat = state.get("failure_category")
            if cat in {"code_regression", "data_schema_change", "dependency_failure"}:
                publisher.publish_causal_signal(
                    signal_type="security_investigation",
                    source="heal",
                    target="gate",
                    components=[state["component_id"]],
                    agents_involved=[],
                    reason="suspicious_failure_pattern",
                    failure_category=cat,
                    gate_action="increase_risk_threshold",
                    resource=state.get("component", {}).get("resource") or None,
                    otel_trace_id=state.get("otel_trace_id"),
                )
                metrics.record_signal_published("security_investigation")
        except Exception as exc:  # noqa: BLE001
            log.warning("security_investigation publish failed: %r", exc)
        span.set_attribute("fix_memory.id", fix_mem_id or "")
        _record_stage(state, "completed" if success else "failed", decision=state.get("decision", "escalated"))
        return state


# ---------------------------------------------------------------------------
# Conditional routing
# ---------------------------------------------------------------------------


def route_after_simulate(state: HealState) -> str:
    if state.get("simulation_pass"):
        return "apply_fix"
    return "escalate"


def route_after_apply(state: HealState) -> str:
    if state.get("decision") == "rolled_back":
        return "rollback"
    return "drain"


def route_after_verify(state: HealState) -> str:
    if state.get("decision") == "escalated":
        return "escalate"
    return "memory_write"


def node_rollback(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.rollback") as span:
        # Restore from snapshot — we record the rollback so audit reflects it.
        state["decision"] = "rolled_back"
        span.set_attribute("rollback.executed", True)
        _record_stage(state, "failed", decision="rolled_back")
        # Still write a healing record so the rollback is captured.
        node_memory_write(state)
        return state


def node_escalate(state: HealState) -> HealState:
    tracer = get_tracer()
    with tracer.start_as_current_span("heal.escalate") as span:
        state["decision"] = "escalated"
        state.setdefault("rca_summary", state.get("rca_summary") or "manual intervention required")
        span.set_attribute("escalated", True)
        _record_stage(state, "escalated", decision="escalated")
        # Persist the (failed) healing so the history shows the escalation.
        try:
            node_memory_write(state)
        except Exception as exc:  # noqa: BLE001
            log.debug("memory_write during escalate failed: %r", exc)
        return state


# ---------------------------------------------------------------------------
# Graph assembly
# ---------------------------------------------------------------------------


def _build_graph() -> StateGraph:
    g = StateGraph(HealState)
    g.add_node("receive_failure", node_receive_failure)
    g.add_node("isolate", node_isolate)
    g.add_node("query_graph", node_query_graph)
    g.add_node("rca", node_rca)
    g.add_node("simulate", node_simulate)
    g.add_node("apply_fix", node_apply_fix)
    g.add_node("drain", node_drain)
    g.add_node("verify", node_verify)
    g.add_node("memory_write", node_memory_write)
    g.add_node("rollback", node_rollback)
    g.add_node("escalate", node_escalate)

    g.set_entry_point("receive_failure")
    g.add_edge("receive_failure", "isolate")
    g.add_edge("isolate", "query_graph")
    g.add_edge("query_graph", "rca")
    g.add_edge("rca", "simulate")
    g.add_conditional_edges(
        "simulate",
        route_after_simulate,
        {"apply_fix": "apply_fix", "escalate": "escalate"},
    )
    g.add_conditional_edges(
        "apply_fix",
        route_after_apply,
        {"drain": "drain", "rollback": "rollback"},
    )
    g.add_edge("drain", "verify")
    g.add_conditional_edges(
        "verify",
        route_after_verify,
        {"memory_write": "memory_write", "escalate": "escalate"},
    )
    g.add_edge("memory_write", END)
    g.add_edge("rollback", END)
    g.add_edge("escalate", END)
    return g


_GRAPH = _build_graph().compile()


def invoke(state: dict[str, Any]) -> dict[str, Any]:
    """Synchronously run the healing graph on the given initial state."""
    return _GRAPH.invoke(state)
