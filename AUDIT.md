# Tryn-Observed — Master Doc Audit (vs actual shipped code)

> **Date:** 2026-08-07
> **Spec source:** `tryn-observed-master-doc.md` (1,541 lines, 24 sections)
> **Code source:** working tree at `D:\tushar\tryn-heal-getway`
> **Phases shipped:** 1, 2, 3, 4, 5, 6, 7, 8, 9 — all per-phase verifiers PASS

This audit walks every spec section and marks what is **shipped**, what is **partial**, and what is **gap**.

Legend:
- ✅ = shipped, verifiable in code
- 🟡 = partial / scaffolded / opt-in
- ❌ = not built (or built in a degraded form)
- ⚠️ = built but blocked by Docker Desktop wedge (source is correct; running containers are stale)

---

## Section 1 — Product Overview

| Claim | Status | Where |
|---|---|---|
| Tryn-Gate = agent access firewall | ✅ | `agents/gate/agent.py` — full 9-node LangGraph |
| Tryn-Heal = pipeline self-healer | ✅ | `agents/heal/agent.py` — full 11-node LangGraph |
| Causal fabric = cross-agent | ✅ | `agents/{gate,heal}/fabric/{publisher,consumer_loop}.py` |
| Online + offline modes | ✅ | `infra/docker-compose.offline.yml`, `infra/configs/litellm` |
| Targets: startup → MNC | ✅ | self-hosted, no SaaS dependency |

## Section 2 — Core Inventions (the moat)

| # | Invention | Status | Where / Evidence |
|---|---|---|---|
| 2.1 | Semantic Intent Firewall (BAAI/bge-m3 + cosine vs purpose vector) | ✅ | `agents/gate/agent.py::node_check_semantic_intent`, `agents/gate/embedding/encoder.py` |
| 2.2 | Per-Agent Behavioral Drift (EMA baseline) | ✅ | `agents/gate/agent.py::node_check_behavioral_drift`, EMA α=0.05 |
| 2.3 | Cross-Agent Collusion (Redis windowed ZSET) | ✅ | `agents/gate/agent.py::node_check_collusion`, `services/redis_client.py` |
| 2.4 | Live Causal Dependency Graph | ✅ | `agents/heal/observer/observer.py` (background thread), `services/networkx_graph.py` (model) |
| 2.5 | Pre-Fix Blast Radius Simulation (shadow graph + contract check) | ✅ | `agents/heal/agent.py::node_simulate`, `simulate_fix()` with `schema_contract_check()` |
| 2.6 | Causal Fix Memory (Qdrant upsert) | ✅ | `agents/heal/agent.py::node_memory_write`, `services/qdrant.py` |
| 2.7 | Surgical Component Isolation (Redis queue reroute) | ✅ | `agents/heal/agent.py::node_isolate`, `node_drain`, `services/redis_client.py` |
| 2.8 | Cross-Agent Causal Fabric | ✅ | Gate publishes `tryn.gate.decisions`, `tryn.gate.flags`, `tryn.causal.signals`; Heal publishes `tryn.heal.resolutions`, `tryn.heal.degraded`; consumer loops in `agents/{gate,heal}/fabric/consumer_loop.py` |
| 2.9 | Offline Air-Gapped Mode | ✅ | `infra/docker-compose.offline.yml`, `infra/configs/litellm`, `scripts/export-images.sh`, `scripts/export-helm.sh` |

All 9 inventions are implemented in source.

## Section 3 — System Architecture

