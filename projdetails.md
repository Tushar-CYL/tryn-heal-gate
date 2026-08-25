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
19. [Phase 5 — UI and Observability](#19-phase-5--ui-and-observability)
20. [Phase 6 — Offline Mode](#20-phase-6--offline-mode)
21. [Phase 7 — CLI and Distribution](#21-phase-7--cli-and-distribution)
22. [Phase 8 — Hardening and Security](#22-phase-8--hardening-and-security)
23. [End-to-End Testing](#23-end-to-end-testing)
24. [Deployment Guide](#24-deployment-guide)

---

## 1. Product Overview

Tryn-Observed is an open-source platform with two autonomous AI agents that protect and heal AI-powered systems in enterprises — from small startups running a handful of agents to large MNCs with hundreds of pipelines running around the clock.

### The Problem

Companies running AI agents inside their systems — on codebases, databases, APIs, and internal documents — have no enforcement layer between those agents and sensitive resources. Agents can access data they should not, chain together to leak information, drift from their intended behavior without anyone noticing, or trigger failures that cascade across entire pipelines. At the same time, data pipelines fail silently, get restarted entirely when only one component broke, and require human engineers to diagnose and fix problems that repeat themselves indefinitely.

There is no product on the market today that governs agent access at the meaning and behavior level, heals pipelines surgically without full restarts, and connects both problems through a shared causal model.

### What Tryn-Observed Does

**Tryn-Gate** sits between every AI agent and every company resource. It observes every access request, understands the semantic meaning and intent behind it, detects when agents drift from their established behavioral pattern, catches when multiple agents are colluding to reconstruct sensitive data, and either approves the request, blocks it, or escalates it to a human with precise scope and time-limited controls. It works entirely online and in fully air-gapped environments with zero internet dependency.

**Tryn-Heal** watches all company pipelines continuously. When a component fails, it immediately isolates that component without stopping the rest of the pipeline, builds a live causal graph of what connects to what, runs root cause analysis, simulates a proposed fix against a shadow model of the pipeline before touching production, applies the fix surgically to only the broken component, verifies all connected components recovered, and writes the full causal context of the fix into memory so the same failure is handled in seconds next time. No full pipeline restart. No data loss. No human required for known failure patterns.

**The Causal Fabric** connects both agents. Security anomalies detected by Gate become early warnings for Heal. Pipeline failures that match suspicious patterns trigger elevated scrutiny from Gate. Together they produce a unified, living causal graph across both security and reliability — something no other product has built.

### Target Users

Any company running AI agents inside their systems. The entry point is startups and mid-market companies running ten to a hundred agents on mixed frameworks, where every competitor's product is either too expensive, too narrowly scoped, or SaaS-only and unusable in regulated or air-gapped environments.

### Deployment Modes

Online mode uses any external LLM provider the user configures. Offline mode runs everything locally — LLM inference via Ollama, embedding inference via ONNX Runtime, all storage in local containers, all policy evaluation via a local OPA binary. Same platform, same behavior, zero internet required.

---

## 2. Core Inventions

These are the unique capabilities that no other product has shipped. They form the technical moat of Tryn-Observed and represent the areas where patents should be considered.

### 2.1 Semantic Intent Firewall

Every existing access control tool asks one question: does this agent have permission to access this resource? Tryn-Gate asks a fundamentally different question: does this request mean what this agent is supposed to do?

When an agent sends an access request, the text of the request is embedded using a local open embedding model running via ONNX Runtime. That embedding vector is compared via cosine similarity against the agent's registered purpose vector, which was created when the agent was registered and describes in semantic space what the agent is supposed to do. If the similarity score falls below a configured threshold, the request is flagged and the risk score is raised — even if the agent's credentials and identity are perfectly valid.

A customer support agent with a valid certificate and permissions asking for financial transaction logs fails this check. The semantic meaning of the request does not match the semantic meaning of the agent's registered purpose. No credential check, no identity verification, and no permission grant can override a semantic mismatch at this layer.

This operates entirely at the meaning layer. Every other product in the market operates at the credential and identity layer. This is the differentiation.

### 2.2 Behavioral Drift Detection Per Agent

Every agent has a living behavioral fingerprint that is built from its request history over time. This fingerprint captures what the agent requests, how often, at what times of day, what volume of requests, what types of resources, and what phrasing patterns appear in its request text. The fingerprint is stored as a vector in Qdrant and updated continuously using an exponential moving average so it evolves legitimately as the agent's job evolves — but deviates when something is wrong.

When a new request arrives, it is compared against the current fingerprint. Drift beyond a configured threshold raises the risk score. An agent that was healthy yesterday and suddenly starts requesting different resource types at unusual hours at unusual volume is caught before it causes damage, not after. This is per-agent identity over time — not generic anomaly detection across a fleet.

### 2.3 Cross-Agent Collusion Detection

This is the most novel invention in the platform and the one with the clearest patent potential. No commercial product has shipped inter-agent collusion detection.

The scenario it addresses: Agent A reads usernames. Agent B reads home addresses. Agent C reads phone numbers. Each one individually looks completely normal — they each have permission, their requests match their stated purposes, and their behavior is consistent with their baselines. But together, within a short time window, they are reconstructing a complete PII dataset that none of them should be building alone.

Tryn-Gate maintains a time-windowed correlation graph across all agent outputs and inputs using Redis. When the combined result of multiple agents' recent accesses crosses a configured sensitivity threshold — reconstructing a user profile, a financial record, health information, or any other sensitive aggregate — the pattern is flagged at the fabric level. It is the pattern that triggers the flag, not any individual agent. The platform catches what no single-agent monitoring system can catch.

### 2.4 Live Causal Dependency Graph

Every pipeline healing tool on the market uses a static topology map drawn at deployment time and maintained manually. By the time a real production failure happens, that map is wrong. Components were added, connections changed, data flows shifted — and nobody updated the diagram.

Tryn-Heal builds its dependency graph continuously from observed live data flow. It watches what data actually moves from component to component, infers real edges from real traffic, and updates the graph every thirty seconds. The graph reflects the actual current state of the pipeline — not the intended state from six months ago when someone drew it.

When a component fails, the graph provides the true blast radius in real time: which components feed the failed one, which components consume its output, how many hops of downstream dependency are affected. The healing agent operates on this true blast radius, not a hoped-for one.

### 2.5 Pre-Fix Blast Radius Simulation

Before Tryn-Heal touches a single component in production, it runs the proposed fix against a shadow model of the pipeline in memory. The simulation checks whether the upstream component's output still satisfies the repaired component's input contract and whether the repaired component's output still satisfies every downstream component's input contract.

If any contract is violated in simulation, the fix is rejected and the next candidate is tried. The loop continues until a fix passes simulation or all candidates are exhausted — at which point a human is escalated. Only fixes that pass simulation are applied to production.

This is the difference between a surgeon who operates and a surgeon who first runs the procedure on a model. No self-healing pipeline tool does this today.

### 2.6 Causal Fix Memory

Every fix Tryn-Heal applies is stored in Qdrant with its full causal context: what the dependency graph looked like at the time of failure, what the root cause analysis found, what fix action was applied, what the downstream effects were, and whether the fix succeeded. This is not a generic runbook. It is a topology-specific, causally-attributed memory that grows with every failure the system handles.

When a similar failure occurs later, the failure signature is embedded and a Qdrant similarity search retrieves the closest past fix in milliseconds. The agent does not re-investigate from scratch. The same failure pattern is resolved in seconds on the second occurrence. The system becomes measurably faster and more reliable with every failure it handles.

### 2.7 Surgical Component Isolation with Live Traffic Rerouting

When a component fails, Tryn-Heal does not wait for analysis before acting. The first thing it does is isolate the failed component immediately. Upstream components redirect their output to a Redis queue buffer. Downstream components read from that queue instead of from the failed component. The rest of the pipeline continues running in degraded but functional mode while the repair happens in isolation.

Once the fix is applied and verified, the queue is drained back through the restored component in order and the normal data flow is restored. Zero full pipeline restart. Zero data loss from the failure or from the fix. Zero cascade failures caused by the healing action itself.

### 2.8 Cross-Agent Causal Fabric

The causal fabric connects Gate and Heal through a shared Redpanda event bus. Neither agent operates in isolation.

When Gate detects a collusion pattern involving agents known to access specific pipeline components, it signals Heal to increase monitoring frequency on those components. When Heal detects a failure pattern that matches known attack signatures — unexpected schema mutations, systematic config drift, data corruption in a deliberate-looking pattern — it signals Gate to raise the risk threshold for agents accessing resources connected to those components.

The result is a unified causal graph that spans both security and reliability. A security anomaly becomes an early warning for infrastructure. An infrastructure anomaly becomes a clue for a security investigation. No other product has built this bridge.

### 2.9 Offline Air-Gapped Mode

Every competitor is SaaS-only. When internet connectivity is unavailable — in a factory, a defense installation, an air-gapped hospital, a bank's isolated network — their governance disappears. Tryn-Observed was designed for offline from the start. The LLM gateway routes to a local Ollama instance. The embedding model runs via ONNX Runtime with no API call. All storage runs in local containers. OPA evaluates policies using a local binary. Vault operates locally. The entire platform works with zero internet dependency, and the switch between online and offline is a single configuration change with no code difference.

This unlocks defense, healthcare, manufacturing, and regulated financial services — four of the highest-paying enterprise markets in the world that every competitor is locked out of by architecture choice.

---

## 3. System Architecture

### 3.1 Platform Boundary

Tryn-Observed has one hard boundary. Inside it are two agents, the causal fabric that connects them, a shared inference gateway, and shared infrastructure. Outside it are company AI agents sending access requests, pipelines reporting failures, and human operators receiving escalations and approvals.

Nothing outside the boundary talks directly to a database, a vector store, or any internal service. Every external actor goes through a FastAPI gateway — one for Tryn-Gate and one for Tryn-Heal. The gateway is the only public surface. Everything else is internal and unreachable from outside the platform network.

### 3.2 Component Responsibilities

| Component | Role |
|---|---|
| Tryn-Gate | LangGraph agent — intercepts, analyzes, and decides on every agent access request |
| Tryn-Heal | LangGraph agent — detects, diagnoses, simulates, and fixes pipeline failures |
| Causal Fabric | Redpanda event bus — physical backbone connecting Gate and Heal |
| LiteLLM Gateway | Unified LLM routing — any provider, any model, or Ollama for offline |
| PostgreSQL | Source of truth — agent registry, policies, audit log, healing history |
| Qdrant | Vector database — behavioral fingerprints, intent embeddings, fix memory |
| Redis | Fast in-memory store — approval sessions, collusion window, queue buffer, graph cache |
| Elasticsearch | Search and log engine — pipeline events, RCA search index, drift history |
| Vault | Secrets management — API keys, JWT signing keys, mTLS PKI |
| OPA | Policy engine — Rego-based access policy evaluation, works fully offline |
| Prometheus | Metrics scraping — drift scores, risk gauges, pipeline health metrics |
| OTel Collector | Distributed tracing — full trace of every agent decision and healing action |
| Redpanda | Kafka-compatible event bus — all topics for Gate, Heal, and causal signals |
| Keycloak | SSO and identity — OIDC and OAuth2 for all UI surfaces, role-based access |
| Grafana | Metrics dashboards for operations teams |
| Kibana | Log search and event timeline for investigations and audit |
| Tryn UI | React control plane — approvals, agent registry, pipeline graph, model configuration |

### 3.3 Network Design

The platform runs on two internal Docker networks. The internal services network contains all backend services: both agents, all databases, the message bus, Vault, OPA, Prometheus, and the OTel Collector. No host port is exposed for these services except for administrative access during setup. All internal service-to-service communication uses mTLS.

The UI network contains Keycloak, Grafana, Kibana, and the Tryn UI. These services are exposed to the host machine on their respective ports and are protected behind Keycloak authentication. The UI services communicate with the backend agents through a controlled API path, not through direct database access.

In Kubernetes production deployments, these networks become namespaces with NetworkPolicy resources enforcing the same isolation rules.

### 3.4 Request Entry Points

External company agents send HTTP requests to the Tryn-Gate FastAPI service. Pipeline failure events arrive either through the Tryn-Heal FastAPI webhook endpoint or are published directly to the Redpanda failure topic by monitoring infrastructure such as Prometheus Alertmanager or an OTel Collector pipeline. Human operators interact through the Tryn UI, Slack, or email — never through direct API access without authentication.

---

## 4. Agent Design — Tryn-Gate

### 4.1 Purpose and Scope

Tryn-Gate is an autonomous AI agent that sits between every company AI agent and every company resource. Its job is to observe every access request, reason about it across multiple dimensions simultaneously, and produce a decision — approve, block, or escalate to a human — before the request ever reaches the resource it is asking for.

Tryn-Gate does not require rule updates when a new agent is added. It reasons from the agent's registered purpose and its observed behavioral history. A new agent registers once with a purpose description, and Gate immediately begins protecting against requests that diverge from that purpose, building a behavioral baseline from the first request onward.

### 4.2 Decision Flow — Six Stages

Every access request passes through six stages in sequence before a decision is issued. Each stage adds to the risk picture. No stage can be bypassed.

**Stage 1 — Identity Verification**

The first thing Gate does with any incoming request is verify who is asking. It checks the mTLS client certificate presented by the requesting agent against the Vault PKI certificate authority. It then looks up the agent ID in the PostgreSQL agent registry and checks the agent's current status. If the certificate is invalid, the agent is not registered, or the agent is suspended or under review, the request is blocked immediately. No further analysis is performed. No LLM is called. The decision is instant and certain.

**Stage 2 — Semantic Intent Check**

Once identity is confirmed, Gate embeds the request text using the BAAI/bge-m3 embedding model running locally via ONNX Runtime. This produces a 1024-dimensional vector representing the semantic meaning of the request. That vector is compared via cosine similarity against the agent's registered purpose vector stored in Qdrant. If the similarity score is below the configured threshold, a semantic flag is raised and the risk score is incremented. A customer support agent asking for financial records will produce a low similarity score and be flagged at this stage regardless of its credentials.

**Stage 3 — Behavioral Drift Check**

Gate retrieves the agent's current behavioral baseline vector from Qdrant. This baseline is a continuously updated representation of the agent's historical request pattern, maintained using an exponential moving average. The current request embedding is compared against the baseline. If the drift score exceeds the configured threshold, a drift flag is raised and the risk score is incremented. The Prometheus drift gauge for this agent is updated so the drift trend is visible in Grafana in real time.

**Stage 4 — Cross-Agent Collusion Check**

Gate queries Redis for a time-windowed view of what all agents have accessed recently. It builds a cross-agent access graph and checks whether the combined accesses across all agents — including the current request — would reconstruct a sensitive data aggregate beyond the configured sensitivity threshold. If a collusion pattern is detected, a collusion flag is raised, the risk score is incremented significantly, and a high-priority signal is immediately published to the causal fabric.

**Stage 5 — OPA Policy Evaluation**

All signals collected so far are submitted to the local OPA instance as a structured policy evaluation request. OPA evaluates the Rego rules loaded from the policies directory and returns one of three results: allow, deny, or escalate. For cases that fall in an ambiguous zone where the Rego rules return escalate and the risk score is in the medium band, Gate makes a call to the LiteLLM gateway, which routes to the user's configured LLM. The LLM receives the full request context and returns a judgment. This path is used sparingly — only for genuinely ambiguous cases — to keep latency and token costs low.

**Stage 6 — Final Decision**

The OPA result and the LLM judgment if called are combined with the raw risk score using a weighted formula. The final risk level is low, medium, or high. Low triggers an automatic approve. High triggers an automatic block. Medium triggers human escalation. Every decision is written to the PostgreSQL audit log as an immutable record, emitted as an OpenTelemetry span, and published to the Redpanda decisions topic.

### 4.3 Human Escalation Flow

When a request scores medium risk, Gate generates a scoped approval request containing the full context of what is being asked. It presents the human operator with scope options — approve this specific action only, approve this resource type only, or approve for this session — and time-box options ranging from fifteen minutes to eight hours.

The approval request is sent to configured notification channels. Slack sends an interactive Block Kit message with Approve and Block buttons. Email sends a message with a signed one-time link that opens the approval screen in the Tryn UI pre-filled. The approval session is stored in Redis with a TTL matching the selected time box. If the human does not respond before the TTL expires, the request is automatically blocked. Once a human responds, Gate either grants the scoped access or blocks the request accordingly.

### 4.4 Risk Scoring Formula

The final risk score is a weighted sum of four normalized component scores. Semantic distance from agent purpose contributes thirty-five percent. Behavioral drift from the agent's baseline contributes thirty percent. Collusion detection flag contributes twenty-five percent. Resource sensitivity classification contributes ten percent. The resulting score between zero and one maps to low below 0.35, medium between 0.35 and 0.65, and high above 0.65. All weights and thresholds are configurable in the deployment configuration.

### 4.5 Gate API Surface

Gate exposes HTTP endpoints for agent access requests, agent registration and management, human approval and rejection actions, the Slack interactive callback, searchable decision history, and the service health status. Every endpoint requires a Keycloak Bearer token except the agent request endpoint, which uses mTLS for agent-to-gate authentication.

---

## 5. Agent Design — Tryn-Heal

### 5.1 Purpose and Scope

Tryn-Heal is an autonomous AI agent that watches all company pipelines continuously. When a component fails, it acts immediately and methodically — isolating the failed component without disrupting the rest of the pipeline, building a precise picture of what is connected to what, diagnosing the root cause, simulating a fix before applying it, applying the fix surgically, verifying the recovery, and learning from the experience so the same failure is faster to handle every subsequent time.

Tryn-Heal never restarts a full pipeline when only one component broke. It never applies a fix it has not simulated. It never leaves a component isolated longer than necessary. And it never pages a human for a failure pattern it has successfully handled before.

### 5.2 Recovery Flow — Eight Stages

**Stage 1 — Failure Event Reception**

Tryn-Heal receives failure events through two paths. The first is a Redpanda consumer subscribing to the pipeline failures topic where monitoring infrastructure publishes failure events. The second is a direct HTTP webhook endpoint. In both cases the event is validated, assigned a healing UUID for tracing, and immediately classified into a failure category: transient failure, resource exhaustion, configuration drift, code regression, data schema change, dependency failure, or network partition. This early classification guides which fix strategies are tried first.

**Stage 2 — Component Isolation**

Before any analysis begins, the failed component is isolated immediately. Upstream components redirect their output to a Redis queue buffer keyed by the component ID. Downstream components read from that queue instead of from the failed component. This happens within seconds of the failure event arriving. The rest of the pipeline continues running in degraded but functional mode while the repair happens in isolation. A degraded-mode event is published to the causal fabric.

**Stage 3 — Dependency Graph Query**

With the component isolated, Tryn-Heal queries the live dependency graph. The graph is maintained by a background observer process reading OTel trace spans from Elasticsearch every thirty seconds. The query returns the direct predecessors of the failed component — whose output feeds it — and the direct and transitive successors — whose input depends on it — up to three hops out. This is the true blast radius based on actual current connections.

**Stage 4 — Root Cause Analysis**

Tryn-Heal queries Elasticsearch for logs from the failed component and all direct neighbors in a five-minute window around the failure timestamp. These logs are sent to the LiteLLM gateway along with the component's registered schemas and recent metrics. The LLM returns a root cause category and explanation. Simultaneously, Qdrant is searched for similar past failures using an embedded failure signature. Any matching past fixes become the priority candidates.

**Stage 5 — Blast Radius Simulation**

Before touching production, Tryn-Heal simulates the proposed fix. The current dependency graph is copied in memory. The fix action is applied to the shadow copy of the failed component. Tryn-Heal then traverses all connections in the shadow graph, checking that upstream outputs still satisfy the repaired component's input schema contracts and that the repaired component's outputs still satisfy all downstream components' input schema contracts. If any contract is violated, the fix is rejected and the next candidate is tried. If all candidates fail, a human escalation is triggered.

**Stage 6 — Surgical Fix Application**

Once a fix passes simulation, Tryn-Heal records a before-state snapshot in PostgreSQL as a rollback anchor and applies the fix action to the real production component only. A health check timeout is started. If the component does not return to a healthy state within the configured timeout, Tryn-Heal executes the rollback from the before-state snapshot and triggers a human escalation.

**Stage 7 — Queue Drain and Reconnection**

Once the component is healthy, Tryn-Heal reads all items from the Redis queue buffer in order, replays them through the restored component, verifies each item is processed successfully, deletes the queue key, and restores normal upstream and downstream routing.

**Stage 8 — Verification, Memory Write, and Resolution**

Tryn-Heal runs health checks on the restored component and all direct neighbors — status endpoints and Prometheus metrics. If any neighbor fails, Tryn-Heal attempts a targeted repair before declaring success or escalating. When all checks pass, the full causal context is written to Qdrant as a fix memory entry. A complete healing record is written to PostgreSQL. Prometheus counters are incremented. The OTel trace is closed. A resolution event is published to the Redpanda resolutions topic and delivered to Gate through the causal fabric.

### 5.3 Live Dependency Graph — How It Works

The background observer process runs alongside the Tryn-Heal agent on a thirty-second cycle. Each cycle it reads OTel trace spans from Elasticsearch for the most recent thirty-five seconds. For any span representing a data flow between two components, it adds or refreshes a directed edge in the NetworkX graph annotated with data type, transfer volume, and last-seen timestamp. Edges not observed in any span for longer than five minutes are pruned as stale. The updated graph is serialized back to Redis for fast agent access and checkpointed to PostgreSQL every ten minutes.

### 5.4 Heal API Surface

Heal exposes endpoints for receiving failure webhook events, checking the status of an active healing cycle, retrieving the full live dependency graph, retrieving the specific predecessor, successor, and blast radius view for a named component, querying the healing history with filters, searching the fix memory by failure signature, and checking service health.

---

## 6. Causal Fabric — Cross-Agent Layer

### 6.1 Design Principle

The causal fabric is the feature that makes Tryn-Observed more than the sum of its two agents. It is the physical and logical connection between Gate and Heal, implemented as a set of Redpanda topics. Both agents publish to it and subscribe from it. Neither agent needs to know the internal implementation of the other — they communicate only through structured events on shared topics.

The fabric is not a reporting mechanism. It is a real-time signaling layer. Events published to it trigger immediate behavioral changes in the receiving agent within seconds.

### 6.2 Topic Architecture

| Topic | Publisher | Subscriber | Purpose |
|---|---|---|---|
| tryn.gate.decisions | Gate | Heal | Every access decision with full context |
| tryn.gate.flags | Gate | Heal | High-priority flags — collusion, drift spike, identity anomaly |
| tryn.pipeline.failures | External and Heal | Heal | Pipeline component failure events |
| tryn.heal.resolutions | Heal | Gate | Completed healing cycles with outcomes |
| tryn.heal.degraded | Heal | Gate | Components entering isolated state |
| tryn.causal.signals | Both | Both | Bidirectional structured cross-agent signals |

### 6.3 Cross-Agent Signal Logic

When Gate detects a collusion pattern involving agents accessing specific pipeline components, it publishes an elevated-scrutiny signal specifying which pipeline components to watch more closely, which agents were involved, and how long the elevated scrutiny should last. Heal receives this signal and reduces its graph observer interval for those components from thirty seconds to five seconds for the duration.

When Heal detects a failure pattern matching known attack signatures — unexpected data schema mutations, systematic configuration drift, deliberately patterned data corruption — it publishes a security-investigation signal specifying which components were affected and what Gate action is recommended. Gate receives this and raises the risk score threshold for any agent accessing resources connected to those components for the specified duration.

Both signal types carry an expiry timestamp. When the expiry passes, behavioral changes are automatically reversed with no human intervention required.

---

## 7. Tech Stack — Full Reference

### 7.1 Core Agent Stack

| Technology | Version | Role |
|---|---|---|
| Python | 3.12 | Primary language for both agents, observer, and CLI |
| LangGraph | 0.2.x | Agent graph orchestration for Gate and Heal |
| FastAPI | 0.111.x | HTTP API layer for both agents |
| Pydantic v2 | 2.7.x | Request and response validation and schema enforcement |
| Uvicorn | 0.30.x | ASGI server for FastAPI |
| NetworkX | 3.3 | Live pipeline dependency graph engine in Tryn-Heal |
| BAAI/bge-m3 | — | Open embedding model for all semantic operations |
| ONNX Runtime | 1.18 | Local embedding inference in both online and offline modes |

### 7.2 LLM Inference

| Technology | Version | Role |
|---|---|---|
| LiteLLM | 1.40.x | Unified LLM gateway — all providers plus Ollama |
| Ollama | latest | Local LLM runner for offline mode |
| User-configured model | any | OpenAI, Groq, Together, Mistral, Cohere, or any custom endpoint |

Supported providers: OpenAI (GPT-4o, GPT-4.1, o3), Groq (Llama 3.3 70B, Mixtral), Together AI, Mistral AI, Cohere, and any service exposing an OpenAI-compatible API endpoint including vLLM, LM Studio, and Jan. The user selects the provider, enters the API key, and types the model name they want to use through the model configuration screen.

### 7.3 Storage

| Technology | Version | Role |
|---|---|---|
| PostgreSQL | 16 | Agent registry, policies, audit log, healing history, graph snapshots |
| pgcrypto | built-in | Column-level encryption for sensitive fields |
| Qdrant | 1.9.x | Vector database — behavioral fingerprints, fix memory, intent embeddings |
| Redis | 7.2 | Approval sessions, collusion window, queue buffer, graph cache |
| Elasticsearch | 8.13 | Pipeline events, RCA log search, OTel traces for graph observer |

### 7.4 Security

| Technology | Version | Role |
|---|---|---|
| HashiCorp Vault | 1.16 | Secrets, JWT keys, mTLS PKI, AppRole machine auth |
| SPIFFE/SPIRE | 1.9.x | Cryptographic service identity certificates |
| OPA | 0.65.x | Rego policy evaluation — fully offline, sub-millisecond local call |
| mTLS | — | Mutual TLS for all agent-to-service internal communication |

### 7.5 Observability

| Technology | Version | Role |
|---|---|---|
| OpenTelemetry SDK | 1.24.x | Traces, metrics, logs from both agents — every node emits a span |
| OTel Collector | 0.100.x | Collect, process, and export telemetry to all backends |
| Prometheus | 2.52 | Metrics scraping — drift scores, risk gauges, pipeline health |
| Grafana | 10.4.x | Pre-built dashboards for ops teams |
| Kibana | 8.13 | Log search, audit trail, event timelines |

### 7.6 Messaging

| Technology | Version | Role |
|---|---|---|
| Redpanda | 24.1.x | Kafka-compatible event bus — causal fabric backbone |

Redpanda was chosen over Apache Kafka for being significantly lighter — no ZooKeeper dependency, faster startup, simpler single-node operations — while being fully API-compatible with all Kafka client libraries.

### 7.7 Auth and UI

| Technology | Version | Role |
|---|---|---|
| Keycloak | 24.x | SSO with OIDC and OAuth2 for all UI surfaces, four defined roles |
| React | 18.x | Control plane frontend |
| TypeScript | 5.x | Type-safe frontend |
| Vite | 5.x | Frontend build tool |
| shadcn/ui | latest | UI component library |
| React Flow | 11.x | Interactive pipeline dependency graph visualization |
| react-oidc-context | 3.x | Keycloak OIDC integration with automatic token refresh |

### 7.8 Infrastructure

| Technology | Version | Role |
|---|---|---|
| Docker | 26.x | Container runtime for all services |
| Docker Compose | 2.27.x | Multi-service orchestration on a single machine |
| Kubernetes | 1.30.x | Production cluster deployment |
| Helm | 3.15.x | Kubernetes packaging for online and air-gapped deployments |
| Nginx | 1.27.x | Reverse proxy serving the Tryn UI |

### 7.9 CLI

| Technology | Version | Role |
|---|---|---|
| Typer | 0.12.x | CLI framework with subcommands |
| Rich | 13.7.x | Terminal output — colors, tables, progress bars, status panels |
| Questionary | 2.0.x | Interactive prompts for the configuration wizard |
| PyYAML | 6.0.x | Configuration file read and write |
| Docker SDK for Python | 7.0.x | Programmatic container management |
| httpx | 0.27.x | Health check HTTP calls to all service endpoints |

---

## 8. System Design — Data Flow

### 8.1 Tryn-Gate — Step by Step

A company AI agent sends an HTTP POST request to the Gate FastAPI endpoint carrying its agent ID, the resource it wants to access, the action it wants to perform, and the text of its request.

FastAPI receives the request and Pydantic v2 validates the schema. If the schema is malformed, a 422 is returned immediately before the agent graph is entered.

The request enters the LangGraph agent graph at the identity verification node. Gate extracts the mTLS client certificate from the TLS handshake and calls the Vault PKI verify endpoint. If the certificate is invalid, a 403 is returned immediately. If valid, Gate queries the PostgreSQL agent registry. If the agent is not found, suspended, or under review, a 403 is returned. If the agent is active, its purpose vector ID and baseline vector ID are retrieved and the graph proceeds.

In the semantic intent node, the request text is passed to ONNX Runtime which produces a 1024-dimensional embedding in two to five milliseconds on CPU. Gate queries Qdrant with that vector against the agent purposes collection and computes cosine similarity. The similarity score is attached to the request context as the semantic risk component.

In the behavioral drift node, Gate retrieves the agent's baseline vector from Qdrant, computes the cosine distance between the current embedding and the baseline, updates the baseline using the exponential moving average, and writes the updated vector back to Qdrant. The drift score is attached to the context and the Prometheus gauge is updated.

In the collusion detection node, Gate queries Redis for the sorted set of all agent accesses within the configured time window, builds the cross-agent access graph in memory, and checks whether the combined accesses would reconstruct a sensitive aggregate. If a pattern is detected, the collusion flag is set and a high-priority event is immediately published to Redpanda.

In the OPA policy evaluation node, Gate assembles all signals into a policy input object and makes an HTTP POST to the local OPA evaluate endpoint. OPA returns its result. For ambiguous cases, Gate calls LiteLLM which routes to the user's configured LLM provider and returns a judgment.

The scoring node computes the final weighted risk score. For low risk, Gate writes the approve decision to PostgreSQL, closes the OTel span, publishes to Redpanda, and returns HTTP 200. For high risk, it returns HTTP 403. For medium risk, Gate creates the Redis approval session, sends the Slack or email notification, and polls Redis until a human decision arrives or the TTL expires.

### 8.2 Tryn-Heal — Step by Step

A failure event arrives on the Redpanda pipeline failures topic or via HTTP POST to the Heal webhook. FastAPI validates the event, assigns a healing UUID, opens the OTel span, and the event enters the LangGraph healing graph.

In the isolate node, Heal publishes rerouting commands so upstream components write to the Redis queue key and downstream components read from it. A degraded-mode event is published to the causal fabric.

In the dependency graph node, Heal reads the serialized NetworkX graph from Redis, calls the predecessor and successor queries for the failed component, and computes the full blast radius up to three hops. The blast radius is attached to the healing context.

In the RCA node, Heal queries Elasticsearch for logs from the failed component and neighbors in a five-minute window. The logs are sent to LiteLLM which routes to the user's configured LLM. The LLM returns a failure category and explanation. Simultaneously, Heal embeds a failure signature and queries Qdrant's fix memory collection for similar past fixes. Both results are assembled as prioritized fix candidates.

In the simulation node, Heal copies the NetworkX graph in memory, applies the highest-priority fix to the shadow copy of the failed component, and traverses all connections checking input and output schema contracts. If all contracts are satisfied, the simulation passes. If any contract fails, the next candidate is tried. If all candidates fail, human escalation is triggered.

In the fix application node, Heal writes the before-state snapshot to PostgreSQL and executes the fix against only the real production component. If the component does not become healthy before the timeout, the before-state is restored and a human escalation is triggered.

In the drain node, Heal reads all items from the Redis queue in order, replays each through the restored component, verifies each is processed, deletes the queue key, and restores normal routing.

In the verification node, Heal checks health for the restored component and all direct neighbors. If all pass, the healing is confirmed. If any neighbor fails, Tryn-Heal attempts a targeted repair on that neighbor before escalating.

In the memory write node, Heal upserts the full causal context to Qdrant, writes the healing record to PostgreSQL, increments Prometheus counters, closes the OTel span, and publishes the resolution event to Redpanda for the causal fabric to deliver to Gate.

---

## 9. Data Models

### 9.1 PostgreSQL Tables

**agents** holds the registry of all AI agents known to the platform. Each row contains the agent UUID, human-readable name, owner email, plain-text purpose description, the Qdrant vector ID for the purpose embedding, the Qdrant vector ID for the behavioral baseline, current status, trust score, Vault certificate reference, list of allowed resource types in JSON, and creation and update timestamps.

**gate_audit_log** is the immutable append-only record of every access decision ever made. Each row contains the decision UUID, request UUID, agent ID, resource, action, request text, final decision value, final risk score, boolean flags for semantic mismatch and behavioral drift and collusion, the OPA result, whether the LLM was called, approver identity and scope if human-approved, time-box duration, and the OTel trace ID. No service account holds UPDATE or DELETE privileges on this table — it is enforced at the database permission level.

**policies** stores each Rego policy file loaded into OPA. Each row contains the policy UUID, name, full Rego content, version integer, active boolean, creator email, and creation timestamp. Previous versions are deactivated rather than deleted to preserve the history of which policies were in effect at any point.

**pipeline_components** stores the registry of all pipeline components Tryn-Heal is aware of. Each row contains the string component ID used in the pipeline, pipeline ID, human-readable name, component type classification, JSON schema definitions for expected inputs and outputs, health endpoint URL, and creation timestamp.

**healing_records** stores the complete record of every healing cycle. Each row contains the healing UUID, component ID, pipeline ID, failure category, RCA summary, fix action in structured JSON, Qdrant fix memory vector ID if a memory fix was used, simulation pass boolean, success boolean, total duration in milliseconds, before-state snapshot for rollback reference, OTel trace ID, and creation timestamp.

**graph_snapshots** stores periodic checkpoints of the NetworkX dependency graph. Each row contains the graph serialized to JSON, the node and edge counts, and the snapshot timestamp.

### 9.2 Qdrant Collections

**agent_purposes** stores one vector per registered agent representing the semantic meaning of that agent's registered purpose. Created at registration time by embedding the purpose text. Queried during every semantic intent check stage.

**agent_baselines** stores one vector per registered agent representing that agent's current behavioral baseline. Initialized from the agent's first request and updated continuously. Queried and updated during every behavioral drift check stage.

**fix_memory** stores one vector per successful healing cycle. The vector is created by embedding a failure signature composed of the component type, failure category, error message, and graph state hash at the time of failure. Payload includes the full causal context needed to retrieve and apply the fix. Queried at the start of every RCA stage and written at the end of every successful healing cycle.

### 9.3 Redis Keys

Approval session keys use the prefix `tryn:approval:` followed by the request UUID. The value is a JSON object with current status, approver identity, approved scope, and time-box duration. TTL is set to the time-box duration in seconds and is not renewed.

Collusion window keys use the prefix `tryn:collusion:` followed by the agent ID and window timestamp. Each is a Redis sorted set where the score is the access timestamp and members are serialized access records. TTL equals the collusion detection window duration.

Queue buffer keys use the prefix `tryn:queue:` followed by the component ID. Each is a Redis list used as a FIFO buffer during component isolation. No TTL — deleted by the drain node on successful recovery.

The dependency graph cache key is `tryn:heal:graph`. Value is the full NetworkX graph in node-link JSON format. TTL is one hundred and twenty seconds, refreshed every thirty seconds by the observer.

Rate limiting keys use the prefix `tryn:ratelimit:` followed by the agent ID. Counters with a sixty-second TTL, incremented on every request and checked against the configured threshold.

---

## 10. API Design

### 10.1 Conventions

All APIs are REST with JSON request and response bodies. External callers authenticate using a Keycloak Bearer token in the Authorization header. Internal service-to-service calls use mTLS with SPIFFE SVIDs. All timestamps are ISO 8601 UTC. All IDs are UUID v4. Pagination uses page and page_size query parameters. Errors return a structured JSON body with an error string, a code string, and the request UUID for correlation with OTel traces. Every service exposes a health endpoint returning a structured JSON object with an overall status and a named check for each downstream dependency.

### 10.2 Tryn-Gate Endpoints

The **request endpoint** receives an agent access request and returns a decision with the decision value, a human-readable reason, and the request UUID.

The **agent registration endpoint** accepts a new agent's name, purpose text, list of allowed resources, and owner email. It creates the purpose vector in Qdrant, writes the agent to PostgreSQL, generates an mTLS certificate via Vault PKI, and returns the agent UUID, purpose vector ID, and the mTLS certificate.

The **agent list endpoint** returns all registered agents with name, status, trust score, last seen timestamp, and current drift indicator.

The **agent profile endpoint** returns the full profile of a single agent including behavioral baseline chart data, drift history, recent decision history, and registered allowed resources.

The **approve endpoint** receives a human approval decision for a pending escalation, validates the Keycloak token for the tryn-security or tryn-admin role, updates the Redis approval session, writes the approval to the audit log, and returns confirmation with the expiry timestamp.

The **reject endpoint** receives a human rejection, updates the Redis session, writes the rejection to the audit log, and returns confirmation.

The **Slack action endpoint** receives interactive button callbacks from Slack Block Kit messages, verifies the Slack signing secret, and internally calls the approve or reject endpoint.

The **decisions endpoint** returns a paginated, filterable log of all decisions from the PostgreSQL audit log, with filter parameters for agent ID, resource, decision type, date range, and flag type.

### 10.3 Tryn-Heal Endpoints

The **failure webhook endpoint** receives a pipeline component failure event and immediately returns the healing UUID and a status of healing started. Healing runs asynchronously in the LangGraph agent.

The **status endpoint** returns the current stage and elapsed time of a healing cycle by healing UUID, updated in real time as stages progress.

The **graph endpoint** returns the full current dependency graph — a list of nodes with component IDs, names, and current health status, and a list of directed edges with source, target, data type, and last-seen timestamp.

The **component graph endpoint** returns the specific view for a named component: direct predecessors, direct successors, computed blast radius score, and any currently active healing state.

The **history endpoint** returns a paginated, filterable list of all past healing records with filters for component ID, pipeline ID, success status, failure category, and date range.

The **memory search endpoint** accepts a failure signature and returns the top similar past fixes from Qdrant with similarity scores and full fix context.

### 10.4 Human Approval — Slack Integration

When Gate escalates a request to Slack, it sends a Block Kit message containing the agent name and ID, the resource and action requested, the risk score and contributing factors, colored flag indicators, a timer showing time remaining before expiry, a scope selector with radio buttons, a time-box picker, and Approve and Block action buttons. When the operator clicks a button, Slack posts the action payload to Gate's callback endpoint which processes the decision.

### 10.5 Human Approval — Email Integration

When Gate escalates via email, it generates a JWT signed with the Vault-stored signing key. The JWT payload includes the request UUID, the approver email, maximum allowed scope, and expiry timestamp. The email contains a summary of the escalation context and two one-time links — approve and reject. The Tryn UI serves an approval confirmation page at those links that validates the JWT, presents scope and time-box selectors, and calls the Gate API with the operator's confirmed selection.

---

## 11. UI Design

### 11.1 Tryn UI — Control Plane

The Tryn UI is a React single-page application served by Nginx and protected behind Keycloak OIDC. Users navigate to the Tryn UI URL and are redirected to Keycloak's login page. After authentication, Keycloak redirects back with a JWT. The JWT's role claims determine which screens and actions are visible.

**Screen 1 — Agent Registry**

Displays a table of all registered agents. Each row shows name, owner, status badge, trust score, last seen timestamp, and a drift trend indicator. Clicking a row opens a detail panel showing the agent's purpose text, allowed resources, a seven-day drift score chart, twenty most recent access decisions, and the mTLS certificate expiry date. Operators with appropriate roles can suspend the agent, update its purpose text, or update its allowed resources. A registration button opens a form to add new agents.

**Screen 2 — Live Approval Queue**

Shows all pending human escalation requests in real time via WebSocket. Each request appears as a card showing the agent name and ID, resource and action requested, risk score bar with contributing factor breakdown, flag indicators for semantic mismatch and drift and collusion, a countdown timer, and three action buttons: Approve, Block, and Escalate. The Approve button opens a dialog with scope and time-box selectors before confirming. After a decision, the card moves to the completed history section. The page never requires a manual refresh — all updates arrive via WebSocket.

**Screen 3 — Pipeline Dependency Graph**

Renders the live NetworkX dependency graph as an interactive React Flow canvas. Nodes represent pipeline components colored by health — green for healthy, amber for degraded or isolated, red for failed or actively healing. Edges show data flow direction. Nodes can be dragged to rearrange. Clicking a node opens a side panel showing its direct connections, registered schemas, last failure timestamp, and recent healing history. If a healing cycle is active for a component, the node shows an animation and the side panel shows the current stage and elapsed time updated in real time.

**Screen 4 — Model Configuration**

Presents the LLM provider and model selection form. The provider dropdown lists all supported providers. Selecting Ollama or Custom reveals a base URL input. All providers except Ollama show an API key input. A model name text field accepts any model string. A Test Connection button returns the connection result and response time. A Save button writes the configuration without requiring a service restart. A token usage chart below shows consumption by provider for the past seven days.

**Screen 5 — Audit Log Viewer**

A searchable, filterable table over the PostgreSQL gate_audit_log. Filter controls allow selection by agent, resource type, decision outcome, date range, and specific flag types. Expanding a row shows the full decision context: complete request text, all risk component scores, OPA result, LLM call result if applicable, approver identity and scope, and an OTel trace link that opens the full span waterfall in Kibana. An Export to CSV button downloads the current filtered result set for compliance reporting.

### 11.2 Grafana Pre-Built Dashboards

**Gate Overview** shows decisions per minute by outcome on a time-series panel, a risk score distribution histogram, a table of top agents by request volume, a drift score gauge panel per agent with color-coded thresholds, and event annotations marking collusion detections on the timeline.

**Heal Overview** shows a count of currently active healing cycles, rolling fix success rate for the past seven days, mean time to recovery by failure category, a table of all pipelines with health status and failure frequency sparklines, and a fix memory hit rate showing what percentage of cycles resolved from memory versus requiring fresh LLM analysis.

**Infrastructure** shows the health status of all sixteen services as colored stat panels, PostgreSQL connection count and query latency, Qdrant memory usage and query latency, Elasticsearch cluster health and indexing rate, Redpanda consumer lag per topic, and LiteLLM token consumption by provider.

### 11.3 Kibana Configuration

Four index patterns are configured at install time: Gate decisions indexed by created_at, Heal events indexed by created_at, the immutable audit trail, and raw pipeline component events. Four saved searches are pre-configured: all high-risk blocked decisions from the past twenty-four hours, all collusion events from the past seven days, all failed healing cycles from the past seven days, and all human escalations with their resolution outcomes from the past thirty days.

### 11.4 Keycloak Role Permissions

| Screen or Action | tryn-admin | tryn-security | tryn-ops | tryn-viewer |
|---|---|---|---|---|
| View agent registry | Yes | Yes | No | Yes |
| Register new agent | Yes | No | No | No |
| Suspend agent | Yes | Yes | No | No |
| View approval queue | Yes | Yes | No | Yes read-only |
| Approve or block escalations | Yes | Yes | No | No |
| View pipeline graph | Yes | No | Yes | Yes |
| View Grafana dashboards | Yes | No | Yes | Yes |
| View Kibana logs | Yes | Yes | Yes | Yes |
| Change model configuration | Yes | No | No | No |
| Export audit log | Yes | Yes | No | No |
| Access Keycloak admin | Yes | No | No | No |

---

## 12. Online vs Offline Modes

### 12.1 Design Philosophy

The decision to support both online and offline modes was made at the architecture level, not added as an afterthought. Every component in the platform was evaluated at design time for whether it could run without internet. Components requiring internet in their default configuration were either replaced with alternatives that run locally or configured to switch between cloud and local endpoints based on a single configuration value. The result is that ninety percent of the platform is identical between both modes. Only the LLM inference path changes.

### 12.2 What Changes Between Modes

In online mode, the LiteLLM gateway makes outbound HTTP calls to the user's configured external LLM provider API. In offline mode, LiteLLM routes all calls to a local Ollama instance running in a container on the same machine. No outbound HTTP call is made.

Embedding inference is identical in both modes. The BAAI/bge-m3 model runs as an ONNX export via ONNX Runtime in both cases, bundled directly inside the agent Docker images. No API call is made for embeddings in either mode.

Notification delivery changes in offline mode. Slack and email require outbound internet. In offline mode, the Tryn UI approval queue is the primary notification channel. An optional local webhook target can be configured to deliver approval escalation events to any URL reachable within the local network.

### 12.3 Switching Between Modes

Mode switching is done through the platform configuration file or by re-running the interactive configuration wizard with `tryn config`. After changing the mode, `tryn restart` applies the new configuration to the LiteLLM gateway without restarting any storage or infrastructure services. The switch takes under thirty seconds.

### 12.4 Air-Gapped Deployment Process

Air-gapped deployments require preparing all Docker images and the Ollama model on an internet-connected machine and transferring them to the isolated environment. The provided export script pulls all required Docker images and saves them to a compressed tarball, downloads the selected Ollama model in a transferable format, and packages the Helm chart for Kubernetes deployments if needed. On the air-gapped machine, the load script imports all images and the Ollama model. The normal `tryn install` and `tryn start` commands then work identically to an internet-connected deployment with offline mode selected in the wizard.

---

## 13. CLI Design

### 13.1 Design Philosophy

The CLI is the primary interface between the user and the platform during installation, configuration, startup, and ongoing operations. It was designed around three principles: every common operation is a single command, every command provides clear visual feedback at every step, and the first-time experience from a fresh clone to a running platform takes under ten minutes with no documentation required.

The CLI is a single Python module installed globally as the `tryn` command, using Typer for subcommand routing, Rich for all terminal output, Questionary for interactive prompts, the Docker SDK for container management, and httpx for health check calls.

### 13.2 Full Command Reference

**tryn install** — runs once after cloning. Checks system requirements: operating system, CPU core count, available RAM, available disk space, and required port availability. Installs Docker and Docker Compose if missing using the appropriate method for the detected OS. Installs all Python dependencies. Pulls all required Docker images. Builds the three Tryn-specific images for Gate, Heal, and UI. Registers the `tryn` command globally via pip.

**tryn start** — on first run, presents the interactive configuration wizard collecting admin email and name, platform display name, LLM mode and provider, API key and model name, notification channel configuration, and deployment mode. Writes configuration to `~/.tryn/config.yml`. On subsequent runs loads the existing configuration silently. Starts all sixteen services in dependency order with per-service health polling. After all services are healthy, prints all UI URLs, login credentials for first-time access, a summary of what each service is doing, and next steps for connecting an agent.

**tryn stop** — graceful shutdown of all containers preserving all data volumes.

**tryn restart** — without a service name, performs a rolling restart of all services. With a service name, restarts only that service without affecting others.

**tryn status** — displays a Rich-formatted table of all sixteen services with service name, status, uptime, port, and health check result. Shows current mode, configured provider, and model name.

**tryn logs** — without a service name, tails combined log output from all services. With a service name, tails only that service.

**tryn config** — re-runs the interactive configuration wizard, presenting current values as defaults. Restarts affected services after completing.

**tryn update** — pulls latest Docker images, rebuilds the three Tryn images from current local code, performs a rolling restart.

**tryn backup** — runs a PostgreSQL dump, triggers Qdrant snapshot API, runs an Elasticsearch snapshot to a local repository, and triggers Redis BGSAVE. Packages all outputs into a compressed tarball at `~/tryn-backup-{date}.tar.gz`.

**tryn restore** — accepts a path to a backup tarball. Stops all services, extracts and restores all data sources, restarts all services, runs health checks.

**tryn reset** — wipes all data and configuration. Asks the operator to type RESET to confirm. Removes all data volumes and the configuration file. Returns the platform to a clean state.

**tryn resetpassword** — prompts for the email address of the account to update. Looks up the account in Keycloak. If not found, displays a clear error. If found, presents a menu to select which service password to reset: Tryn UI, Grafana, Kibana, Keycloak admin, or all. Prompts for a new password and confirmation with minimum length validation. Updates the password via each selected service's admin API. For Grafana, calls the Grafana PUT user password API using service account credentials from Vault. For Kibana, calls the Elasticsearch change user password API since Kibana accounts are stored in Elasticsearch's security index. For Keycloak admin, prompts for the current master admin password as an additional verification step before calling the Keycloak admin reset password API. No service restart is required for any password change.

### 13.3 Configuration File Structure

The configuration file at `~/.tryn/config.yml` is a human-readable YAML file editable directly for advanced configurations not exposed through the wizard. It contains five top-level sections: platform identity and version, LLM configuration for both online and offline modes with all provider and model details, notification channel configuration for Slack and email, deployment mode selection between Docker Compose and Kubernetes, and tuning parameters for Gate risk scoring weights and thresholds and Heal graph observer intervals and simulation timeouts.

---

## 14. Open Source Structure

### 14.1 License

Apache 2.0. This license permits any individual or company to use, modify, and distribute the platform freely including commercial use and internal enterprise deployment without releasing modifications. It permits building a commercial hosted version of the platform without conflict. It includes a patent grant clause that protects both project maintainers and users from patent claims on the underlying technology by contributors.

### 14.2 Repository Layout

The repository is organized around five top-level directories.

**agents** contains one subdirectory per agent — gate and heal — each structured with subdirectories for the LangGraph graph definition, individual node implementations, FastAPI routers, service clients for each database and API dependency, the embedding encoder module, the causal fabric publisher, and Pydantic request and response models. The heal directory additionally contains the background observer as a separate module.

**infra** contains the Docker Compose files for online and offline modes and a configs subdirectory with pre-configured files for every infrastructure service: Grafana provisioning files and dashboard JSON files, Kibana configuration, the Keycloak realm export file pre-configuring all clients and roles, Prometheus scrape configuration, Vault configuration, OPA default policy files, Elasticsearch index templates, and Redpanda configuration. Database migration SQL files are also in this directory.

**ui** contains the React TypeScript frontend structured with pages for each of the five screens, shared components, hooks for WebSocket and authentication, and API client modules for the Gate and Heal APIs. The Nginx configuration and Dockerfile are at the root of this directory.

**cli** contains the main CLI entry point, one module per command in a commands subdirectory, and utility modules for Docker management, health checking, and configuration file operations.

**tests** is organized into three levels: unit tests testing individual node functions and service clients in isolation with mocked dependencies, integration tests testing complete flows against real running services, and end-to-end tests testing the full platform behavior from external actor inputs to observable outputs.

### 14.3 Open Source Community Files

A CONTRIBUTING.md file describes the contribution process: new features require a GitHub issue for discussion before a pull request is opened, pull requests require all existing tests to pass, new tests for any new behavior, and passing pip-audit and trivy scans. Code style is enforced by ruff for Python and ESLint and Prettier for TypeScript. A CODE_OF_CONDUCT.md based on the Contributor Covenant is included. Issue templates are provided for bug reports and feature requests. GitHub Actions runs the full CI pipeline on every pull request.

---

## 15. Phase 1 — Foundation

**Duration:** 2 weeks
**Goal:** All sixteen infrastructure services running, all databases initialized, all topics created, all pre-configured files loaded. The platform is ready to receive agent code in Phase 2.

### What Gets Built

The Docker Compose file defining all sixteen services with their images, environment variables, volume mounts, health checks, and network assignments. The offline compose override file adding Ollama and adjusting LiteLLM environment variables. The PostgreSQL migration file creating all tables with correct column types, constraints, indexes, and permission grants. Qdrant collections created with the correct vector dimensions and distance metrics. Elasticsearch index templates defining field mappings for all four index patterns. Vault initialized with AppRole configured for each service. The Keycloak realm export file pre-configuring all clients, roles, and default users. The OPA default Rego policy file. The Redpanda topic creation at startup. The Prometheus scrape configuration. The OTel Collector pipeline configuration. The Grafana provisioning files and pre-built dashboard JSON files. The Kibana index pattern and saved search configuration. The basic healthcheck.sh script used by Docker health checks and the CLI status command.

### Verification Approach

Every service's health endpoint must return a healthy response. PostgreSQL tables and indexes are verified through schema inspection. Qdrant collections are verified by checking the collections list API. Elasticsearch index templates are verified by checking the template API. The Keycloak admin console shows the pre-configured realm, clients, and roles. OPA is loaded with the policies and a test evaluation returns the expected result. All six Redpanda topics are present in the topic list.

### Phase 1 Tests

Unit tests verify the database schema by checking that all expected tables, columns, types, and constraints exist. Integration tests verify that each service's health endpoint returns healthy after the compose stack is started. Tests verify Qdrant collections exist and accept vector inserts of the expected dimensions. Tests verify Redpanda topics exist and that a test producer and consumer can exchange a message.

---

## 16. Phase 2 — Tryn-Gate Core

**Duration:** 3 weeks
**Goal:** The full Tryn-Gate agent running with all six decision stages, producing correct approve, block, and escalate decisions, with full audit logging and OTel tracing.

### What Gets Built

The LangGraph agent graph with all six nodes defined and connected with conditional edges that route to block on identity failure and to the appropriate downstream path based on risk score. The FastAPI application with all Gate API endpoints registered. The Pydantic request and response models for all endpoints. The ONNX Runtime encoder module loading the BAAI/bge-m3 ONNX model and producing embeddings from request text in two to five milliseconds on CPU. The Qdrant service client implementing purpose vector creation at registration, cosine similarity search, baseline retrieval, and baseline update using the exponential moving average formula. The PostgreSQL service client implementing agent registry lookup, immutable audit log insertion, and paginated decisions query. The Redis service client implementing approval session creation with TTL, collusion window sorted set operations, and rate limit counter management. The OPA service client making local HTTP evaluation calls and parsing results. The LiteLLM service client making LLM calls with the user's configured model and parsing the judgment from the response. The approval flow module including Slack Block Kit message construction, interactive message sending, action callback handling, JWT generation for email links, and SMTP email delivery. The Redpanda publisher emitting structured events to the Gate decisions and Gate flags topics. The Dockerfile for the Gate agent image.

### Performance Characteristics

A low-risk decision path that does not require an LLM call completes in under one hundred milliseconds on a well-resourced machine, using only the ONNX encoder, Qdrant, Redis, and OPA. A medium-risk decision path that triggers the LLM call adds the latency of the user's configured LLM provider — sub-second for Groq, two to five seconds for OpenAI, and variable for Ollama depending on hardware. A high-risk block on identity failure returns in under ten milliseconds without entering the LangGraph graph.

### Phase 2 Tests

Unit tests cover each node individually with mocked service clients: identity verification with a valid certificate, an invalid certificate, and an unregistered agent ID; semantic intent check with a high-similarity embedding, a low-similarity embedding, and a threshold edge case; behavioral drift check within baseline, above threshold, and baseline update verification; collusion detection with no pattern, a two-agent pattern, and a three-agent pattern at the sensitivity boundary; OPA evaluation returning each of the three possible results; risk scoring with all flag combinations producing the expected decision category.

Integration tests run against the live Gate service with all infrastructure services running: a full approve flow with a registered agent and a matching request, a full block flow with a semantic mismatch, a full escalation flow with a Slack mock receiving the notification and the approve callback returning successfully, a drift detection flow building a baseline and detecting drift on the eleventh request, and a collusion flow with two agents triggering the pattern.

---

## 17. Phase 3 — Tryn-Heal Core

**Duration:** 3 weeks
**Goal:** The full Tryn-Heal agent running with all eight healing stages, including the live dependency graph, RCA, blast simulation, surgical fix, and fix memory.

### What Gets Built

The LangGraph healing graph with all eight nodes and their conditional edges including the simulation retry loop and the rollback branch. The FastAPI application with all Heal API endpoints. The Pydantic models for failure events, healing status, graph data, and history records. The background graph observer process running on a thirty-second cycle reading OTel traces from Elasticsearch and updating the NetworkX graph in memory and Redis. The NetworkX graph module implementing the directed graph, predecessor and successor queries, bounded blast radius computation, edge pruning logic, Redis serialization, and PostgreSQL snapshot writes. The Elasticsearch service client implementing the log query by component ID and time window and the trace span query for the graph observer. The Qdrant service client implementing fix memory vector creation, similarity search by failure signature embedding, and fix memory upsert. The Redis service client implementing queue key creation, upstream rerouting notifications, drain operations, and queue key deletion. The LiteLLM service client for RCA reasoning prompts. The shadow simulation module implementing in-memory graph copy, fix application to the copy, and schema contract validation traversal. The Redpanda consumer subscribing to the pipeline failures topic. The Redpanda publisher for resolution and degraded-mode events. The Dockerfile for the Heal agent image and a separate Dockerfile for the background observer.

### Observer Behavior

The observer starts when Tryn-Heal starts and runs independently as a background task on a thirty-second cycle. It reads the current NetworkX graph from Redis on startup or initializes an empty graph if none exists. Each cycle it queries Elasticsearch for OTel spans with data-flow attributes in the past thirty-five seconds — a five-second overlap prevents gaps from timing jitter. For each qualifying span it adds or refreshes the directed edge between the source and target components. After processing all spans it prunes edges not seen in the past five minutes. It writes the updated graph to Redis and checks whether ten minutes have elapsed since the last PostgreSQL checkpoint, writing a snapshot if so.

### Phase 3 Tests

Unit tests cover each node individually: isolate verifying Redis queue key creation; graph query with a pre-populated NetworkX graph returning correct blast radius; RCA with mock Elasticsearch logs and mock LiteLLM returning category and explanation; simulation with a passing contract and a failing contract on a specific schema field mismatch; fix application with a successful health check and with a timeout triggering rollback; drain verifying items are processed in order; verify with all neighbors passing and with one failing to trigger targeted repair; memory write verifying the Qdrant upsert is called with correct payload.

Integration tests run against the live Heal service: a full healing cycle from failure event to resolution; a fix memory retrieval test where the second occurrence uses the stored fix instead of the LLM; a simulation failure test where the first candidate fails and the second passes; a rollback test where the fix application times out and the before-state is correctly restored.

---

## 18. Phase 4 — Causal Fabric

**Duration:** 1 week
**Goal:** Gate and Heal connected through Redpanda with cross-agent signals flowing in both directions and triggering behavioral changes in both agents.

### What Gets Built

The Redpanda publisher in Gate emitting structured JSON events to the Gate decisions topic after every decision and to the Gate flags topic after every collusion detection. The Redpanda consumer in Heal subscribing to the Gate decisions and Gate flags topics and reducing the graph observer interval for named components in response to elevated-scrutiny signals. The Redpanda publisher in Heal emitting structured JSON events to the Heal resolutions topic after every completed healing cycle and to the Heal degraded topic after every component isolation. The Redpanda consumer in Gate subscribing to the Heal resolutions and Heal degraded topics and adjusting risk scoring thresholds in response to security-investigation signals. The causal signals topic publisher and consumer in both agents for the bidirectional structured signal exchange. The signal expiry handling logic — a background task running on a sixty-second cycle that checks for expired signals and reverses the behavioral changes they introduced.

### Signal Schema

Every signal published to the causal signals topic is a JSON object containing a signal type field, a source agent field, a target agent field, a payload field with signal-specific data, and an expires-at field specifying when the behavioral change should be reversed. Gate signals to Heal carry the list of pipeline component IDs to watch more closely and the set of agent IDs that triggered the pattern. Heal signals to Gate carry the list of pipeline component IDs that experienced suspicious failures and the recommended Gate action.

### Phase 4 Tests

Integration tests verify the full cross-agent signal path in both directions: a collusion event in Gate produces a message on the Gate flags topic, Heal's consumer receives it and reduces its graph observer interval for the specified components, and the observer log confirms more frequent updates. A suspicious failure event in Heal produces a message on the causal signals topic, Gate's consumer receives it and raises the risk threshold, and a subsequent Gate decision for a related agent shows the elevated threshold in its risk score. Signal expiry tests verify that both types of behavioral changes are automatically reversed after their expiry timestamps pass.

---

## 19. Phase 5 — UI and Observability

**Duration:** 2 weeks
**Goal:** All UI surfaces running and populated with real data. Grafana dashboards showing live metrics. Kibana showing indexed events. Tryn UI showing live approval queue, agent registry, and pipeline graph.

### What Gets Built

The Vite React TypeScript frontend project with all five pages, the shared component library using shadcn/ui, the react-oidc-context authentication integration configured against the Keycloak OIDC provider, the WebSocket hook for real-time approval queue updates, the WebSocket hook for real-time pipeline graph health updates, the Gate API client, the Heal API client, and all five page implementations. The Nginx configuration serving the built React application and proxying API calls to the Gate and Heal FastAPI services. The Dockerfile for the UI image. The Grafana provisioning files that pre-load all three dashboards using Grafana's provisioning mechanism so no manual import is required. The Kibana API calls in the setup script that create the four index patterns and four saved searches. The password reset CLI command implementation calling each service's admin API.

### Keycloak Configuration

The realm export file pre-configures the Tryn realm with the Tryn UI, Grafana, and Kibana clients registered as OIDC clients with correct redirect URIs, scopes, and role claim mappings. The four roles are defined. A default admin user is created with a generated password printed once by `tryn start` and written to the init credentials file. TOTP enforcement is activated for the tryn-admin role.

### Phase 5 Tests

End-to-end UI tests using a browser automation library verify that the Tryn UI loads correctly and redirects to Keycloak login, logging in with valid credentials redirects back with correct role-specific views, the agent registry page shows a registered agent, the approval queue page shows a pending escalation created in the same test, clicking approve calls the Gate API and removes the card, the pipeline graph renders nodes from the Heal graph API, the model configuration form saves and the test connection button returns a success result, the audit log page shows a decision record, and the CSV export button triggers a file download.

---

## 20. Phase 6 — Offline Mode

**Duration:** 1 week
**Goal:** Full platform running with zero internet dependency. LLM inference through Ollama. All services local. Air-gapped deployment verified.

### What Gets Built

The offline Docker Compose override file adding the Ollama service definition with its volume for storing downloaded models, environment variable overrides for the LiteLLM container to route to the local Ollama base URL, and environment variable overrides for Gate and Heal to use offline provider configuration. Documentation for downloading models in an internet-connected environment and exporting them for transfer to an air-gapped machine. The image export script saving all required Docker images to a tarball with correct image tags. The image load script importing images from a tarball on an air-gapped machine. The Helm chart values file for air-gapped Kubernetes deployments configuring the local Ollama service and pre-loaded image registry references. Validation that ONNX Runtime embedding inference works identically in offline mode since it was always local.

### Behavior in Offline Mode

LLM response quality depends on the model downloaded and the machine's hardware. Smaller models like Llama 3.2 3B are faster on CPU-only machines but with lower reasoning quality for complex ambiguous cases. Larger models like Mistral 7B and Llama 3.1 8B produce better results but require more RAM. Machines with GPU access can run larger models at speeds comparable to cloud providers.

### Air-Gapped Verification Checklist

Before declaring Phase 6 complete, verification confirms that all sixteen services are healthy with outbound port 443 blocked at the network level, that a Gate access request is processed using the local Ollama model for LLM judgment, that a Heal failure event triggers a healing cycle that completes using the local Ollama model for RCA, that embedding inference produces correct similarity scores, that OPA policy evaluation works without any outbound calls, and that Vault secret retrieval works without any outbound calls.

### Phase 6 Tests

Integration tests for offline mode block outbound internet and verify that both agents process their respective request types successfully, that the health endpoints for both agents show the LiteLLM provider as ollama, that Qdrant similarity searches return correct results using locally generated embeddings, and that the full Gate request flow and full Heal recovery flow complete without any network errors.

---

## 21. Phase 7 — CLI and Distribution

**Duration:** 1 week
**Goal:** Full CLI working for all commands. Install experience from clone to running platform under ten minutes. Open source repository ready for public contribution.

### What Gets Built

The main CLI entry point module registering all subcommands using Typer. One module per command in the commands subdirectory with clear separation of concerns. The install command implementing system requirements detection, Docker installation for Ubuntu and macOS, Python dependency installation, image pulling, Tryn image building, and global CLI registration. The start command implementing the first-run wizard with Rich formatting and Questionary prompts, configuration file writing, service startup in dependency order with per-service health polling, and the startup summary display. All remaining commands in their own modules: stop, restart, status, logs, config, update, backup, restore, reset, and resetpassword. Utility modules for Docker operations, health check polling, and configuration read and write. The pyproject.toml with the correct entry point configuration. The install.sh bootstrap script handling the initial pip install. The README with the three-command quickstart, product description, and documentation links. The CONTRIBUTING.md, CODE_OF_CONDUCT.md, and GitHub Actions CI workflow.

### resetpassword Implementation Details

The command prompts for the operator's email, queries the Keycloak admin API to check whether the account exists, and returns a clear error if not. For Tryn UI, it calls the Keycloak admin user update API since login is federated through Keycloak. For Grafana, it calls the Grafana PUT user password endpoint using the service account credentials retrieved from Vault. For Kibana, it calls the Elasticsearch change user password API since Kibana accounts live in Elasticsearch's security index. For Keycloak admin, it prompts for the current master admin password as additional verification before calling the Keycloak admin reset password API. For all of the above, it runs all four updates sequentially with a confirmation line for each service. No service restart is required.

### Distribution Artifacts

The public GitHub repository under Apache 2.0 contains the full source code. GitHub releases for each version tag include release notes, links to Docker images on the container registry, and the Helm chart package. The container registry hosts pre-built Gate, Heal, and UI images for each released version. The Helm chart registry hosts the packaged chart. Documentation built from the docs directory covers quickstart, agent connection, pipeline webhook setup, offline deployment, and API reference.

### Phase 7 Tests

Unit tests for the CLI cover: system requirements detection correctly identifying installed and missing dependencies, the configuration wizard writing a correct config file for each provider selection, the service startup order and health polling, the status table correctly reflecting container states, and the resetpassword command correctly identifying accounts by email and calling each service's password API.

---

## 22. Phase 8 — Hardening and Security

**Duration:** 1 week
**Goal:** Production-grade security posture across all components. All known vulnerability surface minimized. Security documentation complete.

### What Gets Built

The GitHub Actions security scanning step running pip-audit on all requirements files and trivy on all built Docker images, failing the CI pipeline on any critical or high severity findings. Elasticsearch TLS configuration enabling HTTPS on the Elasticsearch HTTP API and inter-node communication. Kibana TLS configuration enabling HTTPS on the Kibana server. Grafana TLS configuration enabling HTTPS on the Grafana server. Rate limiting middleware in Gate FastAPI enforcing per-agent rate limits using Redis counters and returning HTTP 429 with a Retry-After header when exceeded. Keycloak TOTP enforcement for the tryn-admin role requiring time-based one-time password on every login. Network policy configuration in Docker Compose restricting which services are reachable on the host network versus the internal Docker network. Secrets rotation documentation describing how to rotate each type of secret in Vault without service downtime. Security hardening checklist in docs/security.md covering all steps for a production deployment. Incident response playbook in docs/incident-response.md describing what to do if a collusion event is detected, if Gate or Heal are compromised, if the Vault seal is lost, and if the audit log is found tampered with.

### Security Controls Summary

Authentication is enforced at every layer: external callers use Keycloak Bearer tokens, agents use mTLS client certificates, and internal services use Vault AppRole tokens. Authorization is enforced by OPA for all Gate access decisions, by Keycloak role claims for all UI actions, and by database permission grants for all storage operations. Audit is enforced by the immutable append-only PostgreSQL audit log and by the OTel trace on every decision and healing cycle. Data protection is enforced by pgcrypto column encryption for sensitive fields and by Vault encryption for all secrets. Network isolation is enforced by Docker network separation with no direct host exposure of internal service ports. Vulnerability management is enforced by automated scanning in CI and a documented process for applying patches.

### Phase 8 Tests

Security-specific tests verify that a request without a valid mTLS client certificate is rejected before entering the Gate agent graph, that OPA returns deny for an unknown resource type, that OPA returns deny for a suspended agent, that rate limiting returns 429 after the configured threshold and permits requests again after the TTL, that the PostgreSQL audit log table rejects UPDATE and DELETE statements from the Gate service account, that pip-audit returns no critical vulnerabilities across all requirements files, and that trivy returns no critical CVEs on the built Tryn images.

---

## 23. End-to-End Testing

End-to-end tests verify the entire platform as a system from the perspective of an external actor. They require the full Docker Compose stack running with all sixteen services healthy. No internal services are mocked — every call goes through the full request path.

### Test Environment Setup

The full stack is started using Docker Compose. A health polling script waits until every service's health endpoint returns healthy before tests begin. Test agents and test pipeline components are registered via API at the start of the session and cleaned up at the end. A test webhook secret is configured for the Heal failure endpoint. A Redpanda consumer is created at the start to capture events on all topics for assertion.

### E2E Suite — Tryn-Gate

**Full approve flow:** A test agent is registered with a purpose describing customer order status queries. A request is submitted with text matching that purpose. The response must contain a decision of approve. The PostgreSQL audit log must contain the record. The Redpanda decisions topic must contain a corresponding event. The OTel trace must be findable in Elasticsearch by the returned request ID.

**Full block flow:** A test agent is registered with a limited purpose. A request is submitted with text describing access to a high-sensitivity resource entirely outside the agent's purpose. The response must be a block decision with 403 status. The audit log must contain the block record with the semantic flag set to true.

**Collusion detection flow:** Two test agents are registered with different individually-permitted purposes. Agent A submits a request accessing one type of sensitive data. Agent B submits a request accessing complementary sensitive data within the collusion time window. The second request must return an escalate or block decision. A high-priority event must be present on the Gate flags Redpanda topic.

**Behavioral drift detection flow:** A test agent submits ten requests with text matching its registered purpose, establishing a behavioral baseline. An eleventh request is submitted with text describing a very different type of access. The response must show an elevated risk score compared to the first ten with the drift flag set to true in the audit record.

**Human approval flow:** A test agent is registered with a purpose that produces a medium-risk score on a specific request pattern. The request is submitted and the response must be escalate. A mock callback verifies the Slack Block Kit message contains the correct scope and time-box fields. A POST simulating the human clicking Approve with a specific scope is sent. A subsequent request from the same agent within the approved scope must return approve without re-escalating.

**Approval timeout flow:** A medium-risk escalation is triggered. No response is sent. After the configured timeout, checking the decision status must return block. The audit log must contain a timeout-block record.

### E2E Suite — Tryn-Heal

**Full healing cycle:** Test pipeline components are registered for a three-component pipeline. A failure event is submitted for the middle component. The healing status endpoint must progress through all stages. The final status must be completed with success true. The healing record must contain the full causal context. The Qdrant fix memory collection must contain a new entry. The Redpanda resolutions topic must contain a resolution event.

**Fix memory reuse:** The same failure event is submitted again. The healing cycle must complete in significantly less time — the RCA stage retrieves from Qdrant memory rather than calling the LLM. The healing record must reference the fix memory vector ID from the first cycle.

**Simulation rejection and retry:** A failure event is submitted for a component whose registered schemas cause the first fix candidate to fail simulation. The healing agent must try the second candidate. If it passes simulation, the fix is applied and the cycle completes. The healing record must show simulation pass on the second candidate.

**Blast radius verification:** A five-component test pipeline is registered with explicit schema contracts. A failure event is submitted for the third component. The healing cycle must isolate only the third component, apply the fix to only that component, drain the queue back through the restored component, and verify all five components pass health checks. The healing record must list all five components in the verified set.

**Rollback on timeout:** A failure event is submitted for a component whose health endpoint will not return healthy within the configured timeout. After the timeout, the healing agent must execute the rollback from the before-state snapshot and trigger a human escalation. The healing record must show success false with the rollback action recorded.

### E2E Suite — Causal Fabric

**Gate to Heal signal:** A collusion event is triggered in Gate. The Redpanda causal signals topic must receive an elevated-scrutiny signal within fifteen seconds. The Heal graph observer must confirm a reduced observation interval for the specified components.

**Heal to Gate signal:** A suspicious failure event is submitted to Heal. The Redpanda causal signals topic must receive a security-investigation signal within fifteen seconds. A subsequent Gate access decision for an agent accessing resources connected to the suspicious components must show an elevated risk score compared to an identical decision made before the signal.

**Signal expiry:** Both signal types are triggered with short expiry durations. After the expiry timestamps pass, the behavioral changes in both agents must be reversed automatically.

### E2E Suite — Offline Mode

The full offline E2E suite repeats the Gate full approve flow, Gate full block flow, Heal full healing cycle, and Heal fix memory reuse tests with the platform running in offline mode with Ollama providing LLM inference. Before tests, outbound internet on port 443 is blocked at the network level. After tests, it is restored. All tests must pass with identical assertions to the online suite. Both agents' health endpoints must show the LiteLLM provider as ollama.

### E2E Suite — CLI

The CLI test suite is a shell script exercising every command. It verifies that `tryn status` returns a table with all sixteen services marked as running. It verifies that `tryn logs gate` returns log output from the Gate service. It verifies that `tryn resetpassword` with a known email and a target service correctly updates the password via the service API and that the old password no longer works while the new password does. It verifies that `tryn backup` creates a tarball in the home directory containing all expected dump files. It verifies that `tryn restore` restores the backup and all services return to healthy status after restoration.

### Full E2E Execution

The complete E2E suite runs with a configured timeout of one hundred and twenty seconds per test. All tests are expected to pass. Results are saved to a timestamped results file. A summary shows the total count of passed tests, total duration, and exits with code zero on full pass and code one on any failure.

The expected result is all E2E tests passing across Gate, Heal, causal fabric, offline mode, and CLI suites in under two minutes total.

---

## 24. Deployment Guide

### 24.1 Single Machine — Docker Compose

Minimum requirements for a single-machine deployment are four CPU cores, eight gigabytes of RAM, and twenty gigabytes of available disk space. Recommended for comfortable operation is eight cores, sixteen gigabytes of RAM, and fifty gigabytes of disk.

The entire deployment is completed with three commands: clone the repository, run `tryn install`, and run `tryn start`. The install step handles Docker installation if not already present. The start step handles all service initialization, configuration, and startup. After `tryn start` completes, all UI URLs and login credentials are printed to the terminal.

For production single-machine deployments, data volumes should be located on a dedicated disk separate from the operating system disk to avoid disk pressure from log accumulation or large Elasticsearch indices affecting platform stability.

### 24.2 Kubernetes — Helm

For multi-node production deployments, the Helm chart is the recommended installation method. The chart requires Kubernetes 1.28 or later with a default storage class configured for dynamic volume provisioning. The operator creates the Tryn-Observed namespace, creates a Kubernetes secret containing the LLM API key, database password, and webhook secret, and installs the chart with appropriate values overrides. Resource limits and requests are defined in the default values and should be adjusted for the cluster's capacity. Horizontal pod autoscaling is configured for the Gate and Heal deployments to scale agent replicas based on CPU utilization.

### 24.3 Air-Gapped Kubernetes

For air-gapped Kubernetes deployments, the operator first runs the image export script on an internet-connected machine to collect all required images and the Ollama model into a transferable archive. The archive is transferred to the isolated environment through the operator's approved data transfer process. On the air-gapped cluster, images are loaded into the cluster's internal container registry or directly into each node's container runtime. The Helm chart is installed using the air-gapped values file that references the local image registry and disables all outbound integrations. The Ollama service is configured to use the pre-loaded model from a local path.

### 24.4 Upgrade Process

For Docker Compose deployments, `tryn update` handles the upgrade by pulling new images and performing a rolling restart. Data volumes are preserved across upgrades. Database migrations for new schema versions run automatically as part of the Gate and Heal container startup sequence through init containers defined in the compose file.

For Helm deployments, the chart is upgraded using the standard Helm upgrade command with the new chart version. The upgrade triggers a rolling update of each deployment applying new schema migrations through an init container defined in the chart for each service that uses PostgreSQL or Elasticsearch.

### 24.5 Backup and Disaster Recovery

The `tryn backup` command should run on a scheduled basis — daily for most deployments, hourly for high-transaction environments. The resulting tarball should be stored on infrastructure separate from the platform's host machine. For Kubernetes deployments, backup is performed by running the backup script as a Kubernetes CronJob and storing the archive in object storage.

Recovery from a complete host failure requires provisioning a new machine meeting minimum requirements, loading the backup tarball, and running `tryn restore` followed by `tryn start`. Recovery time depends on the size of the Elasticsearch and Qdrant data, which grows proportional to the platform's transaction volume and number of healing cycles performed.

### 24.6 Monitoring and Alerting

After deployment, configure alerting in Grafana for the following conditions: any service health check returning non-healthy for more than sixty seconds, the Gate drift score for any agent exceeding 0.8 for more than five minutes, the Heal fix success rate dropping below 85 percent in any one-hour window, the Redpanda consumer lag on any topic exceeding ten thousand messages, and the Elasticsearch cluster health entering red status.

For Kubernetes deployments, configure PagerDuty or OpsGenie integration with Grafana Alerting to ensure on-call engineers are paged for any of these conditions. The Tryn-Heal agent handles most pipeline failures autonomously, but a sustained low fix success rate or a growing consumer lag indicates a situation that requires human attention before it becomes a wider incident.

---

*Tryn-Observed — Apache 2.0 — github.com/tryn-observed/tryn-observed*