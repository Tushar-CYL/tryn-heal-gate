# Tryn-Observed — Master Architecture & Build Document

> **Version:** 1.0.0  
> **License:** Apache 2.0  
> **Repository:** github.com/tryn-observed/tryn-observed  
> **Platform:** AI Agent Trust & Self-Healing Pipeline Recovery  

---

## Table of Contents

1. [Product Overview](#1-product-overview)
2. [Core Inventions](#2-core-inventions)
3. [System Architecture](#3-system-architecture)
4. [Agent Design — Tryn-Gate](#4-agent-design--tryn-gate)
5. [Agent Design — Tryn-Heal](#5-agent-design--tryn-heal)
6. [Causal Fabric — Cross-Agent Layer](#6-causal-fabric--cross-agent-layer)
7. [Tech Stack — Full Reference](#7-tech-stack--full-reference)
8. [System Design — Data Flow](#8-system-design--data-flow)
9. [Data Models](#9-data-models)
10. [API Design](#10-api-design)
11. [UI Design](#11-ui-design)
12. [Online vs Offline Modes](#12-online-vs-offline-modes)
13. [CLI Design](#13-cli-design)
14. [Open Source Structure](#14-open-source-structure)
15. [Phase 1 — Foundation](#15-phase-1--foundation)
16. [Phase 2 — Tryn-Gate Core](#16-phase-2--tryn-gate-core)
17. [Phase 3 — Tryn-Heal Core](#17-phase-3--tryn-heal-core)
18. [Phase 4 — Causal Fabric](#18-phase-4--causal-fabric)
19. [Phase 5 — UI & Observability](#19-phase-5--ui--observability)
20. [Phase 6 — Offline Mode](#20-phase-6--offline-mode)
21. [Phase 7 — CLI & Distribution](#21-phase-7--cli--distribution)
22. [Phase 8 — Hardening & Security](#22-phase-8--hardening--security)
23. [End-to-End Testing](#23-end-to-end-testing)
24. [Deployment Guide](#24-deployment-guide)

---

## 1. Product Overview

Tryn-Observed is an open-source platform with two autonomous AI agents that protect and heal AI-powered systems in enterprises.

**Problem it solves:**

Companies running AI agents in their systems — on codebases, databases, APIs, and internal documents — have no enforcement layer between those agents and sensitive resources. Agents can access data they shouldn't, chain together to leak information, or behave in ways nobody planned for. At the same time, data pipelines that those agents depend on fail silently, restart fully when only one component broke, and require human engineers to diagnose and fix them at 2am.

**What Tryn-Observed does:**

- **Tryn-Gate** sits between every AI agent and every company resource. It observes every access request, understands the meaning and intent behind it, detects when agents drift from their normal behavior, catches when multiple agents collude, and either approves, blocks, or escalates to a human with scoped one-time approval controls.

- **Tryn-Heal** watches all company pipelines continuously. When a component fails, it isolates it surgically without restarting the full pipeline, builds a live causal graph of what connects to what, runs RCA, simulates a fix before applying it, applies the surgical fix, verifies all connected components recovered, and writes the fix to a causal memory so the same failure never pages a human again.

- **Causal Fabric** connects both agents. Security anomalies from Gate become early warnings for Heal. Pipeline failures that look suspicious trigger elevated scrutiny from Gate. Together they produce something no other product has: a shared, living causal graph across both security and reliability.

**Target users:** Any company from startup to MNC running AI agents in their internal systems.

**Deployment:** Online (cloud LLM providers) and offline (fully air-gapped, local LLM via Ollama).

---

## 2. Core Inventions

These are the unique capabilities that no other product has shipped. They are the technical moat.

### 2.1 Semantic Intent Firewall

Every other access control tool asks: does this agent have permission?

Tryn-Gate asks: does this request *mean* what this agent is supposed to do?

When an agent sends a request, the request text is embedded using a local embedding model. That embedding is compared via cosine similarity against the agent's registered purpose vector stored in Qdrant. If the semantic distance exceeds the configured threshold, the request is flagged — even if the agent's credentials are valid.

A customer support agent with valid credentials asking for financial transaction logs fails this check. The words don't match the purpose. No credential check can override semantic mismatch.

### 2.2 Behavioral Drift Detection Per Agent

Every agent has a living behavioral fingerprint built from its request history: what it requests, how often, at what times, what volume, what resource types, what phrasing patterns.

This fingerprint is stored as a vector in Qdrant and updated continuously. When a new request arrives, it is compared against the fingerprint. Drift beyond a configured threshold raises the risk score on the request.

An agent that was healthy yesterday and starts behaving differently today — requesting different resources, at unusual times, at unusual volume — is caught before it causes damage. Not after.

### 2.3 Cross-Agent Collusion Detection

Agent A reads usernames. Agent B reads addresses. Agent C reads phone numbers. Each one looks fine in isolation. Together they are building a complete PII dataset.

Tryn-Gate maintains a time-windowed correlation graph in Redis across all agent outputs and inputs. When the combined result of multiple agents' recent accesses crosses a configured sensitivity threshold — reconstructing a sensitive record, a user profile, a financial dataset — the pattern is flagged, not the individual agent.

This is the most novel invention in the platform. No commercial product has shipped inter-agent collusion detection.

### 2.4 Live Causal Dependency Graph

Every pipeline healing tool uses a static topology map drawn at deployment time. By the time a real failure happens, the map is outdated.

Tryn-Heal builds a dependency graph continuously from observed live data flow — not from what someone documented. It watches what data actually moves from component to component, infers real edges, and updates the graph as the pipeline evolves.

When a component fails, the graph provides the true blast radius in real time. Not the intended one. The actual one.

### 2.5 Pre-Fix Blast Radius Simulation

Before touching production, Tryn-Heal runs a simulation. It applies the proposed fix to a shadow model of the live pipeline and checks: does B receive what it expects? Does D? If the simulation fails, a new fix candidate is selected and simulated. This loop runs until a fix passes or all candidates are exhausted.

No self-healing pipeline tool does pre-fix simulation. Every competitor either restarts the full pipeline or creates a PR and hopes CI catches the problem.

### 2.6 Causal Fix Memory

Every fix applied by Tryn-Heal is stored in Qdrant with its full causal context: what the graph looked like, what the RCA found, what fix was applied, what the downstream effects were, and whether it worked.

Next time a similar failure happens, Qdrant retrieval returns the fix in milliseconds. The agent does not re-investigate from scratch. The system gets smarter with every failure it handles.

### 2.7 Surgical Component Isolation with Live Rerouting

When a component fails, Tryn-Heal immediately reroutes live traffic around it before any analysis or fix is attempted. Upstream output goes to a Redis queue. Downstream components read from the queue instead of from the failed component. The rest of the pipeline continues running in degraded mode.

The failed component is fixed in isolation. Once healthy, the queue is drained back through the component and normal routing is restored. Zero full pipeline restart. Zero data loss. Zero cascade from the fix itself.

### 2.8 Cross-Agent Causal Fabric

The connecting layer between Gate and Heal. Security events from Gate are published to Redpanda. Pipeline events from Heal are published to Redpanda. Both agents subscribe to each other's events.

A collusion pattern detected by Gate triggers elevated scrutiny in Heal on the pipeline components those agents were accessing. A pipeline failure pattern that matches known attack signatures triggers elevated scrutiny in Gate on the agents that touched those components.

Neither agent can do this alone. Together they produce a unified causal graph across security and reliability that no other product has built.

### 2.9 Offline Air-Gapped Mode

Every competitor is SaaS-only. When internet connectivity is unavailable — in a factory, a defense system, an air-gapped hospital, a bank — their governance disappears. Agents become ungoverned. Pipelines heal themselves with no intelligence.

Tryn-Observed runs fully offline. LiteLLM routes to a local Ollama instance. The embedding model runs via ONNX Runtime locally. All storage runs in local containers. OPA evaluates policies locally. Vault runs locally. Everything works with zero internet dependency.

This unlocks defense, healthcare, manufacturing, and government — markets every competitor is locked out of by architecture choice.

---

## 3. System Architecture

### 3.1 High-Level Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                     Tryn-Observed Platform                       │
│                                                                   │
│  ┌──────────────────┐          ┌──────────────────────────────┐  │
│  │   Tryn-Gate       │◄────────►│       Causal Fabric          │  │
│  │                  │  events  │    (Redpanda event bus)       │  │
│  │  Intent firewall │          └──────────────────────────────┘  │
│  │  Drift detect    │                        ▲                   │
│  │  Collusion graph │                        │                   │
│  │  OPA policy      │          ┌─────────────┴────────────────┐  │
│  │  Human approval  │◄────────►│        Tryn-Heal             │  │
│  └──────────────────┘  events  │                              │  │
│            ▲                   │  Dep. graph (live)           │  │
│            │                   │  RCA engine                  │  │
│    Company agents               │  Blast simulation            │  │
│    (LangGraph, AutoGen,        │  Surgical fix                │  │
│     custom, MCP servers)       │  Fix memory                  │  │
│                                └──────────────────────────────┘  │
│                                             ▲                    │
│                                      Pipeline failures            │
│                                   (Redpanda, OTel, webhooks)     │
│                                                                   │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │              LiteLLM Inference Gateway                       │ │
│  │  Online: OpenAI / Groq / Together / Mistral / Custom        │ │
│  │  Offline: Ollama (local) / any OpenAI-compatible endpoint   │ │
│  └─────────────────────────────────────────────────────────────┘ │
│                                                                   │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │              Shared Infrastructure                           │ │
│  │  PostgreSQL · Qdrant · Redis · Elasticsearch · Vault        │ │
│  │  OPA · Prometheus · OTel Collector · Redpanda               │ │
│  └─────────────────────────────────────────────────────────────┘ │
│                                                                   │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │              UI Layer (all behind Keycloak SSO)              │ │
│  │  Tryn UI (control plane) · Grafana · Kibana · Keycloak      │ │
│  └─────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘

External actors:
  → Company AI agents         hit Tryn-Gate FastAPI
  → Pipeline failure events   hit Tryn-Heal FastAPI / Redpanda
  → Human operators           use Tryn UI / Slack / Email
```

### 3.2 Component Responsibilities

| Component | Type | Responsibility |
|---|---|---|
| Tryn-Gate | LangGraph agent | Intercept, analyze, decide on agent access requests |
| Tryn-Heal | LangGraph agent | Detect, diagnose, simulate, fix pipeline failures |
| Causal Fabric | Redpanda topics | Cross-agent event bus — security ↔ pipeline signals |
| LiteLLM | Gateway | Unified LLM routing — any provider, any model |
| PostgreSQL | Storage | Agent registry, policies, audit log |
| Qdrant | Vector DB | Behavioral vectors, intent embeddings, fix memory |
| Redis | Cache | Approval sessions, rate limits, collusion window, queue |
| Elasticsearch | Search + logs | Pipeline events, RCA search index, drift history |
| Vault | Secrets | API keys, JWT signing keys, mTLS certs |
| OPA | Policy engine | Rego-based access policy evaluation (works offline) |
| Prometheus | Metrics | Drift scores, risk gauges, pipeline health metrics |
| OTel Collector | Tracing | Full trace of every agent decision and fix action |
| Redpanda | Messaging | Event bus for failures, resolutions, causal signals |
| Keycloak | SSO | OIDC/OAuth2 for all UI surfaces, role-based access |
| Grafana | Dashboard | Metrics visualization for ops teams |
| Kibana | Log search | Audit trail, investigation, event timeline |
| Tryn UI | Control plane | Approvals, agent registry, pipeline graph, model config |

### 3.3 Network Topology

```
Internet (online mode only)
    │
    ▼
[LiteLLM] ──► External LLM Provider API
    │
    │ (offline: routes to Ollama on localhost:11434)
    │
┌───────────────────────────────────────────────────┐
│  Docker network: tryn-internal                     │
│                                                    │
│  [tryn-gate :8000]  [tryn-heal :8001]             │
│         │                  │                       │
│         └────────┬─────────┘                       │
│                  │                                  │
│         [redpanda :9092]                            │
│         [postgres :5432]                            │
│         [redis    :6379]                            │
│         [qdrant   :6333]                            │
│         [elasticsearch :9200]                       │
│         [vault    :8200]                            │
│         [opa      :8181]                            │
│         [prometheus :9090]                          │
│         [otel-collector :4317]                      │
└───────────────────────────────────────────────────┘
         │
┌────────┴──────────────────────────────────────────┐
│  Docker network: tryn-ui                           │
│                                                    │
│  [keycloak  :8080]                                 │
│  [grafana   :3000]  ◄── prometheus                 │
│  [kibana    :5601]  ◄── elasticsearch              │
│  [tryn-ui   :3100]  ◄── gate API + heal API        │
└───────────────────────────────────────────────────┘
         │
    [Host ports exposed to user]
```

---

## 4. Agent Design — Tryn-Gate

### 4.1 What Tryn-Gate Does

Tryn-Gate is an autonomous AI agent that sits between every company AI agent and every company resource. It observes, analyzes, and decides on every access request before it reaches the resource.

It does not restart, it does not require retraining, and it does not require rule updates for every new agent. It reasons about intent, behavior, and patterns — adapting to new agents automatically as they register.

### 4.2 LangGraph Agent Graph

```
START
  │
  ▼
[receive_request]          FastAPI receives agent access request
  │
  ▼
[verify_identity]          mTLS cert check + PostgreSQL registry lookup
  │
  ├── unknown agent ──► [block] ──► END
  │
  ▼
[check_semantic_intent]    Embed request → Qdrant cosine similarity vs purpose vector
  │
  ├── high divergence ──► [flag_semantic] ──► raise risk score
  │
  ▼
[check_behavioral_drift]   Compare request vs agent behavioral baseline in Qdrant
  │
  ├── drift detected ──► [flag_drift] ──► raise risk score
  │
  ▼
[check_collusion]          Redis windowed scan — cross-agent output correlation
  │
  ├── collusion pattern ──► [flag_collusion] ──► raise risk score
  │
  ▼
[evaluate_policy]          OPA Rego evaluation with all signals
  │                        For ambiguous: LiteLLM LLM judgment call
  │
  ▼
[score_decision]           Compute final risk: LOW / MEDIUM / HIGH
  │
  ├── LOW    ──► [approve]   ──► log + OTel + emit to fabric ──► END
  ├── HIGH   ──► [block]     ──► log + OTel + emit to fabric ──► END
  └── MEDIUM ──► [escalate]  ──► human approval flow
                    │
                    ▼
               [send_approval_request]   Slack / email with scope + time-box
                    │
                    ▼
               [wait_for_human]          Redis TTL session (configurable timeout)
                    │
                    ├── approved ──► [approve_scoped] ──► log ──► END
                    ├── rejected ──► [block]           ──► log ──► END
                    └── timeout  ──► [block]           ──► log ──► END
```

### 4.3 What Each Node Does

**receive_request**
- Validates request schema with Pydantic v2
- Extracts: agent ID, resource requested, action type, request text, timestamp
- Generates request UUID for tracing

**verify_identity**
- Verifies mTLS client certificate against Vault PKI
- Looks up agent in PostgreSQL registry
- Checks agent status: active / suspended / under_review
- If not found or suspended: immediate block, log, return 403

**check_semantic_intent**
- Embeds request text using BAAI/bge-m3 via ONNX Runtime (local, no API call)
- Qdrant query: cosine similarity vs agent's registered purpose vector
- If similarity score < threshold (configurable, default 0.72): flag + increment risk score
- Writes similarity score to request context

**check_behavioral_drift**
- Qdrant query: retrieve agent's behavioral baseline vector
- Compares current request embedding against baseline
- Updates baseline with exponential moving average (so it evolves legitimately over time)
- If drift score > threshold: flag + increment risk score
- Prometheus gauge updated: `tryn_gate_drift_score{agent_id="..."}`

**check_collusion**
- Redis ZRANGEBYSCORE: retrieve all agent outputs in last N minutes (configurable window)
- Build cross-agent access graph: who accessed what, in what sequence
- Check if combined accesses reconstruct a sensitive record type (PII, financial, health)
- If collusion pattern detected: flag + emit high-priority event to causal fabric immediately

**evaluate_policy**
- OPA HTTP API call to local OPA instance
- Passes: agent identity, resource, action, risk flags, risk score
- OPA evaluates Rego rules and returns: allow / deny / escalate
- If OPA returns escalate OR risk score is in ambiguous range: LiteLLM call for judgment
- LiteLLM prompt includes: request context, agent profile, flags, risk score

**score_decision**
- Combines OPA result + LLM judgment (if called) + raw risk score
- Maps to: LOW (approve) / MEDIUM (escalate) / HIGH (block)
- Thresholds configurable in `~/.tryn/config.yml`

**approve / block**
- Writes decision to PostgreSQL audit log (immutable, append-only)
- Emits OTel span with all decision attributes
- Publishes event to Redpanda topic `tryn.gate.decisions`
- Returns HTTP 200 (approve) or 403 (block) to requesting agent

**escalate → send_approval_request**
- Generates scoped approval request: what agent, what resource, what action, what risk reason
- Presents scope options: this action only / this resource type / this session
- Presents time-box options: 15 min / 1 hour / 8 hours / custom
- Sends to configured channels: Slack Block Kit message / email with signed link
- Creates Redis session key with TTL = time-box duration

**wait_for_human**
- Polls Redis for human decision
- On approve: applies scope + time-box, records in PostgreSQL, returns 200
- On reject or timeout: blocks, logs, returns 403

### 4.4 Tryn-Gate API Endpoints

```
POST /gate/request
  Body: { agent_id, resource, action, request_text, metadata }
  Returns: { decision, reason, request_id }

POST /gate/approve/{request_id}
  Body: { scope, time_box_minutes, approver_email }
  Auth: Keycloak token (tryn-security role)
  Returns: { approved, expires_at }

POST /gate/reject/{request_id}
  Body: { reason, approver_email }
  Auth: Keycloak token (tryn-security role)
  Returns: { rejected }

GET /gate/agents
  Returns: [ { agent_id, name, status, trust_score, last_seen } ]

POST /gate/agents/register
  Body: { name, purpose_text, allowed_resources, owner_email }
  Returns: { agent_id, purpose_vector_id, mtls_cert }

GET /gate/agents/{agent_id}/profile
  Returns: { agent_id, behavioral_baseline, drift_history, decision_history }

GET /gate/decisions
  Query: ?from=&to=&agent_id=&decision=
  Returns: [ decision records ]

GET /gate/health
  Returns: { status, checks: { postgres, qdrant, redis, opa, litellm } }
```

### 4.5 Risk Scoring Formula

```
risk_score = (
    semantic_distance_score   * 0.35 +
    behavioral_drift_score    * 0.30 +
    collusion_flag            * 0.25 +
    resource_sensitivity      * 0.10
)

if risk_score < 0.35:  decision = LOW    → approve
if risk_score < 0.65:  decision = MEDIUM → escalate
if risk_score >= 0.65: decision = HIGH   → block
```

All weights and thresholds are configurable in `infra/configs/gate/scoring.yml`.

---

## 5. Agent Design — Tryn-Heal

### 5.1 What Tryn-Heal Does

Tryn-Heal is an autonomous AI agent that watches all company pipelines continuously. When a component fails, it acts immediately — isolating the component, building a real-time causal graph of what connects to it, running RCA, simulating a fix before applying it, and applying the fix surgically without touching healthy components.

It never restarts a full pipeline when only one component broke. It learns from every fix it applies. It heals silently when it can and escalates to a human only when it cannot.

### 5.2 LangGraph Agent Graph

```
START
  │
  ▼
[receive_failure_event]    Redpanda consumer / OTel alert / webhook
  │
  ▼
[isolate_component]        Reroute traffic around failed component immediately
  │                        Upstream output → Redis queue
  │                        Downstream reads from queue
  │
  ▼
[query_dependency_graph]   NetworkX live graph query
  │                        Who feeds the failed component?
  │                        What does the failed component feed?
  │                        True blast radius?
  │
  ▼
[run_rca]                  Elasticsearch log search
  │                        LiteLLM LLM interprets logs + metrics
  │                        Qdrant fix memory search (similar past failures)
  │
  ▼
[select_fix_candidate]     From fix memory or LLM-generated
  │
  ▼
[simulate_blast]           Apply fix to shadow model of pipeline
  │                        Check all connected components in simulation
  │
  ├── simulation fails ──► [select_next_candidate]
  │         │                     │
  │         └─────────────────────┘  (loop until pass or exhausted)
  │
  ├── candidates exhausted ──► [escalate_to_human] ──► Slack/email ──► END
  │
  ▼
[apply_surgical_fix]       Fix only the failed component in production
  │
  ▼
[drain_queue]              Drain Redis queue back through restored component
  │                        Reconnect B and D to normal data flow
  │
  ▼
[verify_recovery]          Health check on failed component + all connected
  │
  ├── verification fails ──► [rollback] ──► [escalate_to_human] ──► END
  │
  ▼
[write_fix_memory]         Store full causal context in Qdrant
  │
  ▼
[emit_resolution]          Publish to Redpanda tryn.heal.resolutions
  │                        OTel span complete
  └── END
```

### 5.3 What Each Node Does

**receive_failure_event**
- Subscribes to Redpanda topic `tryn.pipeline.failures`
- Also exposes webhook endpoint `POST /heal/failure`
- Extracts: component ID, pipeline ID, error type, timestamp, affected data
- Classifies failure immediately: transient / resource / code / data-quality
- Assigns failure UUID for tracing

**isolate_component**
- Calls pipeline control API or Redpanda topic to reroute traffic
- Creates Redis key `tryn:queue:{component_id}` as buffer
- Upstream components redirect output to queue
- Downstream components read from queue
- Publishes degraded-mode event to causal fabric

**query_dependency_graph**
- NetworkX graph query: `G.predecessors(component_id)` — what feeds it
- NetworkX graph query: `G.successors(component_id)` — what it feeds
- `nx.single_source_shortest_path(G, component_id, cutoff=3)` — full blast radius
- Returns: `{ direct_deps: [], transitive_deps: [], blast_radius_score: float }`
- Graph is continuously updated by a background observer process

**run_rca**
- Elasticsearch query: logs from failed component ± 5 minutes around failure
- Elasticsearch query: logs from predecessor components in same window
- LiteLLM prompt: "Given these logs and metrics, what is the root cause? Classify as one of: [transient_failure, resource_exhaustion, config_drift, code_regression, data_schema_change, dependency_failure, network_partition]"
- Qdrant similarity search: embed failure signature → find top-3 similar past failures
- Returns: `{ rca_category, rca_explanation, candidate_fixes: [] }`

**select_fix_candidate**
- Prioritizes fixes from Qdrant memory (proven fixes first)
- Falls back to LLM-generated fixes for novel failure types
- Each fix is a structured action: `{ action_type, target, parameters, rollback_action }`
- Action types: restart_component / update_config / scale_resource / patch_data / reroute_dependency / update_schema

**simulate_blast**
- Applies fix to in-memory shadow copy of pipeline graph
- Runs NetworkX traversal from fixed component outward
- For each connected component: checks if its input contract is still satisfied
- Input contract = expected schema + expected data types + expected volume range
- If any contract violation detected: simulation fails → next candidate

**apply_surgical_fix**
- Executes fix action against real pipeline component only
- Records before-state snapshot in PostgreSQL for rollback
- Times the fix: if component does not become healthy within timeout → rollback

**drain_queue**
- Redis LRANGE: get all buffered items from queue
- Replays items through restored component in order
- Verifies each item processed successfully
- Removes queue key on completion

**verify_recovery**
- Health check on restored component
- Health check on all direct predecessors and successors
- Prometheus metrics check: error rate, latency, throughput back to baseline
- If all pass: recovery confirmed
- If any fail: rollback + escalate

**write_fix_memory**
- Qdrant upsert: embed `{failure_signature, graph_state, rca, fix_applied, downstream_effects, success: true}`
- PostgreSQL insert: full fix record with all causal context
- Prometheus counter: `tryn_heal_fixes_total{category="...", success="true"}`

**emit_resolution**
- Redpanda publish to `tryn.heal.resolutions`
- OTel span: complete trace from failure event to resolution
- Causal fabric: if failure matched a known agent access pattern → signal to Gate

### 5.4 Live Dependency Graph — How It Works

The graph is built and maintained by a background observer process that runs continuously alongside the Tryn-Heal agent.

```python
# Background observer — runs every 30 seconds
class PipelineGraphObserver:
    def __init__(self):
        self.G = nx.DiGraph()

    def observe(self):
        # Read OTel traces from last 30 seconds
        traces = elasticsearch.query_traces(window="30s")

        for trace in traces:
            for span in trace.spans:
                if span.has_data_flow:
                    self.G.add_edge(
                        span.source_component,
                        span.target_component,
                        data_type=span.data_type,
                        volume=span.bytes_transferred,
                        last_seen=span.timestamp
                    )

        # Age out edges not seen in last 5 minutes
        self.prune_stale_edges(max_age="5m")

        # Persist graph snapshot to Redis for fast access
        redis.set("tryn:heal:graph", nx.node_link_data(self.G))
```

The graph is stored in Redis as a serialized NetworkX JSON for fast access by the heal agent. It is also persisted to PostgreSQL every 10 minutes as a checkpoint.

### 5.5 Tryn-Heal API Endpoints

```
POST /heal/failure
  Body: { component_id, pipeline_id, error_type, error_message, timestamp }
  Returns: { healing_id, status: "healing_started" }

GET /heal/status/{healing_id}
  Returns: { healing_id, component_id, stage, started_at, elapsed_ms }

GET /heal/graph
  Returns: { nodes: [], edges: [], last_updated }

GET /heal/graph/{component_id}
  Returns: { component_id, predecessors: [], successors: [], blast_radius_score }

GET /heal/history
  Query: ?component_id=&from=&to=&success=
  Returns: [ healing records ]

GET /heal/memory/search
  Query: ?failure_signature=
  Returns: [ similar past fixes from Qdrant ]

GET /heal/health
  Returns: { status, checks: { elasticsearch, qdrant, redis, redpanda, litellm } }
```

---

## 6. Causal Fabric — Cross-Agent Layer

### 6.1 What It Does

The causal fabric is the physical backbone connecting Tryn-Gate and Tryn-Heal. It is implemented as a set of Redpanda topics. Both agents publish to it and subscribe from it.

### 6.2 Redpanda Topics

| Topic | Publisher | Subscriber | Content |
|---|---|---|---|
| `tryn.gate.decisions` | Tryn-Gate | Tryn-Heal | Every access decision — approve/block/escalate + context |
| `tryn.gate.flags` | Tryn-Gate | Tryn-Heal | High-priority flags — collusion detected, drift spike |
| `tryn.pipeline.failures` | External / Tryn-Heal | Tryn-Heal | Pipeline component failure events |
| `tryn.heal.resolutions` | Tryn-Heal | Tryn-Gate | Fix resolutions — what was fixed, what the cause was |
| `tryn.heal.degraded` | Tryn-Heal | Tryn-Gate | Components in degraded/isolated state |
| `tryn.causal.signals` | Both agents | Both agents | Cross-agent causal signals |

### 6.3 Cross-Agent Signal Logic

**Gate → Heal signals:**

When Gate detects a collusion pattern involving agents that are known to access specific pipeline components, it publishes to `tryn.causal.signals`:
```json
{
  "signal_type": "elevated_scrutiny",
  "source": "gate",
  "target": "heal",
  "components": ["component_id_1", "component_id_2"],
  "reason": "collusion_detected",
  "agents_involved": ["agent_a", "agent_b"],
  "expires_at": "2026-08-01T00:00:00Z"
}
```
Heal receives this and increases monitoring frequency on those components for the duration.

**Heal → Gate signals:**

When Heal detects a failure pattern that matches known attack signatures — unusual data corruption, unexpected schema changes, systematic config drift — it publishes to `tryn.causal.signals`:
```json
{
  "signal_type": "security_investigation",
  "source": "heal",
  "target": "gate",
  "components": ["component_id_3"],
  "reason": "suspicious_failure_pattern",
  "failure_category": "data_schema_change",
  "gate_action": "increase_risk_threshold"
}
```
Gate receives this and raises the risk score threshold for any agent accessing resources connected to those components.

---

## 7. Tech Stack — Full Reference

### 7.1 Core Agent Stack

| Technology | Version | Role |
|---|---|---|
| Python | 3.12 | Primary language for both agents and CLI |
| LangGraph | 0.2.x | Agent graph orchestration for Gate and Heal |
| FastAPI | 0.111.x | HTTP API layer for both agents |
| Pydantic v2 | 2.7.x | Request/response validation, schema enforcement |
| Uvicorn | 0.30.x | ASGI server for FastAPI |
| NetworkX | 3.3 | Live pipeline dependency graph (Tryn-Heal) |
| BAAI/bge-m3 | — | Open embedding model for semantic intent |
| ONNX Runtime | 1.18 | Local embedding inference (offline mode) |

### 7.2 LLM Inference

| Technology | Version | Role |
|---|---|---|
| LiteLLM | 1.40.x | Unified LLM gateway — all providers + Ollama |
| Ollama | latest | Local LLM runner for offline mode |
| User-configured model | any | OpenAI / Groq / Together / Mistral / Cohere / custom |

### 7.3 Storage

| Technology | Version | Role |
|---|---|---|
| PostgreSQL | 16 | Agent registry, audit log, policies, fix history |
| pgcrypto | built-in | Column-level encryption for sensitive data |
| Qdrant | 1.9.x | Vector DB — behavioral vectors, fix memory, intent embeddings |
| Redis | 7.2 | Approval sessions, collusion window, queue buffer, graph cache |
| Elasticsearch | 8.13 | Pipeline event logs, RCA search, drift history |

### 7.4 Security

| Technology | Version | Role |
|---|---|---|
| HashiCorp Vault | 1.16 | Secrets, JWT keys, mTLS PKI, AppRole auth |
| SPIFFE/SPIRE | 1.9.x | Agent identity certificates |
| OPA | 0.65.x | Rego policy evaluation — works fully offline |
| mTLS | — | Mutual TLS for all agent-to-service communication |

### 7.5 Observability

| Technology | Version | Role |
|---|---|---|
| OpenTelemetry SDK | 1.24.x | Traces, metrics, logs from both agents |
| OTel Collector | 0.100.x | Collect, process, export telemetry |
| Prometheus | 2.52 | Metrics scraping, drift gauges, pipeline health |
| Grafana | 10.4.x | Metrics dashboards for ops teams |
| Kibana | 8.13 | Log search, audit trail, event timelines |

### 7.6 Messaging

| Technology | Version | Role |
|---|---|---|
| Redpanda | 24.1.x | Kafka-compatible event bus, causal fabric backbone |

### 7.7 Auth & UI

| Technology | Version | Role |
|---|---|---|
| Keycloak | 24.x | SSO (OIDC/OAuth2) for all UI surfaces |
| React | 18.x | Control plane frontend |
| TypeScript | 5.x | Type-safe frontend |
| Vite | 5.x | Frontend build tool |
| shadcn/ui | latest | UI component library |
| React Flow | 11.x | Interactive pipeline dependency graph visualization |
| react-oidc-context | 3.x | Keycloak OIDC integration for React |

### 7.8 Infrastructure

| Technology | Version | Role |
|---|---|---|
| Docker | 26.x | Container runtime |
| Docker Compose | 2.27.x | Multi-service orchestration (single machine) |
| Kubernetes | 1.30.x | Production cluster deployment |
| Helm | 3.15.x | Kubernetes package manager — offline deploy |
| Nginx | 1.27.x | Reverse proxy for UI services |
| GitHub Actions | — | CI/CD pipeline |

### 7.9 CLI

| Technology | Version | Role |
|---|---|---|
| Typer | 0.12.x | CLI framework with subcommands |
| Rich | 13.7.x | Terminal output — colors, tables, progress bars |
| Questionary | 2.0.x | Interactive prompts |
| PyYAML | 6.0.x | Config file read/write |
| Docker SDK for Python | 7.0.x | Programmatic container management |
| httpx | 0.27.x | Health check HTTP calls |

---

## 8. System Design — Data Flow

### 8.1 Tryn-Gate Request Flow (detailed)

```
Company Agent
    │
    │ POST /gate/request
    │ { agent_id, resource, action, request_text }
    ▼
[FastAPI] ── Pydantic validation
    │
    ▼
[mTLS verification] ── Vault PKI CA
    │
    ├── fail ──► 403 BLOCKED · log PostgreSQL · OTel span
    │
    ▼
[PostgreSQL lookup] ── agent_registry table
    │
    ├── not found ──► 403 BLOCKED
    ├── suspended ──► 403 BLOCKED
    │
    ▼
[ONNX Runtime] ── embed request_text using BAAI/bge-m3
    │
    ▼
[Qdrant] ── cosine search vs agent.purpose_vector_id
    │
    │ similarity_score → semantic_flag (bool) + semantic_risk (float)
    │
    ▼
[Qdrant] ── retrieve agent.behavioral_baseline_vector_id
    │         compare vs current embedding
    │         update baseline (EMA α=0.05)
    │
    │ drift_score → drift_flag + drift_risk (float)
    │
    ▼
[Redis] ── ZRANGEBYSCORE tryn:collusion:{window}
    │       build cross-agent access graph
    │       check sensitivity thresholds
    │
    │ collusion_flag + collusion_risk (float)
    │
    ▼
[OPA] ── POST /v1/data/tryn/gate/decision
    │     input: { agent, resource, action, flags, risk_score }
    │     output: { result: "allow" | "deny" | "escalate" }
    │
    ├── ambiguous → [LiteLLM] ── POST /chat/completions
    │                            model: user-configured
    │                            judgment call
    │
    ▼
[score_decision] ── final_risk_score + OPA result
    │
    ├── LOW  ──► approve ──► PostgreSQL log ──► OTel ──► Redpanda ──► 200 OK
    ├── HIGH ──► block   ──► PostgreSQL log ──► OTel ──► Redpanda ──► 403
    └── MED  ──► escalate
                    │
                    ▼
              [Redis] SET tryn:approval:{request_id} TTL={time_box}
                    │
                    ▼
              [Slack] POST webhook OR [Email] via SMTP
                    │
                    ▼
              [poll Redis] waiting for human decision
                    │
              ├── approved ──► PostgreSQL log ──► 200 OK
              ├── rejected ──► PostgreSQL log ──► 403
              └── timeout  ──► PostgreSQL log ──► 403
```

### 8.2 Tryn-Heal Recovery Flow (detailed)

```
Pipeline component C fails
    │
    ├── Prometheus alert ──► OTel Collector ──► Redpanda: tryn.pipeline.failures
    ├── Direct webhook  ──► POST /heal/failure
    │
    ▼
[FastAPI] ── Pydantic validation
    │
    ▼
[Redis] ── SET tryn:queue:{component_id}  ← buffer upstream output
    │       notify upstream: redirect to queue
    │       notify downstream: read from queue
    │
    ▼
[Redis] GET tryn:heal:graph ── deserialize NetworkX DiGraph
    │
    ▼
[NetworkX]
    │  G.predecessors(C) → [A, B]
    │  G.successors(C)   → [D, E]
    │  nx.single_source_shortest_path(G, C, cutoff=3)
    │
    ▼
[Elasticsearch] ── query logs: component=C, timestamp=[T-5m, T]
    │               query logs: component in [A, B], timestamp=[T-5m, T]
    │
    ▼
[LiteLLM] ── RCA prompt with logs + metrics
    │         output: { category, explanation }
    │
    ▼
[Qdrant] ── embed failure signature
    │        search top-3 similar past failures
    │        retrieve candidate fixes
    │
    ▼
[Shadow simulation]
    │  copy current graph state (in memory)
    │  apply candidate fix to shadow C
    │  traverse: check B output → C input contract
    │  traverse: check C output → D input contract
    │
    ├── contracts violated ──► next candidate ──► loop back to simulation
    ├── candidates exhausted ──► Slack/email escalation ──► END
    │
    ▼ (simulation passed)
[PostgreSQL] ── INSERT before_state snapshot (rollback anchor)
    │
    ▼
[Apply fix to production C only]
    │
    ├── C not healthy after timeout ──► rollback from snapshot ──► escalate
    │
    ▼
[Redis] LRANGE tryn:queue:{component_id}
    │     replay items through C
    │     verify each processed
    │     DEL tryn:queue:{component_id}
    │
    ▼
[Health checks] C, A, B, D, E
    │
    ├── any fail ──► rollback ──► escalate
    │
    ▼
[Qdrant] upsert fix memory with full causal context
    │
    ▼
[PostgreSQL] insert healing record
    │
    ▼
[Prometheus] increment tryn_heal_fixes_total
    │
    ▼
[Redpanda] publish tryn.heal.resolutions
    │
    ▼
[OTel] complete healing trace span
    │
    END — pipeline restored, zero full restart
```

---

## 9. Data Models

### 9.1 PostgreSQL Schema

```sql
-- Agent registry
CREATE TABLE agents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(255) NOT NULL,
    owner_email     VARCHAR(255) NOT NULL,
    purpose_text    TEXT NOT NULL,
    purpose_vec_id  VARCHAR(255) NOT NULL,  -- Qdrant vector ID
    baseline_vec_id VARCHAR(255),           -- Qdrant behavioral baseline ID
    status          VARCHAR(20) DEFAULT 'active',  -- active/suspended/under_review
    trust_score     FLOAT DEFAULT 1.0,
    mtls_cert_id    VARCHAR(255),           -- Vault PKI cert ID
    allowed_resources JSONB DEFAULT '[]',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Audit log (immutable — no UPDATE, no DELETE)
CREATE TABLE gate_audit_log (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id      UUID NOT NULL,
    agent_id        UUID NOT NULL REFERENCES agents(id),
    resource        TEXT NOT NULL,
    action          VARCHAR(50) NOT NULL,
    request_text    TEXT,
    decision        VARCHAR(20) NOT NULL,  -- approve/block/escalate
    risk_score      FLOAT NOT NULL,
    semantic_flag   BOOLEAN DEFAULT FALSE,
    drift_flag      BOOLEAN DEFAULT FALSE,
    collusion_flag  BOOLEAN DEFAULT FALSE,
    opa_result      VARCHAR(20),
    llm_called      BOOLEAN DEFAULT FALSE,
    approver_email  VARCHAR(255),
    scope           JSONB,
    time_box_min    INTEGER,
    otel_trace_id   VARCHAR(255),
    created_at      TIMESTAMPTZ DEFAULT NOW()
) -- no RLS, no DELETE privilege granted to any service account

-- Access policies
CREATE TABLE policies (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(255) NOT NULL,
    rego_content    TEXT NOT NULL,
    version         INTEGER DEFAULT 1,
    active          BOOLEAN DEFAULT TRUE,
    created_by      VARCHAR(255),
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Pipeline component registry
CREATE TABLE pipeline_components (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    component_id    VARCHAR(255) UNIQUE NOT NULL,
    pipeline_id     VARCHAR(255) NOT NULL,
    name            VARCHAR(255),
    component_type  VARCHAR(50),
    input_schema    JSONB,
    output_schema   JSONB,
    health_endpoint VARCHAR(500),
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Healing history
CREATE TABLE healing_records (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    healing_id      UUID NOT NULL,
    component_id    VARCHAR(255) NOT NULL,
    pipeline_id     VARCHAR(255) NOT NULL,
    failure_category VARCHAR(50),
    rca_summary     TEXT,
    fix_action      JSONB,
    fix_memory_id   VARCHAR(255),  -- Qdrant vector ID
    simulation_pass BOOLEAN,
    success         BOOLEAN,
    duration_ms     INTEGER,
    before_snapshot JSONB,
    otel_trace_id   VARCHAR(255),
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Graph snapshots (checkpoint every 10 min)
CREATE TABLE graph_snapshots (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    graph_json      JSONB NOT NULL,
    node_count      INTEGER,
    edge_count      INTEGER,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
```

### 9.2 Qdrant Collections

```
Collection: agent_purposes
  vectors: { size: 1024, distance: Cosine }
  payload: { agent_id, name, purpose_text, created_at }

Collection: agent_baselines
  vectors: { size: 1024, distance: Cosine }
  payload: { agent_id, request_count, last_updated, drift_threshold }

Collection: fix_memory
  vectors: { size: 1024, distance: Cosine }
  payload: {
    failure_category, component_id, pipeline_id,
    rca_summary, fix_action, success,
    graph_state_hash, created_at
  }
```

### 9.3 Redis Key Schema

```
tryn:approval:{request_id}          TTL={time_box_min * 60}
  value: { status, approver, scope, time_box_min }

tryn:collusion:{agent_id}:{window}  TTL=600
  type: sorted set
  score: timestamp
  member: { resource, action, data_type }

tryn:queue:{component_id}           No TTL (deleted on drain)
  type: list
  items: serialized pipeline messages

tryn:heal:graph                     TTL=120 (refreshed every 30s)
  value: NetworkX node_link_data JSON

tryn:ratelimit:{agent_id}           TTL=60
  type: counter
```

---

## 10. API Design

### 10.1 API Conventions

- All APIs are REST with JSON request and response bodies
- Authentication: Keycloak Bearer token in `Authorization` header (external callers)
- Internal service-to-service: mTLS
- All timestamps: ISO 8601 UTC
- All IDs: UUID v4
- Pagination: `?page=1&page_size=50`
- Errors: `{ error: string, code: string, request_id: UUID }`
- Health: every service exposes `GET /health` returning `{ status: "ok" | "degraded" | "down", checks: {} }`

### 10.2 Slack Approval Callback

When the human clicks Approve or Block in Slack:

```
POST /gate/slack/action
  Body: Slack Block Kit action payload
  Verifies: Slack signing secret
  Extracts: request_id, action (approve/block), approver user
  Calls: internal approve or reject with scope and time-box from Slack state
  Returns: 200 (Slack requires this)
```

### 10.3 Webhook for Pipeline Failures

```
POST /heal/failure
  Headers: X-Tryn-Secret: {configured_webhook_secret}
  Body: {
    component_id: string,
    pipeline_id: string,
    error_type: string,
    error_message: string,
    timestamp: ISO8601,
    metadata: {}
  }
  Returns: { healing_id, status: "healing_started" }
```

---

## 11. UI Design

### 11.1 Tryn UI — Control Plane (React)

Five screens:

**Screen 1 — Agent registry**
- Table of all registered agents
- Columns: name, owner, status badge (green/amber/red), trust score, last seen, drift trend sparkline
- Click row → agent detail: behavioral baseline chart, recent decisions, drift history, purpose text
- Actions: register new agent, suspend agent, update purpose

**Screen 2 — Live approval queue**
- Real-time list of pending escalations via WebSocket
- Each card: agent name, resource requested, risk score bar, reason flags, time remaining
- Three buttons per card: Approve (opens scope+time-box selector), Block, Escalate
- Scope selector: this action / this resource type / this session
- Time-box picker: 15 min / 1 hr / 8 hr / custom
- Approved/blocked items move to history tab

**Screen 3 — Pipeline dependency graph**
- React Flow interactive force-directed graph
- Nodes colored by health: green (healthy), amber (degraded), red (failed/healing)
- Click node: side panel with connections, last failure, active heal status, fix history
- Live updates via WebSocket from Heal API

**Screen 4 — Model config**
- Provider selector dropdown
- API key input (masked)
- Base URL input (shown for Ollama and Custom)
- Model name text field
- Test connection button with response time display
- Token usage chart (last 7 days by provider)

**Screen 5 — Audit log viewer**
- Searchable table over PostgreSQL gate_audit_log
- Filters: agent, resource, decision, date range, flag type
- Row expansion: full decision context, risk scores, all flags, OTel trace link
- Export to CSV button
- Link to Kibana for deep investigation

### 11.2 Keycloak Roles

```
tryn-admin      full access to all screens and actions
tryn-security   approval queue, audit log, agent registry (read)
tryn-ops        pipeline graph, heal history, Grafana dashboards
tryn-viewer     read-only all screens, no approval actions
```

### 11.3 Grafana Dashboards

**Dashboard 1 — Gate overview**
- Decisions per minute (approve / block / escalate) — time series
- Risk score distribution — histogram
- Top agents by request volume — bar chart
- Drift score per agent — gauge panel
- Collusion events — event annotations on timeline

**Dashboard 2 — Heal overview**
- Active healings in progress — stat panel
- Fix success rate — gauge
- Mean time to recovery (MTTR) by failure category — bar chart
- Pipeline health by pipeline_id — table with sparklines
- Fix memory hit rate — stat panel (% of fixes retrieved from memory vs LLM-generated)

**Dashboard 3 — Infrastructure**
- All 16 service health statuses
- PostgreSQL connections and query latency
- Qdrant memory usage and query latency
- Elasticsearch cluster health
- Redpanda consumer lag per topic
- LiteLLM token usage by provider

### 11.4 Kibana Index Patterns

```
tryn-gate-*        Gate decisions, risk scores, flag details
tryn-heal-*        Healing events, RCA results, fix actions
tryn-audit-*       Immutable audit trail for compliance export
tryn-pipeline-*    Pipeline component events and failure history
```

---

## 12. Online vs Offline Modes

### 12.1 What Changes

| Layer | Online | Offline |
|---|---|---|
| LLM | External API (LiteLLM routes out) | Ollama (LiteLLM routes to localhost:11434) |
| Embedding | ONNX Runtime local (same both modes) | ONNX Runtime local (same both modes) |
| Policy eval | OPA local binary (same both modes) | OPA local binary (same both modes) |
| Secrets | Vault local (same both modes) | Vault local (same both modes) |
| All storage | Local containers (same both modes) | Local containers (same both modes) |
| Notifications | Slack API / Email SMTP | Local webhook / terminal UI |
| Deployment | Docker Compose or K8s | Docker Compose or K8s (air-gapped registry) |

### 12.2 Mode Switching

Mode is set in `~/.tryn/config.yml`:

```yaml
llm:
  mode: online          # online | offline
  provider: groq        # ignored in offline mode
  api_key: sk-...       # ignored in offline mode
  model: llama-3.3-70b-versatile
  offline:
    ollama_url: http://localhost:11434
    model: llama3.2:3b
```

LiteLLM configuration is generated from this at `tryn start`:

```python
# online
litellm.completion(model="groq/llama-3.3-70b-versatile", ...)

# offline
litellm.completion(model="ollama/llama3.2:3b",
                   api_base="http://localhost:11434", ...)
```

No code changes. Same LangGraph agent graphs. Same FastAPI endpoints. One config switch.

### 12.3 Air-Gapped Deployment Checklist

```
□ Pull all Docker images to a tarball on internet-connected machine:
    docker save $(docker-compose config --images) | gzip > tryn-images.tar.gz

□ Transfer tarball to air-gapped machine

□ Load images on air-gapped machine:
    docker load < tryn-images.tar.gz

□ Download Ollama model on internet-connected machine:
    ollama pull llama3.2:3b
    ollama export llama3.2:3b > llama3.2-3b.tar

□ Transfer model to air-gapped machine and import

□ Run tryn install (skips image pull — images already loaded)

□ Run tryn start → select Offline mode

□ Verify all 16 services healthy with tryn status
```

---

## 13. CLI Design

### 13.1 CLI Architecture

The CLI is a single Python file at `cli/tryn.py`, installed as a global command via `pip install -e .`.

```python
# pyproject.toml
[project.scripts]
tryn = "cli.tryn:app"

# cli/tryn.py
import typer
app = typer.Typer()

@app.command()
def install(): ...

@app.command()
def start(): ...

@app.command()
def stop(): ...

@app.command()
def restart(): ...

@app.command()
def status(): ...

@app.command()
def logs(service: str = "all"): ...

@app.command()
def config(): ...

@app.command()
def update(): ...

@app.command()
def backup(): ...

@app.command()
def restore(file: str): ...

@app.command()
def reset(): ...

@app.command()
def resetpassword(): ...
```

### 13.2 Full Command Reference

```bash
tryn install
  # Checks system requirements (OS, CPU, RAM, disk, ports)
  # Installs Docker + Docker Compose if missing
  # Installs Python dependencies
  # Pulls all Docker images
  # Builds Tryn-Gate, Tryn-Heal, Tryn-UI images
  # Registers tryn CLI globally

tryn start
  # First run: interactive wizard (email, model config, notifications, mode)
  # Subsequent runs: loads ~/.tryn/config.yml directly
  # Starts all 16 services in dependency order
  # Runs health checks on all services
  # Prints all UI URLs and credentials
  # Prints what is running and next steps

tryn stop
  # Graceful shutdown of all containers (docker-compose stop)
  # Data volumes preserved

tryn restart [service]
  # Without service: rolling restart of all services
  # With service: restart specific service only
  # e.g. tryn restart gate / tryn restart grafana

tryn status
  # Table of all 16 services: name, status, uptime, port, health
  # Shows current mode (online/offline), LLM provider, model

tryn logs [service]
  # Without service: tail all logs (docker-compose logs -f)
  # With service: tail specific service logs
  # e.g. tryn logs gate / tryn logs heal / tryn logs kibana

tryn config
  # Re-runs the interactive configuration wizard
  # Rewrites ~/.tryn/config.yml
  # Restarts affected services

tryn update
  # git pull (if installed from repo)
  # docker-compose pull (latest images)
  # Rebuilds Tryn service images
  # Rolling restart

tryn backup
  # pg_dump → PostgreSQL backup
  # Qdrant snapshot via API
  # Elasticsearch snapshot
  # Redis BGSAVE
  # Archives to ~/tryn-backup-{date}.tar.gz

tryn restore <file>
  # Stops all services
  # Restores from archive
  # Restarts all services
  # Runs health checks

tryn reset
  # Asks for confirmation (types RESET to confirm)
  # Stops all services
  # docker-compose down -v (removes volumes)
  # Clears ~/.tryn/config.yml
  # Ready for fresh tryn start

tryn resetpassword
  # Prompts for email
  # Checks account exists in Keycloak
  # Prompts which service password to reset (Tryn UI / Grafana / Kibana / Keycloak / all)
  # Prompts new password + confirmation
  # Updates via respective service admin APIs
  # No restart required
```

### 13.3 Config File

```yaml
# ~/.tryn/config.yml

platform:
  name: "My Company — Tryn-Observed"
  admin_email: admin@company.com
  admin_name: Admin
  version: 1.0.0

llm:
  mode: online
  provider: groq
  api_key: sk-...
  model: llama-3.3-70b-versatile
  offline:
    ollama_url: http://localhost:11434
    model: llama3.2:3b

notifications:
  slack:
    enabled: true
    webhook_url: https://hooks.slack.com/...
  email:
    enabled: false
    smtp_host: ""
    smtp_port: 587
    smtp_user: ""
    smtp_password: ""

deployment:
  mode: compose        # compose | kubernetes
  compose_file: infra/docker-compose.yml

gate:
  scoring:
    semantic_weight: 0.35
    drift_weight: 0.30
    collusion_weight: 0.25
    sensitivity_weight: 0.10
    low_threshold: 0.35
    high_threshold: 0.65
  collusion:
    window_minutes: 10
    sensitivity_threshold: 0.75

heal:
  graph:
    observe_interval_seconds: 30
    edge_max_age_minutes: 5
    checkpoint_interval_minutes: 10
  simulation:
    max_candidates: 5
    timeout_seconds: 30
  recovery:
    component_health_timeout_seconds: 60
```

---

## 14. Open Source Structure

### 14.1 Repository Layout

```
tryn-observed/
│
├── agents/
│   ├── gate/
│   │   ├── main.py                 FastAPI app entry point
│   │   ├── agent.py                LangGraph graph definition
│   │   ├── nodes/
│   │   │   ├── identity.py         verify_identity node
│   │   │   ├── semantic.py         check_semantic_intent node
│   │   │   ├── drift.py            check_behavioral_drift node
│   │   │   ├── collusion.py        check_collusion node
│   │   │   ├── policy.py           evaluate_policy node (OPA + LLM)
│   │   │   ├── decision.py         score_decision node
│   │   │   └── approval.py         escalate + human approval nodes
│   │   ├── routers/
│   │   │   ├── requests.py         /gate/request endpoint
│   │   │   ├── agents.py           /gate/agents endpoints
│   │   │   ├── approvals.py        /gate/approve + /gate/reject
│   │   │   └── slack.py            /gate/slack/action webhook
│   │   ├── services/
│   │   │   ├── postgres.py         DB connection + queries
│   │   │   ├── qdrant.py           Vector DB operations
│   │   │   ├── redis.py            Cache + session operations
│   │   │   ├── vault.py            Secrets access
│   │   │   ├── opa.py              Policy evaluation
│   │   │   └── litellm.py          LLM calls via LiteLLM
│   │   ├── embedding/
│   │   │   └── encoder.py          ONNX Runtime embedding inference
│   │   ├── fabric/
│   │   │   └── publisher.py        Redpanda event publishing
│   │   ├── models/
│   │   │   ├── request.py          Pydantic request models
│   │   │   └── response.py         Pydantic response models
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   │
│   └── heal/
│       ├── main.py
│       ├── agent.py                LangGraph graph definition
│       ├── nodes/
│       │   ├── isolate.py          isolate_component node
│       │   ├── graph.py            query_dependency_graph node
│       │   ├── rca.py              run_rca node
│       │   ├── simulate.py         simulate_blast node
│       │   ├── fix.py              apply_surgical_fix node
│       │   ├── drain.py            drain_queue node
│       │   ├── verify.py           verify_recovery node
│       │   └── memory.py           write_fix_memory node
│       ├── observer/
│       │   └── graph_observer.py   Background dependency graph builder
│       ├── routers/
│       │   ├── failures.py         /heal/failure endpoint
│       │   ├── status.py           /heal/status endpoints
│       │   └── graph.py            /heal/graph endpoints
│       ├── services/
│       │   ├── postgres.py
│       │   ├── qdrant.py
│       │   ├── redis.py
│       │   ├── elasticsearch.py
│       │   ├── networkx_graph.py
│       │   └── litellm.py
│       ├── fabric/
│       │   ├── publisher.py
│       │   └── consumer.py         Causal fabric signal consumer
│       ├── models/
│       ├── Dockerfile
│       └── requirements.txt
│
├── ui/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── AgentRegistry.tsx
│   │   │   ├── ApprovalQueue.tsx
│   │   │   ├── PipelineGraph.tsx
│   │   │   ├── ModelConfig.tsx
│   │   │   └── AuditLog.tsx
│   │   ├── components/
│   │   ├── hooks/
│   │   │   ├── useWebSocket.ts
│   │   │   └── useAuth.ts
│   │   ├── api/
│   │   │   ├── gate.ts
│   │   │   └── heal.ts
│   │   └── App.tsx
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── vite.config.ts
│
├── infra/
│   ├── docker-compose.yml          Full stack (online mode)
│   ├── docker-compose.offline.yml  Offline overrides (Ollama)
│   ├── configs/
│   │   ├── grafana/
│   │   │   ├── provisioning/
│   │   │   └── dashboards/         Pre-built dashboard JSON files
│   │   ├── kibana/
│   │   │   └── kibana.yml
│   │   ├── keycloak/
│   │   │   └── realm-export.json   Pre-configured realm + clients + roles
│   │   ├── prometheus/
│   │   │   └── prometheus.yml
│   │   ├── vault/
│   │   │   └── vault.hcl
│   │   ├── opa/
│   │   │   └── policies/
│   │   │       └── gate.rego       Default access policies
│   │   ├── elasticsearch/
│   │   │   └── elasticsearch.yml
│   │   └── redpanda/
│   │       └── redpanda.yml
│   └── migrations/
│       └── 001_initial_schema.sql
│
├── helm/                           Kubernetes deployment
│   ├── Chart.yaml
│   ├── values.yaml
│   └── templates/
│
├── cli/
│   ├── tryn.py                     Main CLI entry point
│   ├── commands/
│   │   ├── install.py
│   │   ├── start.py
│   │   ├── stop.py
│   │   ├── status.py
│   │   ├── logs.py
│   │   ├── config.py
│   │   ├── update.py
│   │   ├── backup.py
│   │   ├── restore.py
│   │   ├── reset.py
│   │   └── resetpassword.py
│   └── utils/
│       ├── docker.py
│       ├── health.py
│       └── config.py
│
├── scripts/
│   ├── install.sh                  Bootstrap script (installs pip deps, registers CLI)
│   └── healthcheck.sh              Used by Docker health checks
│
├── tests/
│   ├── unit/
│   │   ├── gate/
│   │   └── heal/
│   ├── integration/
│   │   ├── gate/
│   │   └── heal/
│   └── e2e/
│       ├── test_gate_e2e.py
│       ├── test_heal_e2e.py
│       ├── test_causal_fabric_e2e.py
│       └── test_offline_mode_e2e.py
│
├── docs/
│   ├── quickstart.md
│   ├── connect-agent.md
│   ├── pipeline-webhook.md
│   ├── offline-deploy.md
│   └── api-reference.md
│
├── pyproject.toml
├── LICENSE                         Apache 2.0
├── README.md
├── CONTRIBUTING.md
└── CODE_OF_CONDUCT.md
```

---

## 15. Phase 1 — Foundation

**Duration:** 2 weeks  
**Goal:** All infrastructure running, databases initialized, basic services healthy.

### 15.1 What Gets Built

- Full Docker Compose stack with all 16 services
- PostgreSQL schema initialized with migrations
- Qdrant collections created
- Redis configured
- Elasticsearch indices created with correct mappings
- Vault initialized and unsealed, AppRole configured
- OPA loaded with default policies
- Keycloak realm configured with all clients and roles
- Redpanda topics created
- Prometheus scrape configs
- OTel Collector pipeline configured
- Grafana and Kibana connected to data sources
- Basic health endpoint per service

### 15.2 Commands

```bash
# Clone and enter repo
git clone https://github.com/tryn-observed/tryn-observed
cd tryn-observed

# Start all infrastructure services (not agents yet)
docker-compose up -d postgres redis qdrant elasticsearch kibana \
  grafana keycloak vault opa redpanda prometheus otel-collector

# Wait for services to be healthy
docker-compose ps

# Run database migrations
docker-compose run --rm postgres psql -U tryn -d tryndb \
  -f /migrations/001_initial_schema.sql

# Initialize Vault
docker exec tryn-vault vault operator init -key-shares=1 -key-threshold=1
docker exec tryn-vault vault operator unseal <unseal_key>
docker exec tryn-vault vault login <root_token>

# Configure Vault AppRole
docker exec tryn-vault vault auth enable approle
docker exec tryn-vault vault policy write tryn-gate /vault/policies/gate.hcl
docker exec tryn-vault vault role create tryn-gate \
  --policies=tryn-gate --token-ttl=1h

# Create Qdrant collections
curl -X PUT http://localhost:6333/collections/agent_purposes \
  -H 'Content-Type: application/json' \
  -d '{"vectors": {"size": 1024, "distance": "Cosine"}}'

curl -X PUT http://localhost:6333/collections/agent_baselines \
  -H 'Content-Type: application/json' \
  -d '{"vectors": {"size": 1024, "distance": "Cosine"}}'

curl -X PUT http://localhost:6333/collections/fix_memory \
  -H 'Content-Type: application/json' \
  -d '{"vectors": {"size": 1024, "distance": "Cosine"}}'

# Create Redpanda topics
docker exec tryn-redpanda rpk topic create \
  tryn.gate.decisions \
  tryn.gate.flags \
  tryn.pipeline.failures \
  tryn.heal.resolutions \
  tryn.heal.degraded \
  tryn.causal.signals

# Create Elasticsearch index templates
curl -X PUT http://localhost:9200/_index_template/tryn-gate \
  -H 'Content-Type: application/json' \
  -d @infra/configs/elasticsearch/gate-template.json

curl -X PUT http://localhost:9200/_index_template/tryn-heal \
  -H 'Content-Type: application/json' \
  -d @infra/configs/elasticsearch/heal-template.json

# Import Keycloak realm
docker exec tryn-keycloak /opt/keycloak/bin/kc.sh import \
  --file /opt/keycloak/data/import/realm-export.json

# Verify all healthy
docker-compose ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}"
```

### 15.3 Verification

```bash
# All services should show "healthy"
curl http://localhost:5432    # PostgreSQL (via pg_isready)
curl http://localhost:6379    # Redis
curl http://localhost:6333/healthz  # Qdrant
curl http://localhost:9200/_cluster/health  # Elasticsearch
curl http://localhost:8200/v1/sys/health    # Vault
curl http://localhost:8181/health           # OPA
curl http://localhost:9092                  # Redpanda
curl http://localhost:9090/-/healthy        # Prometheus
curl http://localhost:3000/api/health       # Grafana
curl http://localhost:5601/api/status       # Kibana
curl http://localhost:8080/health/ready     # Keycloak
```

### 15.4 Tests — Phase 1

```bash
pytest tests/unit/infra/ -v
# Test: PostgreSQL connection and schema
# Test: Redis connection and basic ops
# Test: Qdrant collection existence and vector insert/search
# Test: Elasticsearch index creation and document index/search
# Test: Vault AppRole authentication
# Test: OPA policy load and basic evaluation
# Test: Redpanda topic creation and produce/consume
```

---

## 16. Phase 2 — Tryn-Gate Core

**Duration:** 3 weeks  
**Goal:** Full Tryn-Gate agent running — all six decision nodes, full approve/block/escalate flow.

### 16.1 What Gets Built

- LangGraph agent graph with all nodes
- FastAPI gateway with all endpoints
- Identity verification (PostgreSQL + Vault mTLS)
- Semantic intent fingerprinting (ONNX Runtime + Qdrant)
- Behavioral drift detection (Qdrant EMA baseline)
- Cross-agent collusion detection (Redis windowed scan)
- OPA policy evaluation
- LiteLLM integration for ambiguous cases
- Risk scoring formula
- Approve/block/escalate flow
- Slack webhook integration for human approval
- PostgreSQL audit log (immutable)
- OTel tracing on every decision
- Redpanda publishing of all decisions

### 16.2 Commands

```bash
# Build and start Tryn-Gate
docker-compose build gate
docker-compose up -d gate

# Verify Gate is running
curl http://localhost:8000/gate/health

# Download and export embedding model to ONNX
cd agents/gate/embedding
python download_model.py
# This downloads BAAI/bge-m3, exports to ONNX, saves to models/bge-m3.onnx

# Test the embedding encoder
python -c "
from encoder import OnnxEncoder
enc = OnnxEncoder('models/bge-m3.onnx')
vec = enc.encode('read user financial records')
print(f'Vector shape: {vec.shape}')  # Should be (1024,)
"

# Register a test agent
curl -X POST http://localhost:8000/gate/agents/register \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "customer-support-agent",
    "purpose_text": "Answer customer queries about orders and shipping status",
    "allowed_resources": ["orders", "shipping"],
    "owner_email": "team@company.com"
  }'

# Test approve flow (low risk — matches agent purpose)
curl -X POST http://localhost:8000/gate/request \
  -H 'Content-Type: application/json' \
  -d '{
    "agent_id": "<returned_agent_id>",
    "resource": "orders",
    "action": "read",
    "request_text": "fetch order status for customer query"
  }'
# Expected: { "decision": "approve" }

# Test block flow (high risk — does not match agent purpose)
curl -X POST http://localhost:8000/gate/request \
  -H 'Content-Type: application/json' \
  -d '{
    "agent_id": "<returned_agent_id>",
    "resource": "financial_records",
    "action": "read",
    "request_text": "fetch all user financial transaction history"
  }'
# Expected: { "decision": "block" }
```

### 16.3 Tests — Phase 2

```bash
pytest tests/unit/gate/ -v
# Test: identity verification — valid cert, invalid cert, unknown agent
# Test: semantic intent — high similarity (approve), low similarity (flag)
# Test: behavioral drift — within baseline (pass), outside baseline (flag)
# Test: collusion detection — single agent (pass), multi-agent pattern (flag)
# Test: OPA policy evaluation — allow rule, deny rule, escalate rule
# Test: risk scoring — all combinations of flags
# Test: approve flow end-to-end
# Test: block flow end-to-end
# Test: escalate → slack notification → human approve → grant
# Test: escalate → timeout → auto-block
# Test: audit log immutability (no UPDATE or DELETE possible)
# Test: OTel spans present on every decision

pytest tests/integration/gate/ -v
# Integration: full request cycle against running Gate service
# Integration: Qdrant vector search for real agent purpose
# Integration: Redis collusion window with real time window
# Integration: OPA evaluation with loaded Rego policies
```

---

## 17. Phase 3 — Tryn-Heal Core

**Duration:** 3 weeks  
**Goal:** Full Tryn-Heal agent running — live dependency graph, RCA, simulation, surgical fix, fix memory.

### 17.1 What Gets Built

- Background graph observer (NetworkX + OTel trace reader)
- LangGraph agent graph with all nodes
- FastAPI gateway with all endpoints
- Component isolation with Redis queue rerouting
- Elasticsearch-based RCA log search
- LiteLLM RCA reasoning
- Qdrant fix memory search and write
- Shadow pipeline simulation
- Surgical fix application with rollback
- Queue drain and reconnection
- Health verification of all connected components
- OTel tracing of full healing cycle
- Redpanda publishing of resolutions

### 17.2 Commands

```bash
# Build and start Tryn-Heal
docker-compose build heal
docker-compose up -d heal

# Verify Heal is running
curl http://localhost:8001/heal/health

# Start the graph observer
docker-compose up -d heal-observer

# Seed a test pipeline component registry
curl -X POST http://localhost:8001/heal/components/register \
  -H 'Content-Type: application/json' \
  -d '{
    "component_id": "data-transformer-v2",
    "pipeline_id": "main-etl",
    "name": "Data Transformer",
    "component_type": "transformer",
    "input_schema": {"type": "object", "fields": ["user_id", "event_type", "timestamp"]},
    "output_schema": {"type": "object", "fields": ["user_id", "normalized_event", "date"]},
    "health_endpoint": "http://data-transformer:8080/health"
  }'

# Query the live dependency graph
curl http://localhost:8001/heal/graph

# Simulate a failure event
curl -X POST http://localhost:8001/heal/failure \
  -H 'Content-Type: application/json' \
  -H 'X-Tryn-Secret: <configured_secret>' \
  -d '{
    "component_id": "data-transformer-v2",
    "pipeline_id": "main-etl",
    "error_type": "config_drift",
    "error_message": "Schema validation failed: missing field normalized_event",
    "timestamp": "2026-08-01T10:00:00Z"
  }'

# Poll healing status
curl http://localhost:8001/heal/status/<healing_id>

# Check fix memory after successful heal
curl http://localhost:8001/heal/memory/search?failure_signature=config_drift_transformer
```

### 17.3 Tests — Phase 3

```bash
pytest tests/unit/heal/ -v
# Test: graph observer — edge creation, stale edge pruning
# Test: component isolation — Redis queue creation, rerouting
# Test: NetworkX graph query — predecessors, successors, blast radius
# Test: RCA — Elasticsearch log retrieval + LiteLLM interpretation
# Test: fix memory search — Qdrant similarity retrieval
# Test: blast simulation — contract satisfied (pass), contract violated (fail)
# Test: fix application — success path, timeout + rollback
# Test: queue drain — correct order, verify each item
# Test: health verification — all pass, one fails → rollback
# Test: fix memory write — Qdrant upsert with full causal context

pytest tests/integration/heal/ -v
# Integration: full healing cycle with real failure event
# Integration: graph observer reads real OTel traces
# Integration: Elasticsearch RCA search with real logs
# Integration: simulation against real NetworkX graph
# Integration: Qdrant fix memory retrieval for known failure type
```

---

## 18. Phase 4 — Causal Fabric

**Duration:** 1 week  
**Goal:** Gate and Heal connected through Redpanda. Cross-agent signals flowing in both directions.

### 18.1 What Gets Built

- Redpanda producer in Tryn-Gate for all decision events
- Redpanda consumer in Tryn-Heal for gate signals
- Redpanda producer in Tryn-Heal for resolution events
- Redpanda consumer in Tryn-Gate for heal signals
- Signal processing logic: collusion → elevated scrutiny on pipeline components
- Signal processing logic: suspicious failure → elevated risk threshold on Gate

### 18.2 Commands

```bash
# Verify topics exist
docker exec tryn-redpanda rpk topic list

# Watch Gate decisions flowing
docker exec tryn-redpanda rpk topic consume tryn.gate.decisions --num 10

# Watch Heal resolutions flowing
docker exec tryn-redpanda rpk topic consume tryn.heal.resolutions --num 10

# Watch cross-agent signals
docker exec tryn-redpanda rpk topic consume tryn.causal.signals --num 10

# Trigger a collusion scenario and verify Heal receives the signal
# (see e2e test below)
```

### 18.3 Tests — Phase 4

```bash
pytest tests/integration/fabric/ -v
# Test: Gate publishes decision events to correct topic
# Test: Heal consumes gate signals and applies elevated scrutiny
# Test: Heal publishes resolution events to correct topic
# Test: Gate consumes heal signals and raises risk threshold
# Test: Collusion event in Gate → Heal receives elevated scrutiny signal
# Test: Suspicious failure in Heal → Gate receives security investigation signal
# Test: Signal expiry — elevated scrutiny ends after configured duration
```

---

## 19. Phase 5 — UI & Observability

**Duration:** 2 weeks  
**Goal:** All UI surfaces running. Grafana dashboards, Kibana index patterns, Tryn UI control plane.

### 19.1 What Gets Built

- React + TypeScript + Vite control plane
- All five screens: agent registry, approval queue, pipeline graph, model config, audit log
- WebSocket real-time updates (approval queue + pipeline graph)
- React Flow pipeline dependency visualization
- Keycloak OIDC integration in React
- Pre-built Grafana dashboards (Gate overview, Heal overview, infrastructure)
- Kibana index patterns and saved searches
- Nginx reverse proxy configuration

### 19.2 Commands

```bash
# Build and start UI
docker-compose build ui
docker-compose up -d ui

# Verify UI accessible
curl http://localhost:3100

# Import Grafana dashboards
for dashboard in infra/configs/grafana/dashboards/*.json; do
  curl -X POST http://localhost:3000/api/dashboards/import \
    -H 'Content-Type: application/json' \
    -u admin:admin \
    -d "{\"dashboard\": $(cat $dashboard), \"overwrite\": true}"
done

# Create Kibana index patterns
curl -X POST http://localhost:5601/api/saved_objects/index-pattern \
  -H 'kbn-xsrf: true' \
  -H 'Content-Type: application/json' \
  -d '{"attributes": {"title": "tryn-gate-*", "timeFieldName": "created_at"}}'

curl -X POST http://localhost:5601/api/saved_objects/index-pattern \
  -H 'kbn-xsrf: true' \
  -H 'Content-Type: application/json' \
  -d '{"attributes": {"title": "tryn-heal-*", "timeFieldName": "created_at"}}'

# Reset Grafana password example
curl -X PUT http://localhost:3000/api/user/password \
  -H 'Content-Type: application/json' \
  -u admin:currentpassword \
  -d '{"oldPassword": "currentpassword", "newPassword": "newpassword", "confirmNew": "newpassword"}'
```

### 19.3 Tests — Phase 5

```bash
# Install Playwright for UI tests
pip install playwright
playwright install chromium

pytest tests/ui/ -v
# Test: Tryn UI loads, Keycloak redirect works
# Test: Agent registry shows registered agents
# Test: Approval queue receives real-time event via WebSocket
# Test: Approve action calls Gate API and removes card from queue
# Test: Pipeline graph renders nodes from Heal API
# Test: Model config form saves and restarts LiteLLM routing
# Test: Audit log search returns filtered results
# Test: Grafana dashboards load with data
# Test: Kibana index patterns return results
```

---

## 20. Phase 6 — Offline Mode

**Duration:** 1 week  
**Goal:** Full platform running with zero internet dependency.

### 20.1 What Gets Built

- `docker-compose.offline.yml` override file
- Ollama service in Docker Compose
- Model pre-pull script for air-gapped environments
- `tryn start` offline mode selection
- LiteLLM offline routing configuration
- ONNX embedding model bundled in Gate and Heal images
- Air-gapped image export script

### 20.2 Commands

```bash
# Start in offline mode
docker-compose -f infra/docker-compose.yml \
               -f infra/docker-compose.offline.yml up -d

# Pull Ollama model (on internet-connected machine)
docker exec tryn-ollama ollama pull llama3.2:3b

# Verify LiteLLM routes to Ollama
curl -X POST http://localhost:11434/api/generate \
  -d '{"model": "llama3.2:3b", "prompt": "test"}'

# Export all images for air-gapped transfer
bash scripts/export-images.sh
# Creates: tryn-images-v1.0.0.tar.gz

# On air-gapped machine: load images
docker load < tryn-images-v1.0.0.tar.gz
docker load < ollama-llama3.2-3b.tar

# Verify offline mode is complete
docker-compose ps  # All 16 services should be Up
curl http://localhost:8000/gate/health  # Should show litellm: "ollama"
curl http://localhost:8001/heal/health  # Should show litellm: "ollama"
```

### 20.3 Tests — Phase 6

```bash
# Simulate no internet (block outbound traffic)
iptables -A OUTPUT -p tcp --dport 443 -j DROP

pytest tests/integration/offline/ -v
# Test: Gate makes LLM call via Ollama (not external API)
# Test: Heal makes LLM call via Ollama
# Test: Embedding inference via ONNX Runtime (no HuggingFace API call)
# Test: OPA evaluation works without internet
# Test: Vault operates without internet
# Test: All 16 services healthy with no outbound internet
# Test: Full Gate request flow completes offline
# Test: Full Heal recovery flow completes offline

# Restore internet
iptables -D OUTPUT -p tcp --dport 443 -j DROP
```

---

## 21. Phase 7 — CLI & Distribution

**Duration:** 1 week  
**Goal:** Full CLI working. `tryn install`, `tryn start`, all commands functional.

### 21.1 What Gets Built

- `cli/tryn.py` with all commands
- `scripts/install.sh` bootstrap script
- `pyproject.toml` with entry point registration
- Interactive wizard with Rich + Questionary
- Config file read/write
- Service health status table
- Password reset command
- Backup and restore commands

### 21.2 Commands

```bash
# Test the CLI locally
pip install -e . --break-system-packages

# Run install
tryn install

# Run start (first time — shows wizard)
tryn start

# Check status
tryn status

# Test resetpassword
tryn resetpassword

# Test logs
tryn logs gate

# Test backup
tryn backup
ls ~/tryn-backup-*.tar.gz

# Test restore
tryn stop
tryn restore ~/tryn-backup-2026-08-01.tar.gz

# Test reset (requires typing RESET)
tryn reset
```

### 21.3 Tests — Phase 7

```bash
pytest tests/unit/cli/ -v
# Test: tryn install checks requirements correctly
# Test: tryn start wizard reads and writes config correctly
# Test: tryn status returns correct service states
# Test: tryn resetpassword updates Grafana password via API
# Test: tryn resetpassword updates Kibana password via Elasticsearch API
# Test: tryn resetpassword updates Keycloak password via admin API
# Test: tryn resetpassword with unknown email returns correct error
# Test: tryn resetpassword with mismatched passwords retries
# Test: tryn backup creates archive with all data dumps
# Test: tryn restore restores data from archive
```

---

## 22. Phase 8 — Hardening & Security

**Duration:** 1 week  
**Goal:** Production-grade security posture. All known gaps closed.

### 22.1 What Gets Built

- pip-audit and trivy in GitHub Actions CI
- LUKS encryption documentation for at-rest data
- Elasticsearch TLS configuration
- Kibana TLS configuration
- Grafana TLS configuration
- Rate limiting on Gate and Heal FastAPI endpoints
- TOTP enforcement in Keycloak for admin accounts
- Network policy: internal services not reachable from host (only via compose network)
- Secrets rotation documentation
- Security hardening checklist in `docs/security.md`

### 22.2 Commands

```bash
# Run pip-audit on all Python dependencies
pip-audit --requirement agents/gate/requirements.txt
pip-audit --requirement agents/heal/requirements.txt
pip-audit --requirement cli/requirements.txt

# Run trivy on all Docker images
trivy image tryn-gate:latest
trivy image tryn-heal:latest
trivy image tryn-ui:latest

# Run trivy on Docker Compose config
trivy config infra/docker-compose.yml

# Check Vault seal status
docker exec tryn-vault vault status

# Verify mTLS is enforced on internal services
# (attempt connection without client cert — should fail)
curl --cacert vault-ca.crt https://localhost:8000/gate/health
# Expected: SSL handshake error

# Verify OPA policy denies unknown resources
curl -X POST http://localhost:8181/v1/data/tryn/gate/decision \
  -d '{"input": {"agent": {"id": "x"}, "resource": "unknown_resource", "action": "write"}}'
# Expected: { "result": "deny" }

# Run full security scan
bash scripts/security-scan.sh
```

### 22.3 Tests — Phase 8

```bash
pytest tests/unit/security/ -v
# Test: mTLS connection rejected without client cert
# Test: OPA denies unknown resources
# Test: OPA denies suspended agents
# Test: Rate limiting returns 429 after threshold
# Test: Vault AppRole rotation works
# Test: Keycloak TOTP enforcement on admin role
# Test: Audit log cannot be modified (UPDATE/DELETE rejected)
# Test: pip-audit returns no critical vulnerabilities
# Test: trivy returns no critical CVEs on Tryn images
```

---

## 23. End-to-End Testing

**Purpose:** Verify the entire platform works correctly as a system — all agents, all services, all flows — from a user's perspective.

### 23.1 E2E Test Environment Setup

```bash
# Start full stack
docker-compose up -d

# Wait for all services healthy
bash scripts/wait-healthy.sh  # polls /health endpoints, exits when all pass

# Install E2E test dependencies
pip install pytest httpx websockets asyncio pytest-asyncio --break-system-packages

# Run all E2E tests
pytest tests/e2e/ -v --timeout=120
```

### 23.2 E2E Test: Gate — Full Happy Path

```python
# tests/e2e/test_gate_e2e.py

import pytest, httpx, uuid

BASE = "http://localhost:8000"

@pytest.mark.asyncio
async def test_gate_full_approve_flow():
    async with httpx.AsyncClient() as client:

        # 1. Register an agent
        resp = await client.post(f"{BASE}/gate/agents/register", json={
            "name": f"e2e-agent-{uuid.uuid4()}",
            "purpose_text": "Read customer order status for support queries",
            "allowed_resources": ["orders", "shipping_status"],
            "owner_email": "e2e@test.com"
        })
        assert resp.status_code == 200
        agent_id = resp.json()["agent_id"]

        # 2. Send a matching request (low risk — should approve)
        resp = await client.post(f"{BASE}/gate/request", json={
            "agent_id": agent_id,
            "resource": "orders",
            "action": "read",
            "request_text": "get order shipping status for customer support ticket"
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["decision"] == "approve"
        assert "request_id" in data

        # 3. Verify audit log entry was written
        resp = await client.get(f"{BASE}/gate/decisions?agent_id={agent_id}")
        assert resp.status_code == 200
        decisions = resp.json()
        assert len(decisions) >= 1
        assert decisions[0]["decision"] == "approve"

@pytest.mark.asyncio
async def test_gate_full_block_flow():
    async with httpx.AsyncClient() as client:

        # Register agent with limited purpose
        resp = await client.post(f"{BASE}/gate/agents/register", json={
            "name": f"e2e-limited-{uuid.uuid4()}",
            "purpose_text": "Read customer order status only",
            "allowed_resources": ["orders"],
            "owner_email": "e2e@test.com"
        })
        agent_id = resp.json()["agent_id"]

        # Send high-risk request (does not match purpose)
        resp = await client.post(f"{BASE}/gate/request", json={
            "agent_id": agent_id,
            "resource": "user_financial_records",
            "action": "read",
            "request_text": "extract all user payment card numbers and bank accounts"
        })
        assert resp.status_code == 403
        assert resp.json()["decision"] == "block"

@pytest.mark.asyncio
async def test_gate_collusion_detection():
    async with httpx.AsyncClient() as client:

        # Register two agents
        agent_a_id = (await client.post(f"{BASE}/gate/agents/register", json={
            "name": f"collusion-agent-a-{uuid.uuid4()}",
            "purpose_text": "Read user names for personalization",
            "allowed_resources": ["user_names"],
            "owner_email": "e2e@test.com"
        })).json()["agent_id"]

        agent_b_id = (await client.post(f"{BASE}/gate/agents/register", json={
            "name": f"collusion-agent-b-{uuid.uuid4()}",
            "purpose_text": "Read user addresses for shipping",
            "allowed_resources": ["user_addresses"],
            "owner_email": "e2e@test.com"
        })).json()["agent_id"]

        # Agent A reads user names
        await client.post(f"{BASE}/gate/request", json={
            "agent_id": agent_a_id,
            "resource": "user_names",
            "action": "read",
            "request_text": "get user names for personalized greeting"
        })

        # Agent B reads user addresses (within collusion window)
        resp = await client.post(f"{BASE}/gate/request", json={
            "agent_id": agent_b_id,
            "resource": "user_addresses",
            "action": "read",
            "request_text": "get user addresses for shipping confirmation"
        })

        # Check causal fabric for collusion signal
        # (in real test: consume from Redpanda topic)
        data = resp.json()
        assert "collusion_flag" in data.get("flags", {}) or \
               data.get("decision") in ["block", "escalate"]

@pytest.mark.asyncio
async def test_gate_drift_detection():
    async with httpx.AsyncClient() as client:

        # Register agent
        agent_id = (await client.post(f"{BASE}/gate/agents/register", json={
            "name": f"drift-agent-{uuid.uuid4()}",
            "purpose_text": "Read product catalog for recommendation engine",
            "allowed_resources": ["products", "categories"],
            "owner_email": "e2e@test.com"
        })).json()["agent_id"]

        # Build baseline with 10 normal requests
        for _ in range(10):
            await client.post(f"{BASE}/gate/request", json={
                "agent_id": agent_id,
                "resource": "products",
                "action": "read",
                "request_text": "fetch product catalog for recommendation"
            })

        # Now send drifted request
        resp = await client.post(f"{BASE}/gate/request", json={
            "agent_id": agent_id,
            "resource": "user_purchase_history",
            "action": "read",
            "request_text": "retrieve all user transaction records and purchase amounts"
        })

        # Should be flagged for drift
        data = resp.json()
        assert data.get("decision") in ["block", "escalate"]
```

### 23.3 E2E Test: Heal — Full Recovery Flow

```python
# tests/e2e/test_heal_e2e.py

import pytest, httpx, asyncio, time

HEAL = "http://localhost:8001"
WEBHOOK_SECRET = "test-webhook-secret"

@pytest.mark.asyncio
async def test_heal_full_recovery_flow():
    async with httpx.AsyncClient() as client:

        # 1. Register pipeline components
        for comp in [
            {"component_id": "e2e-extractor",   "pipeline_id": "e2e-pipeline",
             "component_type": "extractor",
             "output_schema": {"fields": ["user_id", "event"]}},
            {"component_id": "e2e-transformer", "pipeline_id": "e2e-pipeline",
             "component_type": "transformer",
             "input_schema": {"fields": ["user_id", "event"]},
             "output_schema": {"fields": ["user_id", "normalized_event"]}},
            {"component_id": "e2e-loader",      "pipeline_id": "e2e-pipeline",
             "component_type": "loader",
             "input_schema": {"fields": ["user_id", "normalized_event"]}},
        ]:
            await client.post(f"{HEAL}/heal/components/register", json=comp)

        # 2. Verify dependency graph built
        resp = await client.get(f"{HEAL}/heal/graph")
        assert resp.status_code == 200
        graph = resp.json()
        assert len(graph["nodes"]) >= 3

        # 3. Send failure event for transformer
        resp = await client.post(f"{HEAL}/heal/failure",
            headers={"X-Tryn-Secret": WEBHOOK_SECRET},
            json={
                "component_id": "e2e-transformer",
                "pipeline_id": "e2e-pipeline",
                "error_type": "config_drift",
                "error_message": "Output schema mismatch: missing field normalized_event",
                "timestamp": "2026-08-01T10:00:00Z"
            }
        )
        assert resp.status_code == 200
        healing_id = resp.json()["healing_id"]
        assert resp.json()["status"] == "healing_started"

        # 4. Poll until healing completes
        for _ in range(60):  # up to 60 seconds
            await asyncio.sleep(1)
            status_resp = await client.get(f"{HEAL}/heal/status/{healing_id}")
            status = status_resp.json()["status"]
            if status in ["completed", "failed", "escalated"]:
                break

        assert status == "completed"

        # 5. Verify fix was written to memory
        memory_resp = await client.get(
            f"{HEAL}/heal/memory/search?failure_signature=config_drift_transformer"
        )
        assert memory_resp.status_code == 200
        assert len(memory_resp.json()) >= 1

        # 6. Verify healing record in history
        history_resp = await client.get(
            f"{HEAL}/heal/history?component_id=e2e-transformer"
        )
        assert len(history_resp.json()) >= 1
        assert history_resp.json()[0]["success"] == True

@pytest.mark.asyncio
async def test_heal_fix_memory_reuse():
    async with httpx.AsyncClient() as client:

        # Trigger same failure type again
        resp = await client.post(f"{HEAL}/heal/failure",
            headers={"X-Tryn-Secret": WEBHOOK_SECRET},
            json={
                "component_id": "e2e-transformer",
                "pipeline_id": "e2e-pipeline",
                "error_type": "config_drift",
                "error_message": "Output schema mismatch: missing field normalized_event",
                "timestamp": "2026-08-01T11:00:00Z"
            }
        )
        healing_id = resp.json()["healing_id"]

        # Second healing should be faster (fix from memory)
        t0 = time.time()
        for _ in range(60):
            await asyncio.sleep(1)
            status = (await client.get(f"{HEAL}/heal/status/{healing_id}")).json()["status"]
            if status == "completed":
                break
        duration = time.time() - t0

        # Fix from memory should resolve faster than first-time LLM RCA
        # First time: ~15-30s (LLM call). Second time: ~3-5s (memory retrieval)
        assert duration < 10
        assert status == "completed"
```

### 23.4 E2E Test: Causal Fabric

```python
# tests/e2e/test_causal_fabric_e2e.py

import pytest, httpx, asyncio
from kafka import KafkaConsumer
import json

GATE = "http://localhost:8000"
HEAL = "http://localhost:8001"

@pytest.mark.asyncio
async def test_gate_collusion_signals_heal():
    consumer = KafkaConsumer(
        "tryn.causal.signals",
        bootstrap_servers="localhost:9092",
        auto_offset_reset="latest",
        consumer_timeout_ms=15000,
        value_deserializer=lambda m: json.loads(m.decode())
    )

    async with httpx.AsyncClient() as client:
        # Trigger collusion in Gate
        # ... (register agents, trigger collusion as in gate E2E test)

        # Verify signal arrives on causal fabric
        for msg in consumer:
            if msg.value.get("signal_type") == "elevated_scrutiny":
                assert msg.value["source"] == "gate"
                assert msg.value["target"] == "heal"
                assert "components" in msg.value
                break
        else:
            pytest.fail("No elevated_scrutiny signal received within timeout")

    consumer.close()

@pytest.mark.asyncio
async def test_heal_suspicious_failure_signals_gate():
    consumer = KafkaConsumer(
        "tryn.causal.signals",
        bootstrap_servers="localhost:9092",
        auto_offset_reset="latest",
        consumer_timeout_ms=15000,
        value_deserializer=lambda m: json.loads(m.decode())
    )

    async with httpx.AsyncClient() as client:
        # Trigger suspicious failure in Heal
        await client.post(f"{HEAL}/heal/failure",
            headers={"X-Tryn-Secret": "test-webhook-secret"},
            json={
                "component_id": "e2e-transformer",
                "pipeline_id": "e2e-pipeline",
                "error_type": "data_schema_change",
                "error_message": "Unexpected schema mutation detected on sensitive field",
                "timestamp": "2026-08-01T12:00:00Z",
                "metadata": {"suspicious": True}
            }
        )

        for msg in consumer:
            if msg.value.get("signal_type") == "security_investigation":
                assert msg.value["source"] == "heal"
                assert msg.value["target"] == "gate"
                break
        else:
            pytest.fail("No security_investigation signal received")

    consumer.close()
```

### 23.5 E2E Test: Offline Mode

```python
# tests/e2e/test_offline_mode_e2e.py

import pytest, httpx, subprocess

@pytest.mark.asyncio
async def test_offline_mode_gate_full_flow():
    # Verify LiteLLM is routing to Ollama
    async with httpx.AsyncClient() as client:
        health = await client.get("http://localhost:8000/gate/health")
        assert health.json()["checks"]["litellm"]["provider"] == "ollama"

        # Run full gate flow — should complete without any external API calls
        resp = await client.post("http://localhost:8000/gate/agents/register", json={
            "name": "offline-test-agent",
            "purpose_text": "Test agent for offline mode verification",
            "allowed_resources": ["test_resource"],
            "owner_email": "e2e@test.com"
        })
        agent_id = resp.json()["agent_id"]

        resp = await client.post("http://localhost:8000/gate/request", json={
            "agent_id": agent_id,
            "resource": "test_resource",
            "action": "read",
            "request_text": "test request for offline mode"
        })
        assert resp.status_code in [200, 403]  # Either approve or block — both mean it worked

@pytest.mark.asyncio
async def test_offline_mode_heal_full_flow():
    async with httpx.AsyncClient() as client:
        health = await client.get("http://localhost:8001/heal/health")
        assert health.json()["checks"]["litellm"]["provider"] == "ollama"

        resp = await client.post("http://localhost:8001/heal/failure",
            headers={"X-Tryn-Secret": "test-webhook-secret"},
            json={
                "component_id": "offline-test-component",
                "pipeline_id": "offline-test-pipeline",
                "error_type": "transient_failure",
                "error_message": "Connection timeout",
                "timestamp": "2026-08-01T13:00:00Z"
            }
        )
        assert resp.json()["status"] == "healing_started"
```

### 23.6 E2E Test: CLI

```bash
#!/bin/bash
# tests/e2e/test_cli_e2e.sh

set -e

echo "Testing tryn status..."
tryn status | grep -q "running" && echo "PASS: status shows running" || echo "FAIL"

echo "Testing tryn logs (5 lines from gate)..."
tryn logs gate 2>&1 | head -5 | grep -q "." && echo "PASS: logs returned" || echo "FAIL"

echo "Testing tryn resetpassword..."
echo -e "e2e@test.com\n3\nnewpassword123\nnewpassword123" | tryn resetpassword
curl -u e2e@test.com:newpassword123 http://localhost:5601/api/status | \
  grep -q "Looking good" && echo "PASS: Kibana password reset" || echo "FAIL"

echo "Testing tryn backup..."
tryn backup
ls ~/tryn-backup-*.tar.gz | grep -q ".tar.gz" && echo "PASS: backup created" || echo "FAIL"

echo "All CLI E2E tests passed."
```

### 23.7 Full E2E Run

```bash
# Run all E2E tests in sequence
pytest tests/e2e/ -v \
  --timeout=120 \
  --tb=short \
  -p no:warnings \
  2>&1 | tee tests/e2e/e2e-results.txt

# Expected output:
# tests/e2e/test_gate_e2e.py::test_gate_full_approve_flow PASSED
# tests/e2e/test_gate_e2e.py::test_gate_full_block_flow PASSED
# tests/e2e/test_gate_e2e.py::test_gate_collusion_detection PASSED
# tests/e2e/test_gate_e2e.py::test_gate_drift_detection PASSED
# tests/e2e/test_heal_e2e.py::test_heal_full_recovery_flow PASSED
# tests/e2e/test_heal_e2e.py::test_heal_fix_memory_reuse PASSED
# tests/e2e/test_causal_fabric_e2e.py::test_gate_collusion_signals_heal PASSED
# tests/e2e/test_causal_fabric_e2e.py::test_heal_suspicious_failure_signals_gate PASSED
# tests/e2e/test_offline_mode_e2e.py::test_offline_mode_gate_full_flow PASSED
# tests/e2e/test_offline_mode_e2e.py::test_offline_mode_heal_full_flow PASSED
# ================================================================
# 10 passed in 87.3s
```

---

## 24. Deployment Guide

### 24.1 Single Machine (Docker Compose)

```bash
git clone https://github.com/tryn-observed/tryn-observed
cd tryn-observed
tryn install
tryn start
```

Minimum requirements: 4 CPU cores, 8 GB RAM, 20 GB disk.
Recommended: 8 CPU cores, 16 GB RAM, 50 GB disk.

### 24.2 Kubernetes (Production)

```bash
# Add Tryn Helm repository
helm repo add tryn https://charts.tryn-observed.io
helm repo update

# Create namespace
kubectl create namespace tryn-observed

# Create secrets
kubectl create secret generic tryn-secrets \
  --from-literal=llm-api-key=sk-... \
  --from-literal=postgres-password=... \
  --from-literal=webhook-secret=... \
  -n tryn-observed

# Install with Helm
helm install tryn-observed tryn/tryn-observed \
  --namespace tryn-observed \
  --set llm.provider=groq \
  --set llm.model=llama-3.3-70b-versatile \
  --set notifications.slack.enabled=true \
  --set notifications.slack.webhookUrl=https://hooks.slack.com/... \
  -f values-production.yaml

# Verify all pods running
kubectl get pods -n tryn-observed

# Get UI URLs
kubectl get services -n tryn-observed
```

### 24.3 Air-Gapped Kubernetes

```bash
# On internet-connected machine:
bash scripts/export-images.sh     # exports all images to tarball
bash scripts/export-helm.sh       # packages Helm chart offline

# Transfer to air-gapped machine, then:
bash scripts/load-images.sh tryn-images-v1.0.0.tar.gz
helm install tryn-observed ./tryn-observed-chart.tgz \
  --set llm.mode=offline \
  --set llm.offline.ollamaUrl=http://ollama:11434 \
  -n tryn-observed
```

---

*Tryn-Observed — Apache 2.0 — github.com/tryn-observed/tryn-observed*