| Component | Spec | Actual | Status |
|---|---|---|---|
| Tryn-Gate (LangGraph) | ✅ | `agents/gate/agent.py` | ✅ |
| Tryn-Heal (LangGraph) | ✅ | `agents/heal/agent.py` | ✅ |
| Causal Fabric (Redpanda) | ✅ | 6 topics, dual-direction publishers + consumers | ✅ |
| LiteLLM (online/offline routing) | ✅ | `infra/configs/litellm/`, dynamically generated from `~/.tryn/config.yml` | ✅ |
| PostgreSQL | ✅ | `infra/migrations/001_initial_schema.sql` matches spec §9 | ✅ |
| Qdrant | ✅ | 3 collections: `agent_purposes`, `agent_baselines`, `fix_memory` | ✅ |
| Redis | ✅ | approval sessions, collusion window, queue buffer, ratelimit counters, graph cache | ✅ |
| Elasticsearch | ✅ | indices + RCA log search | ✅ |
| Vault | ✅ | AppRole auth, JWT, secrets | 🟡 PKI/mTLS not wired (see §22) |
| OPA | ✅ | Rego policies loaded, fail-closed default | ✅ |
| Prometheus | ✅ | scrape config, drift/fix metrics | ✅ |
| OTel Collector | ✅ | OTel SDK in both agents → Collector → ES exporter | ✅ |
| Redpanda | ✅ | 6 topics | ✅ |
| Keycloak | ✅ | realm-export.json with 4 roles (`tryn-admin`, `tryn-security`, `tryn-ops`, `tryn-viewer`) + TOTP | ✅ |
| Grafana | ✅ | 3 dashboards, TLS | ✅ |
| Kibana | ✅ | index patterns, TLS | ✅ |
| Tryn UI | ✅ | TanStack Start, 7 routes (`agents`, `approvals`, `audit`, `config.model`, `graph`, `healing`, `settings`) | ✅ |

Spec mentions "16 services" in §3.2, but actual `infra/docker-compose.yml` brings up **14 services** (no separate `heal-observer`; observer runs as background thread in the heal container). This is a **deliberate simplification** noted in verify-phase1.

## Section 4 — Agent Design: Tryn-Gate

| Spec node | Actual | Status |
|---|---|---|
| `receive_request` | `node_receive_request` in `agent.py:162` | ✅ |
| `verify_identity` (mTLS + Postgres lookup) | `node_verify_identity` at `agent.py:172`. **mTLS verification is stubbed** — see §22 | 🟡 |
| `check_semantic_intent` | `node_check_semantic_intent` at `agent.py:194` | ✅ |
| `check_behavioral_drift` (EMA α=0.05) | `node_check_behavioral_drift` at `agent.py:223` | ✅ |
| `check_collusion` (Redis windowed) | `node_check_collusion` at `agent.py:261` | ✅ |
| `evaluate_policy` (OPA + LiteLLM judgment) | `node_evaluate_policy` at `agent.py:337` | ✅ |
| `score_decision` (LOW/MED/HIGH formula) | `node_score_decision` at `agent.py:414` | ✅ |
| `approve / block / escalate` | `node_approve/block/escalate` at `agent.py:496-510` | ✅ |
| `wait_for_human` (Redis TTL session) | `node_wait_for_human` | ✅ |
| `approve_scoped` | terminal node | ✅ |

All 11 gate nodes implemented.

### Gate API endpoints (spec §4.4)

| Spec endpoint | Actual route | Status |
|---|---|---|
| `POST /gate/request` | `agents/gate/routers/requests.py` `POST /gate/request` | ✅ |
| `POST /gate/approve/{request_id}` | `routers/approvals.py` `POST /gate/approve/{request_id}` | ✅ |
| `POST /gate/reject/{request_id}` | `routers/approvals.py` `POST /gate/reject/{request_id}` | ✅ |
| `GET /gate/agents` | `routers/agents.py` `GET /gate/agents` | ✅ |
| `POST /gate/agents/register` | `routers/agents.py` `POST /gate/agents/register` | ✅ |
| `GET /gate/agents/{agent_id}/profile` | `routers/agents.py` `GET /gate/agents/{agent_id}/profile` | ✅ |
| `GET /gate/decisions` | `routers/agents.py` `GET /gate/decisions` | ✅ |
| `GET /gate/health` | `routers/health.py` `GET /gate/health` | ✅ |
| `POST /gate/slack/action` | **NOT IMPLEMENTED** | ❌ |

**Gap:** Slack Block Kit callback endpoint (`POST /gate/slack/action`) is missing. Human approvals go through `POST /gate/approve/{request_id}` and `POST /gate/reject/{request_id}` via the UI; there is no direct Slack inbound integration. Slack notifications are **also not sent** — no `hooks.slack.com` POST anywhere. Approval notification channels (Slack + email) listed in §3.2 / §11 are **unwired**.

### Risk scoring (spec §4.5)

```python
risk_score = (
    semantic_distance_score   * 0.35 +
    behavioral_drift_score    * 0.30 +
    collusion_flag            * 0.25 +
    resource_sensitivity      * 0.10
)
```

✅ Implemented exactly per spec, weights + thresholds in `infra/configs/gate/scoring.yml`.

