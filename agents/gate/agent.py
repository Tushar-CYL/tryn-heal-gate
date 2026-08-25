"""
LangGraph agent for Tryn-Gate — implements doc §4.2.

Graph:
  START
    -> receive_request
    -> verify_identity
        (unknown/suspended) -> block -> END
        (active) -> check_semantic_intent
                  -> check_behavioral_drift
                  -> check_collusion
                  -> evaluate_policy (OPA ± LiteLLM)
                  -> score_decision
        (LOW)    -> approve  -> END
        (HIGH)   -> block    -> END
        (MEDIUM) -> escalate -> wait_for_human
                              (approved) -> approve_scoped -> END
                              (rejected/timeout) -> block    -> END

Each node is a sync function that reads the GateState, performs one check,
and returns the updated state. Side effects (audit log, fabric publish) are
performed in the terminal approve/block/escalate-final nodes.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Optional, TypedDict

from langgraph.graph import END, StateGraph

from gate.config import SETTINGS
from gate.embedding import encode
from gate.observability import current_trace_id_hex, get_tracer
from gate.services import audit, litellm, metrics, opa, postgres, qdrant, redis_client


log = logging.getLogger("gate.agent")


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


class GateState(TypedDict, total=False):
    # Inputs (set by receive_request)
    request_id: str
    agent_id: str
    resource: str
    action: str
    request_text: str
    # Identity
    agent: dict[str, Any]  # row from agents table
    identity_ok: bool
    identity_reason: str
    # Semantic intent
    semantic_flag: bool
    semantic_score: float
    # Drift
    drift_flag: bool
    drift_score: float
    # Collusion
    collusion_flag: bool
    collusion_evidence: list[dict[str, Any]]
    # OPA + LLM
    opa_result: str  # "allow"/"deny"/"escalate"
    llm_called: bool
    llm_reason: str
    # Final
    risk_score: float
    decision: str  # "approve"/"block"/"escalate"
    decision_reasons: list[str]
    # Approval session
    time_box_min: int
    scope: dict[str, Any]
    # Meta
    otel_trace_id: str
    started_at: float


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


SENSITIVE_RESOURCE_TYPES = {"pii", "financial", "health", "credentials"}


def _resource_sensitivity(resource: str) -> str:
    """Heuristic: mark certain resources as high sensitivity."""
    r = (resource or "").lower()
    if any(k in r for k in ("financial", "payment", "card", "bank", "credit")):
        return "high"
    if any(k in r for k in ("pii", "ssn", "passport", "user_data", "personal")):
        return "high"
    if any(k in r for k in ("credential", "secret", "password", "token", "key")):
        return "high"
    if any(k in r for k in ("health", "medical", "patient")):
        return "high"
    return "low"


def _compute_risk_score(
    semantic_score: float,
    drift_score: float,
    collusion_flag: bool,
    sensitivity: str,
) -> float:
    """Combine signals into a single 0..1 risk score per doc §4.5.

    semantic_score is already "distance" (1 - cosine similarity).
    drift_score is also "distance" (1 - cosine).
    """
    sens_num = {"low": 0.0, "medium": 0.5, "high": 1.0}.get(sensitivity, 0.0)
    score = (
        SETTINGS.semantic_weight * semantic_score
        + SETTINGS.drift_weight * drift_score
        + SETTINGS.collusion_weight * (1.0 if collusion_flag else 0.0)
        + SETTINGS.sensitivity_weight * sens_num
    )
    return min(1.0, max(0.0, score))


def _score_to_decision(score: float, opa_result: str, resource: str = "") -> str:
    """Map risk score + OPA result to final decision.

    Phase 4: reads signal_state.effective_threshold(resource, base) so an
    active Heal-originated `security_investigation` signal can lift both
    the low and high bands for that resource, making Gate more cautious.
    """
    if opa_result == "deny":
        return "block"
    if opa_result == "escalate":
        return "escalate"
    if opa_result == "allow":
        # OPA said allow — gate on risk score (defense in depth).
        try:
            from gate.fabric import signal_state  # Phase 10: relies on conftest clearing tests/unit/fabric from sys.path
            low_band = signal_state.effective_threshold(resource, SETTINGS.low_threshold)
            high_band = signal_state.effective_threshold(resource, SETTINGS.high_threshold)
        except Exception:  # noqa: BLE001
            low_band = SETTINGS.low_threshold
            high_band = SETTINGS.high_threshold
        if score < low_band:
            return "approve"
        if score >= high_band:
            return "block"
        return "escalate"
    # Unknown OPA result → fail closed.
    return "block"


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


def node_receive_request(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.receive_request"):
        request_id = state.get("request_id") or str(uuid.uuid4())
        state["request_id"] = request_id
        state["started_at"] = time.time()
        state.setdefault("decision_reasons", [])
        return state


def node_verify_identity(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.verify_identity") as span:
        agent_id = state.get("agent_id", "")
        row = postgres.get_agent(agent_id)
        if row is None:
            state["identity_ok"] = False
            state["identity_reason"] = "unknown_agent"
            span.set_attribute("identity.result", "unknown")
            return state
        if row.get("status") != "active":
            state["identity_ok"] = False
            state["identity_reason"] = f"agent_{row.get('status')}"
            span.set_attribute("identity.result", row.get("status"))
            return state
        state["agent"] = dict(row)
        state["identity_ok"] = True
        span.set_attribute("identity.result", "ok")
        span.set_attribute("agent.id", agent_id)
        return state


def node_check_semantic_intent(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.check_semantic_intent") as span:
        agent = state.get("agent", {})
        if not agent:
            state["semantic_flag"] = False
            state["semantic_score"] = 0.0
            return state
        # Embed the request text.
        text = state.get("request_text", "")
        vec = encode(text)
        # Compare to the agent's stored purpose vector.
        purpose_pid = agent.get("purpose_vec_id")
        score = 1.0  # Default: maximal divergence → flag.
        if purpose_pid:
            hits = qdrant.search_purpose(agent["id"], vec, limit=1)
            if hits:
                # Qdrant returns cosine similarity (0..1).
                cos_sim = float(hits[0].score)
                score = max(0.0, min(1.0, 1.0 - cos_sim))
        state["semantic_score"] = score
        state["semantic_flag"] = score > (1.0 - 0.72)  # threshold per doc §4.3
        span.set_attribute("semantic.score", score)
        span.set_attribute("semantic.flag", state["semantic_flag"])
        return state


def node_check_drift(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.check_behavioral_drift") as span:
        agent = state.get("agent", {})
        if not agent:
            state["drift_flag"] = False
            state["drift_score"] = 0.0
            return state
        text = state.get("request_text", "")
        vec = encode(text)
        # Update baseline (EMA, α=0.05 per doc §4.3)
        qdrant.upsert_baseline(agent["id"], vec)
        # Compare to baseline.
        sim = qdrant.search_baseline(agent["id"], vec)
        drift = max(0.0, min(1.0, 1.0 - sim))
        state["drift_score"] = drift
        # Threshold for flag: when divergence exceeds 0.30 (configurable).
        drift_threshold = 0.30
        state["drift_flag"] = drift > drift_threshold
        span.set_attribute("drift.score", drift)
        span.set_attribute("drift.flag", state["drift_flag"])
        # Phase 4 — high-priority flag emission on drift spike. See doc §6.3.
        if state["drift_flag"]:
            try:
                from gate.fabric import publisher  # Phase 10: relies on conftest clearing tests/unit/fabric from sys.path
                publisher.publish_flag(
                    flag_type="drift_spike",
                    request_id=state.get("request_id", ""),
                    agent_id=agent.get("id", ""),
                    resource=state.get("resource", ""),
                    evidence=[{"drift_score": drift, "threshold": drift_threshold}],
                    risk_score=drift,
                    otel_trace_id=current_trace_id_hex(),
                )
                metrics.record_flag("drift_spike")
            except Exception as exc:  # noqa: BLE001
                log.warning("publish_flag(drift_spike) failed: %r", exc)
        return state


def node_check_collusion(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.check_collusion") as span:
        agent = state.get("agent", {})
        if not agent:
            state["collusion_flag"] = False
            state["collusion_evidence"] = []
            return state
        # Record the current access into the agent's window.
        sensitivity = _resource_sensitivity(state.get("resource", ""))
        data_type = "high_sensitivity" if sensitivity == "high" else "default"
        redis_client.record_access(
            agent["id"], state.get("resource", ""), state.get("action", ""), data_type
        )
        # Look for a cross-agent pattern.
        # For Phase 2 we keep it simple: any agent that has touched >=2 distinct
        # high-sensitivity resources within the window is flagged.
        other_agents: list[str] = []
        try:
            # Naive: scan known agent IDs via PG. In production this would be
            # an index of recently-active agents kept in Redis.
            with postgres.cursor(dict_rows=True) as cur:
                cur.execute("SELECT id FROM agents WHERE status = 'active' AND id != %s LIMIT 20",
                            (agent["id"],))
                other_agents = [str(r["id"]) for r in cur.fetchall() or []]
        except Exception:  # noqa: BLE001
            other_agents = []

        flag, evidence = redis_client.has_collusion_pattern(
            [agent["id"], *other_agents], SENSITIVE_RESOURCE_TYPES, SETTINGS.collusion_window_minutes
        )
        state["collusion_flag"] = flag
        state["collusion_evidence"] = evidence[:10]
        span.set_attribute("collusion.flag", flag)
        span.set_attribute("collusion.evidence_count", len(evidence))
        # Phase 4 — emit high-priority flag + causal signal on collusion.
        # See doc §6.3 (collusion → flag + elevated-scrutiny signal to Heal).
        if flag:
            try:
                from gate.fabric import publisher  # Phase 10: relies on conftest clearing tests/unit/fabric from sys.path
                publisher.publish_flag(
                    flag_type="collusion_detected",
                    request_id=state.get("request_id", ""),
                    agent_id=agent.get("id", ""),
                    resource=state.get("resource", ""),
                    evidence=[{"agents_involved": e, "data_types": e.get("data_types", [])}
                              if isinstance(e, dict) else {"item": e}
                              for e in evidence[:10]],
                    risk_score=state.get("risk_score", 0.0) or 0.0,
                    otel_trace_id=current_trace_id_hex(),
                )
                # Components list is empty in Gate (Gate reasons about agents,
                # not pipeline components) — Heal uses `agents_involved` to
                # decide which components to bias. Components that touched
                # those agents will be inferred in Heal's handler.
                agents_involved = list({agent.get("id", "")} | {
                    e.get("agent_id", "") if isinstance(e, dict) else ""
                    for e in evidence
                } - {""})
                publisher.publish_causal_signal(
                    signal_type="elevated_scrutiny",
                    source="gate",
                    target="heal",
                    components=[],  # Gate → Heal semantics: agents_involved is primary.
                    agents_involved=agents_involved,
                    reason="collusion_detected",
                    resource=state.get("resource", ""),
                    otel_trace_id=current_trace_id_hex(),
                )
                metrics.record_flag("collusion_detected")
                metrics.record_signal_published("elevated_scrutiny")
            except Exception as exc:  # noqa: BLE001
                log.warning("publish_flag/elevated_scrutiny failed: %r", exc)
        return state


def node_evaluate_policy(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.evaluate_policy") as span:
        agent = state.get("agent", {})
        if not agent:
            state["opa_result"] = "deny"
            state["llm_called"] = False
            return state

        sensitivity = _resource_sensitivity(state.get("resource", ""))
        risk_score = _compute_risk_score(
            state.get("semantic_score", 0.0),
            state.get("drift_score", 0.0),
            state.get("collusion_flag", False),
            sensitivity,
        )
        state["risk_score"] = risk_score

        # Call OPA with the full context (per §4.3).
        opa_input = opa.build_input(
            agent=agent,
            resource=state.get("resource", ""),
            action=state.get("action", ""),
            risk_score=risk_score,
            semantic_flag=state.get("semantic_flag", False),
            drift_flag=state.get("drift_flag", False),
            collusion_flag=state.get("collusion_flag", False),
            resource_sensitivity=sensitivity,
        )
        opa_result = opa.evaluate(opa_input)
        state["opa_result"] = opa_result
        # Phase 5 — record OPA outcome in Prometheus.
        metrics.record_opa_call(opa_result)
        span.set_attribute("opa.result", opa_result)
        span.set_attribute("risk.score", risk_score)

        # If OPA result is ambiguous (escalate) or risk score is in the
        # ambiguous band, call the LLM for judgment.
        ambiguous = opa_result == "escalate" or (
            SETTINGS.low_threshold <= risk_score < SETTINGS.high_threshold
        )
        if ambiguous and SETTINGS.llm_enabled:
            with metrics.time_llm_call() as llm_state:
                llm_decision, llm_reason = litellm.judge(
                    agent_name=agent.get("name", ""),
                    purpose=agent.get("purpose_text", ""),
                    allowed_resources=agent.get("allowed_resources", []) or [],
                    trust_score=agent.get("trust_score", 1.0),
                    resource=state.get("resource", ""),
                    action=state.get("action", ""),
                    request_text=state.get("request_text", ""),
                    risk_score=risk_score,
                    semantic_flag=state.get("semantic_flag", False),
                    drift_flag=state.get("drift_flag", False),
                    collusion_flag=state.get("collusion_flag", False),
                )
                llm_state["outcome"] = "success"
            state["llm_called"] = True
            state["llm_reason"] = llm_reason
            # LLM overrides OPA in the ambiguous band. fail-closed means a
            # LLM "deny" is final.
            if llm_decision == "deny":
                state["opa_result"] = "deny"
            elif llm_decision == "allow" and opa_result != "escalate":
                state["opa_result"] = "allow"
            elif llm_decision == "escalate":
                state["opa_result"] = "escalate"
        else:
            # Either not ambiguous, or LLM disabled — record the skip so
            # the metric series has a "skipped" label value too.
            if ambiguous and not SETTINGS.llm_enabled:
                metrics.record_llm_call("skipped", 0.0)
            state["llm_called"] = False
            state["llm_reason"] = ""
        return state


def node_score_decision(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.score_decision") as span:
        risk_score = state.get("risk_score", 1.0)
        decision = _score_to_decision(
            risk_score,
            state.get("opa_result", "deny"),
            resource=state.get("resource", ""),
        )
        state["decision"] = decision
        # Phase 5 — record the risk score distribution + final decision in
        # Prometheus. These are the headline numbers for the Gate dashboard.
        metrics.record_risk_score(float(risk_score))
        metrics.record_decision(decision)
        reasons: list[str] = []
        if state.get("semantic_flag"):
            reasons.append("semantic_distance")
        if state.get("drift_flag"):
            reasons.append("behavioral_drift")
        if state.get("collusion_flag"):
            reasons.append("collusion_pattern")
        if state.get("opa_result") == "escalate":
            reasons.append("opa_escalate")
        if state.get("llm_called"):
            reasons.append(f"llm_judgment: {state.get('llm_reason', '')[:80]}")
        if state.get("identity_reason"):
            reasons.insert(0, state["identity_reason"])
        state["decision_reasons"] = reasons
        span.set_attribute("decision", decision)
        span.set_attribute("risk.score", state.get("risk_score", 0.0))
        return state


# ---------------------------------------------------------------------------
# Terminal nodes
# ---------------------------------------------------------------------------


def _persist_and_publish(state: GateState, decision: str) -> GateState:
    """Write audit log + publish to fabric. Shared by approve/block/escalate."""
    trace_id = current_trace_id_hex()
    state["otel_trace_id"] = trace_id or ""
    # Audit log row.
    audit.write_decision(
        request_id=state.get("request_id", ""),
        agent_id=state.get("agent_id", ""),
        resource=state.get("resource", ""),
        action=state.get("action", ""),
        request_text=state.get("request_text", ""),
        decision=decision,
        risk_score=state.get("risk_score", 0.0),
        semantic_flag=state.get("semantic_flag", False),
        drift_flag=state.get("drift_flag", False),
        collusion_flag=state.get("collusion_flag", False),
        opa_result=state.get("opa_result"),
        llm_called=state.get("llm_called", False),
        approver_email=None,
        scope=state.get("scope"),
        time_box_min=state.get("time_box_min"),
        otel_trace_id=state["otel_trace_id"],
    )
    # Fabric publish.
    from gate.fabric import publisher  # Phase 10: relies on conftest clearing tests/unit/fabric from sys.path
    publisher.publish_decision(
        request_id=state.get("request_id", ""),
        agent_id=state.get("agent_id", ""),
        decision=decision,
        risk_score=state.get("risk_score", 0.0),
        resource=state.get("resource", ""),
        action=state.get("action", ""),
        semantic_flag=state.get("semantic_flag", False),
        drift_flag=state.get("drift_flag", False),
        collusion_flag=state.get("collusion_flag", False),
        opa_result=state.get("opa_result"),
        llm_called=state.get("llm_called", False),
        reasons=state.get("decision_reasons", []),
        approver_email=None,
        otel_trace_id=state["otel_trace_id"],
    )
    return state


def node_approve(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.approve"):
        state["decision"] = "approve"
        return _persist_and_publish(state, "approve")


def node_block(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.block"):
        state["decision"] = "block"
        # The identity gate routes straight here (verify_identity -> block),
        # bypassing the scoring node that normally populates decision_reasons.
        # Make sure the reason is always recorded so the audit row and the
        # fabric event carry it (e.g. "unknown_agent", "agent_suspended").
        if not state.get("decision_reasons"):
            reasons: list[str] = []
            if state.get("identity_reason"):
                reasons.append(state["identity_reason"])
            if state.get("semantic_flag"):
                reasons.append("semantic_distance")
            if state.get("drift_flag"):
                reasons.append("behavioral_drift")
            if state.get("collusion_flag"):
                reasons.append("collusion_pattern")
            state["decision_reasons"] = reasons
        return _persist_and_publish(state, "block")


def node_escalate(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.escalate"):
        state["decision"] = "escalate"
        # Create the approval session in Redis.
        scope = {"action": state.get("action"), "resource": state.get("resource")}
        time_box_min = SETTINGS.default_time_box_minutes
        state["scope"] = scope
        state["time_box_min"] = time_box_min
        redis_client.create_approval_session(
            request_id=state.get("request_id", ""),
            agent_id=state.get("agent_id", ""),
            resource=state.get("resource", ""),
            action=state.get("action", ""),
            risk_score=state.get("risk_score", 0.0),
            reasons=state.get("decision_reasons", []),
            scope=scope,
            time_box_min=time_box_min,
        )
        # Phase 10 — best-effort notify human operators (Slack + email).
        # Failures are swallowed by the notifier; the escalation is
        # already persisted in Redis so the UI is always authoritative.
        try:
            import os
            from gate.services import notifier
            notifier.notify_approval_needed(
                request_id=state.get("request_id", ""),
                agent_id=state.get("agent_id", ""),
                resource=state.get("resource", ""),
                action=state.get("action", ""),
                risk_score=float(state.get("risk_score", 0.0) or 0.0),
                reasons=list(state.get("decision_reasons", []) or []),
                base_url=os.environ.get("TRYN_PUBLIC_URL", "http://localhost"),
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("notifier failed (non-fatal): %r", exc)
        # Don't write to audit log yet — the audit row is written when the
        # human decides (approve_scoped or block).
        return state


def node_approve_scoped(state: GateState) -> GateState:
    tracer = get_tracer()
    with tracer.start_as_current_span("gate.approve_scoped"):
        state["decision"] = "approve"
        return _persist_and_publish(state, "approve")


def node_wait_for_human(state: GateState) -> GateState:
    """Poll the Redis approval session. If approved → approve_scoped; else block.

    Phase 2 implementation: this node is only reached for the request lifecycle
    via /gate/approve and /gate/reject endpoints, not by the request flow
    itself. The /gate/approve endpoint looks up the Redis session and writes
    the final audit log row. We expose wait_for_human as a no-op here so the
    graph can be tested with a 'wait then resolve' helper if desired.
    """
    return state


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


def _after_identity(state: GateState) -> Literal["check_semantic_intent", "block"]:
    return "block" if not state.get("identity_ok", False) else "check_semantic_intent"


def _after_score(state: GateState) -> Literal["approve", "block", "escalate"]:
    return state.get("decision", "block")  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------


def build_graph():
    g = StateGraph(GateState)

    g.add_node("receive_request", node_receive_request)
    g.add_node("verify_identity", node_verify_identity)
    g.add_node("check_semantic_intent", node_check_semantic_intent)
    g.add_node("check_drift", node_check_drift)
    g.add_node("check_collusion", node_check_collusion)
    g.add_node("evaluate_policy", node_evaluate_policy)
    g.add_node("score_decision", node_score_decision)
    g.add_node("approve", node_approve)
    g.add_node("block", node_block)
    g.add_node("escalate", node_escalate)
    g.add_node("wait_for_human", node_wait_for_human)
    g.add_node("approve_scoped", node_approve_scoped)

    g.set_entry_point("receive_request")
    g.add_edge("receive_request", "verify_identity")
    g.add_conditional_edges("verify_identity", _after_identity, {
        "check_semantic_intent": "check_semantic_intent",
        "block": "block",
    })
    g.add_edge("check_semantic_intent", "check_drift")
    g.add_edge("check_drift", "check_collusion")
    g.add_edge("check_collusion", "evaluate_policy")
    g.add_edge("evaluate_policy", "score_decision")
    g.add_conditional_edges("score_decision", _after_score, {
        "approve": "approve",
        "block": "block",
        "escalate": "escalate",
    })
    g.add_edge("escalate", "wait_for_human")
    g.add_edge("wait_for_human", "approve_scoped")  # default path if helper resolves
    g.add_edge("wait_for_human", "block")
    g.add_edge("approve", END)
    g.add_edge("block", END)
    g.add_edge("approve_scoped", END)

    return g.compile()


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


def invoke(initial: dict[str, Any]) -> dict[str, Any]:
    """Run the graph once and return the final state."""
    graph = get_graph()
    return graph.invoke(initial)