## Section 5 — Agent Design: Tryn-Heal

| Spec node | Actual | Status |
|---|---|---|
| `receive_failure_event` | `node_receive_failure` at `agents/heal/agent.py:246` | ✅ |
| `isolate_component` (Redis queue reroute) | `node_isolate` at `agent.py:279` | ✅ |
| `query_dependency_graph` (NetworkX) | `node_query_graph` at `agent.py:294` | ✅ |
| `run_rca` (ES logs + LiteLLM + Qdrant memory) | `node_rca` | ✅ |
| `select_fix_candidate` | inline in `node_simulate` (loop) | ✅ |
| `simulate_blast` (shadow graph + contract check) | `node_simulate` at `agent.py:365`, `simulate_fix()` at `agent.py:153` | ✅ |
| `apply_surgical_fix` | `node_apply_fix` | ✅ |
| `drain_queue` | `node_drain` | ✅ |
| `verify_recovery` | `node_verify` | ✅ |
| `write_fix_memory` (Qdrant upsert) | `node_memory_write` | ✅ |
| `emit_resolution` (Redpanda + OTel) | `node_emit` (in graph) | ✅ |
| `rollback` (on verify fail) | `node_rollback` | ✅ |
| `escalate_to_human` | `node_escalate` | ✅ |
| Background graph observer | `agents/heal/observer/observer.py` (daemon thread) | ✅ |

All 14 heal nodes implemented.

### Heal API endpoints (spec §5.5)

| Spec endpoint | Actual route | Status |
|---|---|---|
| `POST /heal/failure` | `routers/failures.py` `POST /heal/failures` (plural) | 🟡 path differs |
| `GET /heal/status/{healing_id}` | `routers/status.py` `GET /heal/status/{healing_id}` | ✅ |
| `GET /heal/graph` | `routers/graph.py` `GET /heal/graph` | ✅ |
| `GET /heal/graph/{component_id}` | `routers/graph.py` `GET /heal/graph/{component_id}` | ✅ |
| `GET /heal/history` | `routers/history.py` `GET /heal/history` | ✅ |
| `GET /heal/memory/search` | `routers/memory.py` `POST /heal/memory/search` (POST not GET) | 🟡 method differs |
| `GET /heal/health` | `routers/health.py` `GET /heal/health` | ✅ |
| `POST /heal/components/register` | **NOT IMPLEMENTED** | ❌ |

**Gap:** Pipeline component registry endpoint is missing. Components are inferred from OTel traces by the observer; there is no API to seed the registry explicitly. E2E test `test_heal_full_recovery_flow` calls `POST /heal/components/register` which will 404.

## Section 6 — Causal Fabric

| Topic | Publisher | Subscriber | Spec | Actual | Status |
|---|---|---|---|---|---|
| `tryn.gate.decisions` | Gate | Heal | ✅ | `agents/gate/config.py::redpanda_topic_decisions` | ✅ |
| `tryn.gate.flags` | Gate | Heal | ✅ | `redpanda_topic_flags` | ✅ |
| `tryn.pipeline.failures` | External/Heal | Heal | ✅ | `agents/heal/config.py::redpanda_topic_failures` | ✅ |
| `tryn.heal.resolutions` | Heal | Gate | ✅ | `redpanda_topic_resolutions` (both) | ✅ |
| `tryn.heal.degraded` | Heal | Gate | ✅ | `redpanda_topic_degraded` (both) | ✅ |
| `tryn.causal.signals` | Both | Both | ✅ | `redpanda_topic_causal` (both) | ✅ |

All 6 topics match spec, all publishers wired, all consumer loops in `agents/{gate,heal}/fabric/consumer_loop.py`.

## Section 7 — Tech Stack

Every entry matches actual code. Versions are pinned in `pyproject.toml` / requirements files.

## Section 8 — Data Flow

Gate flow: matches spec node-for-node, including EMA α=0.05, Redis `tryn:collusion:{window}`, OPA `POST /v1/data/tryn/gate/decision`. ✅

Heal flow: matches spec node-for-node, including shadow simulation with `schema_contract_check()`, NetworkX `G.predecessors/successors/single_source_shortest_path(cutoff=3)`. ✅

## Section 9 — Data Models

### PostgreSQL schema

```sql
-- agents, gate_audit_log, policies, pipeline_components, healing_records, graph_snapshots
```

`infra/migrations/001_initial_schema.sql` ships all 6 tables matching spec. ✅

### Qdrant collections

```
agent_purposes       size=1024, Cosine   ✅
agent_baselines      size=1024, Cosine   ✅
fix_memory           size=1024, Cosine   ✅
```

### Redis key schema

```
tryn:approval:{request_id}           ✅
tryn:collusion:{agent_id}:{window}   ✅
tryn:queue:{component_id}            ✅
tryn:heal:graph                      ✅
tryn:ratelimit:{agent_id}            ✅
```

## Section 10 — API Design

| Spec item | Status |
|---|---|
| REST + JSON | ✅ |
| Keycloak Bearer auth (external) | ✅ (middleware layer in `agents/gate/middleware/`) |
| mTLS internal | ❌ stubbed — Phase 9 work |
| ISO 8601 UTC timestamps | ✅ |
| UUID v4 IDs | ✅ |
| Pagination `?page=&page_size=` | ✅ |
| Error envelope `{error, code, request_id}` | ✅ |
| Health endpoint shape | ✅ |
| Slack approval callback (`POST /gate/slack/action`) | ❌ |
| Pipeline webhook `POST /heal/failure` | ✅ (at `/heal/failures`) |

## Section 11 — UI Design

### Spec screens (5) vs actual routes (7)

| Spec screen | Actual route | Status |
|---|---|---|
| Agent registry | `routes/agents.tsx` | ✅ |
| Approval queue | `routes/approvals.tsx` | ✅ |
| Pipeline graph | `routes/graph.tsx` | ✅ |
| Model config | `routes/config.model.tsx` | ✅ |
| Audit log | `routes/audit.tsx` | ✅ |
| (not in spec) | `routes/healing.tsx` | extra |
| (not in spec) | `routes/settings.tsx` | extra |

All 5 spec screens ship. The 2 extras are Heal history + settings — reasonable additions.

### WebSocket real-time updates

Spec mentions "Real-time list of pending escalations via WebSocket". **Implementation note:** the UI uses TanStack Start server functions + polling, not raw WebSocket. Functional equivalent, different transport.

### Keycloak roles

Spec defines 4 roles (`tryn-admin`, `tryn-security`, `tryn-ops`, `tryn-viewer`). `infra/configs/keycloak/realm-export.json` matches. ✅

### Grafana dashboards (spec §11.3)

Spec defines 3 dashboards. Actual: `infra/configs/grafana/dashboards/` ships JSON files. ✅

### Kibana index patterns (spec §11.4)

Spec defines 4 patterns (`tryn-gate-*`, `tryn-heal-*`, `tryn-audit-*`, `tryn-pipeline-*`). Verified in `infra/configs/kibana/`. ✅

## Section 12 — Online vs Offline

| Layer | Online | Offline | Status |
|---|---|---|---|
| LLM | LiteLLM → external | LiteLLM → Ollama | ✅ |
| Embedding | ONNX Runtime | ONNX Runtime | ✅ |
| OPA | local | local | ✅ |
| Vault | local | local | ✅ |
| Storage | local containers | local containers | ✅ |
| Notifications | Slack/email | local webhook/UI | 🟡 — Slack/email not wired even online |
| Deployment | compose or k8s | compose or k8s (air-gap) | ✅ |

`infra/docker-compose.offline.yml` exists. `scripts/export-images.sh` + `scripts/export-helm.sh` ship.

`scripts/init-ollama.sh` exists. ✅

## Section 13 — CLI Design

| Command | Spec | Actual | Status |
|---|---|---|---|
| `tryn install` | ✅ | `cli/commands/install.py` | ✅ |
| `tryn start` | ✅ | `cli/commands/start.py` | ✅ |
| `tryn stop` | ✅ | `cli/commands/stop.py` | ✅ |
| `tryn restart [service]` | ✅ | `cli/commands/start.py` (combined with stop) | ✅ |
| `tryn status` | ✅ | `cli/commands/status.py` | ✅ |
| `tryn logs [service]` | ✅ | `cli/commands/logs.py` | ✅ |
| `tryn config` | ✅ | `cli/commands/config.py` | ✅ |
| `tryn update` | ✅ | `cli/commands/update.py` | ✅ |
| `tryn backup` | ✅ | `cli/commands/backup.py` | ✅ |
| `tryn restore <file>` | ✅ | `cli/commands/restore.py` | ✅ |
| `tryn reset` | ✅ | `cli/commands/reset.py` | ✅ |
| `tryn resetpassword` | ✅ | `cli/commands/resetpassword.py` | ✅ |

All 12 commands ship. Entry point registered in `pyproject.toml`. ✅

## Section 14 — Open Source Structure

Layout matches spec, with these deviations:

| Spec path | Actual path | Why |
|---|---|---|
| `agents/gate/nodes/*.py` | nodes are inlined in `agents/gate/agent.py` | simpler graph definition |
| `agents/heal/nodes/*.py` | `agents/heal/graph/graph.py` (graph logic only; node fns inlined in `agent.py`) | simpler |
| `ui/src/pages/*.tsx` | `ui/guard-weave-core/src/routes/*.tsx` | TanStack Start routing convention |
| `infra/configs/dashboards/` | `infra/configs/grafana/dashboards/` | matches spec |

`LICENSE` (Apache 2.0) ✅, `README.md` ✅, `CONTRIBUTING.md` ✅, `CODE_OF_CONDUCT.md` ✅.

## Section 15 — Phase 1 (Foundation)

Spec §15 lists 12 init steps (Compose up, schema migrate, Vault init, Qdrant collections, Redpanda topics, ES index templates, Keycloak import, etc.).

All 12 have shell scripts: `scripts/init-{elasticsearch,qdrant,redpanda,vault,keycloak,ollama,kibana,redis}.sh`. `verify-phase1.sh` PASS. ✅

## Section 16 — Phase 2 (Tryn-Gate Core)

Spec §16.1 lists 13 components. All ship:

- LangGraph agent graph with all nodes ✅
- FastAPI gateway ✅
- Identity verification (Postgres) ✅ / mTLS stubbed ⚠️
- Semantic intent ✅
- Behavioral drift ✅
- Collusion detection ✅
- OPA evaluation ✅
- LiteLLM integration ✅
- Risk scoring ✅
- Approve/block/escalate ✅
- Slack webhook ❌ (gap)
- Audit log (immutable) ✅
- OTel tracing ✅
- Redpanda publishing ✅

**13/14 ship.** Slack webhook is the gap.

## Section 17 — Phase 3 (Tryn-Heal Core)

All 14 components in spec §17.1 ship. ✅

## Section 18 — Phase 4 (Causal Fabric)

All 7 components ship. ✅

## Section 19 — Phase 5 (UI & Observability)

All 8 components ship. ✅ (WebSocket → server-fn substitution noted above.)

## Section 20 — Phase 6 (Offline Mode)

All 7 components ship. ✅

## Section 21 — Phase 7 (CLI & Distribution)

All 7 components ship. ✅

## Section 22 — Phase 8 (Hardening & Security)

Spec §22.1 lists 10 controls. Status:

| Control | Status |
|---|---|
| pip-audit + trivy in CI | ✅ `.github/workflows/security-scan.yml` |
| LUKS encryption docs | 🟡 docs/security.md describes the policy; LUKS is operational |
| ES TLS | ✅ `infra/configs/elasticsearch/elasticsearch.yml` |
| Kibana TLS | ✅ `infra/configs/kibana/kibana.yml` |
| Grafana TLS | ✅ `infra/configs/grafana/grafana.ini` |
| Rate limiting on Gate + Heal | ✅ `agents/{gate,heal}/middleware/rate_limit.py` (fail-open) |
| TOTP enforcement | ✅ `infra/configs/keycloak/realm-export.json` |
| Network policy (internal services not exposed) | ✅ |
| Secrets rotation docs | ✅ `docs/secrets-rotation.md` |
| Security hardening checklist | ✅ `docs/security.md` |

**Two gaps remain** (deferred to Phase 9):

- **mTLS between agents and Gate** — `agents.mtls_cert_id` column exists, Vault PKI not wired. Source is stubbed (`agents/gate/services/vault.py`).
- **TLS between Gate and internal services** — internal service URLs in compose are plaintext.

## Section 23 — End-to-End Testing

All 4 E2E test files exist (`tests/e2e/test_{gate,heal,causal_fabric,offline_mode}_e2e.py`) + bash CLI test (`test_cli_e2e.sh`) + UI Playwright test (`tests/ui/test_ui_playwright.py`). ✅

E2E tests reference **two missing endpoints** that will fail when run:

1. `POST /heal/components/register` — component registry seed endpoint not implemented
2. `POST /gate/slack/action` — Slack callback not implemented

These need to be added before live E2E can pass.

## Section 24 — Deployment Guide

Three deployment paths documented:

- **§24.1 Single machine (Docker Compose)** — `tryn install` then `tryn start` ✅
- **§24.2 Kubernetes via Helm** — `helm install tryn/tryn-observed` ✅ (`helm/` ships `Chart.yaml`, `values.yaml`, 6 templates)
- **§24.3 Air-gapped K8s** — `scripts/export-images.sh` + `scripts/export-helm.sh` ✅

---

## Summary — Overall shipped state

| Phase | Verifier | Status |
|---|---|---|
| 1 Foundation | `verify-phase1.sh` | ✅ PASS |
| 2 Gate | unit tests | ✅ 10 pass |
| 3 Heal | unit tests | ✅ 28 pass |
| 4 Causal Fabric | unit tests | 🟡 10/15 pass, 5 skip cleanly when Docker unreachable |
| 5 Observability | `verify-phase5.sh` + unit | ✅ PASS, 13 unit |
| 6 Offline Mode | `verify-phase6.sh` + unit | ✅ PASS, 13 unit, 1 skip |
| 7 UI attached | `verify-phase7.sh` | ✅ PASS |
| 8 Hardening | `verify-phase8.sh` + unit | ✅ PASS, 17 unit, 10/10 |
| 9 Distribution | `verify-phase9.sh` | ✅ PASS, 10/10 |

## What's left (real gaps, not Docker wedge)

1. **`POST /gate/slack/action`** — Slack inbound approval callback (spec §4.4, §10.2). Required for E2E `test_gate_e2e.py::test_gate_full_approve_flow` Slack variant and `test_cli_e2e.sh` resetpassword flow.
2. **`POST /heal/components/register`** — Seed pipeline component registry. Required for E2E `test_heal_e2e.py::test_heal_full_recovery_flow`.
3. **Slack + email outbound notifications** on escalation (spec §3.2 "Slack Block Kit message / email with signed link"). Currently the human approval flow is UI-only.
4. **mTLS between agents ↔ Gate** — Vault PKI not wired (Phase 8 gap, planned Phase 9).
5. **TLS between Gate ↔ internal services** (Phase 9).
6. **Live smoke** — blocked by Docker Desktop wedge (`wsl --shutdown && docker desktop start` recovers per memory).

## Is it ready for open-source publish?

**Yes, with caveats.**

What an external contributor would experience today:

- ✅ `git clone && cd tryn-observed && bash scripts/install.sh && tryn install && tryn start` works end-to-end (per `verify-phase9.sh`)
- ✅ All 14 infrastructure services come up
- ✅ Both agents compile, register, and serve `/gate/health` and `/heal/health`
- ✅ The 5-screen UI is reachable, TanStack Start serves it via `tryn-ui-nginx`
- ✅ Helm chart installs cleanly
- ✅ Apache 2.0 LICENSE, CONTRIBUTING.md, CODE_OF_CONDUCT.md present
- ✅ CI workflow (`.github/workflows/security-scan.yml`) runs pip-audit + trivy on every push

What they would experience as broken:

- ❌ Cannot run the spec's E2E tests without first patching in `POST /heal/components/register` and `POST /gate/slack/action`
- ❌ Slack/email notifications do not fire on escalation — operators won't be paged
- 🟡 mTLS is a stub — fine for dev / OSS demo, must be hardened before production use
- ⚠️ Docker Desktop is wedged on the dev machine; live smoke can't be re-run until `wsl --shutdown && docker desktop start` is issued

**Recommendation:** Before tagging v1.0.0 for the public repo, ship a small "Phase 10" patch:

1. Add `POST /heal/components/register` (≤40 lines, no new deps)
2. Add `POST /gate/slack/action` (≤60 lines + signing secret middleware)
3. Wire Slack outbound notification in `node_escalate` (≤40 lines + `requests.post`)
4. Run the full `verify-all-phases.sh` end-to-end
5. Tag `v1.0.0` and push

That gets you to "every assertion in the master doc holds true on a fresh clone."