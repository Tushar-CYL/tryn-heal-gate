# Tryn-Observed — Current Status, Issues, Resolutions & Roadmap

> **Document type:** Engineering status and roadmap
> **Version:** 1.0.0
> **Date:** August 2026
> **Purpose:** Complete record of what is built, what is broken, how to fix it, and what comes next

---

## Table of Contents

1. [What We Built — Complete Picture](#1-what-we-built--complete-picture)
2. [Architecture — What Is Running Now](#2-architecture--what-is-running-now)
3. [Current Status — Honest Assessment](#3-current-status--honest-assessment)
4. [Issues — Every Gap With Root Cause](#4-issues--every-gap-with-root-cause)
5. [Resolutions — How to Fix Every Issue](#5-resolutions--how-to-fix-every-issue)
6. [What We Want Next — Full Roadmap](#6-what-we-want-next--full-roadmap)
7. [Priority Order — Step by Step to Launch](#7-priority-order--step-by-step-to-launch)
8. [Architecture — What It Will Look Like After All Fixes](#8-architecture--what-it-will-look-like-after-all-fixes)
9. [Reliability Architecture](#9-reliability-architecture)
10. [Distribution Architecture](#10-distribution-architecture)
11. [Security Architecture — Before vs After](#11-security-architecture--before-vs-after)
12. [Definition of Done — OSS Production Launch](#12-definition-of-done--oss-production-launch)

---

## 1. What We Built — Complete Picture

Tryn-Observed is a two-agent AI security and pipeline recovery platform. It is feature-complete against the master architecture document. Every section from §1 through §24 of the master doc has corresponding code in the repository.

### What Is in the Repository Right Now

**Tryn-Gate agent** — fully implemented as a LangGraph graph with six decision stages: identity verification via mTLS certificate check and PostgreSQL registry lookup, semantic intent fingerprinting using BAAI/bge-m3 via ONNX Runtime comparing request embeddings against registered agent purpose vectors in Qdrant, behavioral drift detection comparing current request against each agent's living behavioral baseline with exponential moving average updates, cross-agent collusion detection using Redis time-windowed correlation across all agent outputs, OPA policy evaluation using Rego rules with LiteLLM LLM fallback for ambiguous cases, and final risk scoring producing approve, block, or human escalation decisions. All decisions are written to the immutable PostgreSQL audit log and emitted as OTel traces.

**Tryn-Heal agent** — fully implemented as a LangGraph graph with eight healing stages: failure event reception from Redpanda or webhook, immediate component isolation with Redis queue buffer rerouting, live dependency graph query via NetworkX, root cause analysis using Elasticsearch log search and LiteLLM reasoning, pre-fix blast radius simulation against a shadow graph copy checking schema contracts, surgical fix application with before-state snapshot for rollback, queue drain and reconnection, and full verification of the restored component and all neighbors. Fix memory is stored in Qdrant with full causal context and retrieved via similarity search on subsequent similar failures.

**Background graph observer** — runs on a 30-second cycle reading OTel trace spans from Elasticsearch to infer real data flow edges, pruning stale edges, and serializing the updated NetworkX graph to Redis. Checkpoints to PostgreSQL every 10 minutes.

**Causal fabric** — six Redpanda topics connecting both agents: gate decisions, gate flags, pipeline failures, heal resolutions, heal degraded, and causal signals. Cross-agent signals with expiry timestamps and a 60-second expiry handler that reverses behavioral changes automatically.

**Full 16-service Docker Compose stack** — PostgreSQL, Redis, Qdrant, Elasticsearch, Kibana, Grafana, Keycloak, Vault, OPA, Redpanda, Prometheus, OTel Collector, Nginx, LiteLLM proxy, Tryn-Gate, Tryn-Heal. All with health checks, pre-configured infra/configs directories, and init scripts.

**PostgreSQL schema** — 6 tables: agents, gate_audit_log (append-only, no DELETE/UPDATE privilege), policies, pipeline_components, healing_records, graph_snapshots.

**Qdrant collections** — 3 collections: agent_purposes, agent_baselines, fix_memory. All with cosine similarity, correct vector dimensions.

**Redis key patterns** — 5 patterns: approval sessions with TTL, collusion window sorted sets, queue buffer lists, dependency graph cache, rate limit counters.

**React UI** — 5 screens built in TanStack Start at ui/guard-weave-core/: Agent Registry, Live Approval Queue with real-time WebSocket, Pipeline Dependency Graph with React Flow, Model Config with provider selector and test connection, Audit Log Viewer with CSV export. Nginx proxying /api/* to agents. Keycloak SSO wired.

**CLI** — all 12 commands: install, start, stop, restart, status, logs, config, update, backup, restore, reset, resetpassword.

**Online and offline modes** — docker-compose.offline.yml with Ollama, image export script for air-gapped environments, LiteLLM routing configuration for both modes.

**Test suite** — 93 unit tests across Gate (13), Heal (28), Fabric (10), Offline (13), Security (17), Phase 10 (12). E2E test files written: test_gate_e2e.py, test_heal_e2e.py, test_causal_fabric_e2e.py, test_offline_mode_e2e.py, plus a bash CLI test.

**Documentation** — 9 docs: quickstart, connect-agent, pipeline-webhook, offline-deploy, api-reference, security, incident-response, secrets-rotation, windows.

**OSS hygiene** — LICENSE (Apache 2.0), CONTRIBUTING.md, CODE_OF_CONDUCT.md.

**Helm chart** — 12 files under helm/ including Chart.yaml, values.yaml, and templates.

**Phase verifiers** — 10 phase verifier scripts plus verify-all-phases.sh umbrella runner.

### What Is NOT in the Repository

These items are confirmed missing or incomplete from the actual repo audit:

- scripts/verify-audit-log.sh — referenced in security.md but file does not exist
- Vault PKI cert-issue flow in agents/gate/services/vault.py — file exists but only KV/Transit
- ASGI middleware in Gate enforcing mTLS client certificate on incoming requests
- Redpanda consumer in Gate that auto-suspends agents on collusion detection
- Scheduled task for Vault AppRole secret-id rotation
- gate_audit_log_hmac table in PostgreSQL
- Nightly job that computes and stores the HMAC digest
- GitHub Actions release workflow with image building, Cosign signing, and SBOM generation
- Real CA-issued TLS certificates — dev placeholders in infra/configs/elasticsearch/certs/
- Cluster-loss disaster recovery section in docs/incident-response.md
- OTel to Elasticsearch load test results and confirmed sampling configuration
- helm lint and helm template CI step in GitHub Actions

---

## 2. Architecture — What Is Running Now

### Platform Overview

```
External actors
    │
    ├── Company AI agents ──────────────► Tryn-Gate (FastAPI :8000)
    │                                          │
    └── Pipeline failure events ─────────────► Tryn-Heal (FastAPI :8001)
                                               │
                        ┌──────────────────────┴──────────────────────┐
                        │           Redpanda — Causal Fabric           │
                        │  6 topics · 60s expiry handler               │
                        └──────────────────────────────────────────────┘
                                              │
┌─────────────────────────────────────────────────────────────────────────────────────┐
│  Docker Compose network — tryn-internal (all on 172.20.0.0/16)                      │
│                                                                                      │
│  Storage:        PostgreSQL :5432 · Redis :6379 · Qdrant :6333 · ES :9200           │
│  Security:       Vault :8200 · OPA :8181                                             │
│  Observability:  Prometheus :9090 · OTel Collector :4317 · Grafana :3000            │
│  Auth + UI:      Keycloak :8080 · Kibana :5601 · Tryn UI :3100 · Nginx :443         │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### Service Dependency Graph

```
Level 1 — must start first (no dependencies):
    PostgreSQL  ──  Redis  ──  Qdrant  ──  Elasticsearch  ──  Redpanda

Level 2 — depends on Level 1:
    Vault  ──  OPA  ──  Prometheus

Level 3 — depends on Levels 1 and 2:
    Tryn-Gate  ──  Tryn-Heal  ──  Graph Observer  ──  LiteLLM

Level 4 — depends on Levels 1, 2, and 3:
    OTel Collector  ──  Grafana  ──  Kibana  ──  Keycloak  ──  Nginx  ──  Tryn UI
```

### Current Authentication Model

```
Company agent → Tryn-Gate
    Auth method:  Bearer token + IP allowlist   ← CURRENT (insecure for prod)
    Should be:    mTLS client certificate        ← MISSING

Tryn-Gate → PostgreSQL:   scram-sha-256 password from Vault KV   ← correct
Tryn-Gate → Qdrant:       API key from Vault KV                   ← correct
Tryn-Gate → Redis:        password from Vault KV                  ← correct
Tryn-Gate → OPA:          no auth (localhost only)                ← acceptable
Tryn-Gate → Vault:        AppRole role-id + secret-id             ← correct
Tryn-Heal → same pattern as Gate                                  ← correct

Human operators → Tryn UI → Keycloak OIDC → JWT on all API calls ← correct
```

### LiteLLM Routing

```
Online mode:
    Gate/Heal → LiteLLM proxy :8002 → External provider API
    Providers: OpenAI / Groq / Together / Mistral / Cohere / Custom endpoint
    Config:    User provides API key + model name via tryn config wizard

Offline mode:
    Gate/Heal → LiteLLM proxy :8002 → Ollama :11434 → local GGUF model
    Models:    Llama 3.2 3B / Mistral 7B / any Ollama-supported model
    Config:    docker-compose.offline.yml + model pre-pulled during tryn install
```

### Data Flow — Gate Decision (current)

```
Company agent HTTP POST /gate/request
    │
    ▼
FastAPI + Pydantic v2 validation
    │
    ▼
LangGraph node 1: identity verify
    → Vault PKI verify (PARTIAL — cert check not enforced on request)
    → PostgreSQL agents table lookup
    → if unknown/suspended → block → return 403
    │
    ▼
LangGraph node 2: semantic intent
    → ONNX Runtime: embed request_text (BAAI/bge-m3)
    → Qdrant: cosine search vs agent.purpose_vector_id
    → if similarity < threshold → flag + raise risk score
    │
    ▼
LangGraph node 3: behavioral drift
    → Qdrant: retrieve agent.behavioral_baseline_vector
    → compare embeddings → update baseline (EMA)
    → if drift > threshold → flag + raise risk score
    │
    ▼
LangGraph node 4: collusion detection
    → Redis: ZRANGEBYSCORE time-windowed cross-agent accesses
    → build correlation graph → check sensitivity thresholds
    → if collusion pattern → flag + publish to Redpanda gate.flags
    → CURRENT GAP: does NOT auto-suspend the agents involved
    │
    ▼
LangGraph node 5: OPA policy evaluation
    → OPA HTTP API: evaluate Rego rules with all signals
    → if ambiguous → LiteLLM call for judgment
    │
    ▼
LangGraph node 6: risk scoring + decision
    → weight formula: semantic(0.35) + drift(0.30) + collusion(0.25) + sensitivity(0.10)
    → low (<0.35) → approve → PostgreSQL audit log → OTel → Redpanda
    → high (≥0.65) → block  → PostgreSQL audit log → OTel → Redpanda
    → medium → escalate → Redis approval session → Slack/email → wait
```

### Data Flow — Heal Recovery (current)

```
Failure event → Redpanda tryn.pipeline.failures OR POST /heal/failure
    │
    ▼
LangGraph node 1: receive + classify
    → Pydantic validation → assign healing UUID → open OTel span
    → classify: transient / resource / config-drift / code-regression / schema / dependency / network
    │
    ▼
LangGraph node 2: isolate component
    → Redis: SET tryn:queue:{component_id} → buffer upstream output
    → signal upstream: redirect output to queue
    → signal downstream: read from queue
    → publish tryn.heal.degraded to causal fabric
    │
    ▼
LangGraph node 3: query dependency graph
    → Redis: GET tryn:heal:graph → deserialize NetworkX DiGraph
    → G.predecessors(component_id) → G.successors(component_id)
    → blast radius computation (bounded shortest path, cutoff=3)
    │
    ▼
LangGraph node 4: RCA
    → Elasticsearch: query logs ±5 min around failure timestamp
    → LiteLLM: RCA prompt with logs + metrics
    → Qdrant: embed failure signature → similarity search fix_memory
    → assemble prioritized fix candidates (memory first, LLM second)
    │
    ▼
LangGraph node 5: blast simulation
    → copy NetworkX graph in memory
    → apply fix to shadow component
    → traverse: check input/output schema contracts at each neighbor
    → PASS → proceed to fix application
    → FAIL → next candidate → loop (max 5 candidates → escalate if all fail)
    │
    ▼
LangGraph node 6: apply surgical fix
    → PostgreSQL: write before-state snapshot
    → apply fix action to real production component ONLY
    → health check timeout → if timeout → rollback → escalate
    │
    ▼
LangGraph node 7: drain queue
    → Redis LRANGE tryn:queue:{component_id} → replay in order
    → verify each item processed → DEL queue key → restore routing
    │
    ▼
LangGraph node 8: verify + write memory
    → health check: restored component + all direct neighbors
    → Qdrant: upsert fix memory with full causal context
    → PostgreSQL: insert healing_records
    → Prometheus: increment tryn_heal_fixes_total
    → OTel: close healing trace span
    → Redpanda: publish tryn.heal.resolutions → causal fabric → Gate
```

---

## 3. Current Status — Honest Assessment

### Overall Status

| Dimension | Status | Notes |
|---|---|---|
| Source code feature-complete | YES | Every §1–§24 item has code in the tree |
| Production-ready for internal use | ALMOST | Needs Docker wedge cleared and verify-all-phases.sh green |
| Production-ready for public OSS | NO | 10 gaps block this |
| Anyone can docker pull and trust it | NO | No public images exist yet |
| Achievable in 2 focused weeks | YES | If all 10 gaps are owned |

### Test Suite Status

| Suite | Count | Status |
|---|---|---|
| Gate unit tests | 13 | Green |
| Heal unit tests | 28 | Green |
| Fabric unit tests | 10 | 10 pass, 5 skip (Redpanda unreachable on this host) |
| Offline unit tests | 13 | Green |
| Security unit tests | 17 | Green |
| Phase 10 unit tests | 12 | Green |
| **Total unit** | **93** | **Green (with noted skips)** |
| E2E — Gate | Written | NOT green (Docker wedge) |
| E2E — Heal | Written | NOT green (Docker wedge) |
| E2E — Fabric | Written | NOT green (Docker wedge) |
| E2E — Offline | Written | NOT green (Docker wedge) |
| E2E — CLI bash | Written | NOT green (Docker wedge) |
| verify-all-phases.sh | Exists | NOT run to green on any host |

### Feature Coverage

| Feature | In repo | Works |
|---|---|---|
| Gate 6-stage decision flow | YES | YES (unit tested) |
| Heal 8-stage recovery flow | YES | YES (unit tested) |
| Live NetworkX dependency graph | YES | YES |
| Blast radius simulation | YES | YES |
| Fix memory (Qdrant) | YES | YES |
| Causal fabric (6 topics) | YES | YES (partial Redpanda skip) |
| React UI (5 screens) | YES | YES |
| CLI (12 commands) | YES | YES |
| Online LLM mode | YES | YES |
| Offline Ollama mode | YES | YES |
| mTLS enforcement on Gate | PARTIAL | NO — column and vault.py exist, not wired |
| Auto-suspend on collusion | PARTIAL | NO — publish works, action not automated |
| Vault AppRole auto-rotation | PARTIAL | NO — procedure in docs, no scheduled task |
| Audit log HMAC digest | NO | NO — script and table missing |
| Production TLS certs | NO | NO — dev placeholders only |
| Public signed Docker images | NO | NO — never built or published |
| Helm chart CI tested | NO | NO — lint never run in CI |
| OTel load tested | NO | NO — enabled but never load tested |
| Cluster-loss runbook | NO | NO — section missing from incident-response.md |

---

## 4. Issues — Every Gap With Root Cause

### Issue 1 — Docker Desktop Wedged (Blocks E2E Verification)

**Severity:** Critical for verification — does not affect source code correctness

**What happened:** Docker Desktop on the Windows/WSL development machine entered a stalled state on or around 2026-08-03. Containers from previous sessions became stale. The verify-all-phases.sh umbrella runner cannot execute because the Docker daemon is unresponsive.

**Root cause:** WSL2 memory pressure or a Docker Desktop update that left the VM in an inconsistent state. Common on Windows machines with limited RAM running all 16 services simultaneously.

**Effect:** The E2E test files exist and are correctly written. The unit tests pass. But nobody has confirmed that the system is actually end-to-end runnable as shipped because verify-all-phases.sh has never returned green on any host.

**Evidence:** The bash tool on the Windows session returned: `/usr/bin/bash: line 1: cd: too many arguments` — confirming the path handling issue in the WSL environment.

---

### Issue 2 — mTLS Not Enforced on Incoming Agent Requests (Security Gap)

**Severity:** High — this is a security product that doesn't enforce its primary agent authentication mechanism in production

**What is missing:** The `mtls_cert_id` column exists in the agents table. The `agents/gate/services/vault.py` file exists. But two things are missing: the Vault PKI cert-issue flow (the code that generates a client certificate when an agent registers) and the ASGI middleware in the Gate FastAPI application that validates the client certificate on every incoming request.

**Root cause:** This was explicitly marked as "NOT in this phase" during Phase 8 and deferred. The master doc §4.2 promises mTLS. The implementation was started (column, service file) but not completed.

**Effect:** Company agents currently authenticate with Bearer tokens and IP allowlist only. On an untrusted network, this is insufficient for a security product. Any process with the Bearer token and network access can call Gate.

**Evidence:** Confirmed by Claude Code repo audit: "agents/gate/services/vault.py exists but does not include PKI cert-issue flow (only KV/Transit per Phase 8 memory)"

---

### Issue 3 — Auto-Suspend on Collusion Is Manual (Behavior Gap)

**Severity:** High — the master doc implies automatic agent suspension on collusion detection

**What is missing:** When Gate detects a cross-agent collusion pattern, it publishes a high-priority flag to the Redpanda `tryn.gate.flags` topic. But there is no consumer that reacts to this event by automatically setting the involved agents' status to `suspended` in the PostgreSQL agents table. A human operator must manually run an UPDATE query to suspend agents.

**Root cause:** The collusion detection and publishing logic was built correctly. The automatic response — the Redpanda consumer that reacts to collusion events — was not built. This is the gap between detecting a threat and acting on it.

**Effect:** Collusion events are detected and published but the agents involved continue operating until a human intervenes. In a real attack scenario, this window of continued operation is the damage window.

---

### Issue 4 — Vault AppRole Auto-Rotation Is Manual (Operational Gap)

**Severity:** Medium — a documented procedure exists but no automation

**What is missing:** The `docs/secrets-rotation.md` file describes the manual procedure for rotating Vault AppRole secret IDs. There is no scheduled task — no cron job, no systemd timer, no Docker Compose scheduled service — that actually performs the rotation on a schedule.

**Root cause:** The documentation was written to describe what should happen. The automation that makes it happen was not built.

**Effect:** If the Vault AppRole secret-id is never rotated, a leaked secret-id remains valid indefinitely. Best practice is weekly rotation. Currently the rotation only happens if a human remembers to do it.

---

### Issue 5 — Audit Log HMAC Digest Does Not Exist (Security Gap)

**Severity:** High — docs/security.md references a script that does not exist

**What is missing:** Three things are missing together: the `scripts/verify-audit-log.sh` script, the `gate_audit_log_hmac` table in PostgreSQL, and the nightly job that computes the HMAC digest of the audit log and stores it in the hmac table.

**Root cause:** The security documentation was written describing the intended tamper-detection mechanism. The implementation was deferred and marked as "NOT in this phase" during Phase 8.

**Effect:** The gate_audit_log table is append-only by database permission, which prevents the Gate service account from modifying records. But there is no independent tamper detection. If someone gains database admin access and modifies records, there is no way to detect the tampering. The HMAC digest stored separately provides that independent verification.

**Evidence:** Confirmed by Claude Code: "scripts/verify-audit-log.sh does NOT exist (confirming gap #5 is real)"

---

### Issue 6 — Production TLS Certificates Are Dev Placeholders

**Severity:** High for production use — medium for initial OSS release with clear documentation

**What is missing:** The `infra/configs/elasticsearch/certs/` directory contains development placeholder certificates — ca.crt, es.crt, and related files — that were generated for local development. These certificates are self-signed with development parameters and should never be used in a production deployment.

**Root cause:** Real CA-issued certificates require a domain name and a certificate authority, which cannot be provided in a generic open-source repository. The dev placeholders were shipped as a functional starting point.

**Effect:** Anyone deploying Tryn-Observed in production using these certificates without replacing them will have insecure TLS — browsers and clients will show certificate warnings and security tools will flag the connection as untrusted.

---

### Issue 7 — No Public Docker Images (Distribution Gap)

**Severity:** Critical for OSS launch

**What is missing:** There are no published Docker images for Tryn-Observed. A new user who clones the repository must build all images locally, which takes 10-20 minutes, can fail on machines with limited disk or CPU, and gives the user no cryptographic proof that the images match the source code.

**Root cause:** No GitHub Actions release workflow has been created. Image building, signing, and publishing were always planned as post-feature work.

**Effect:** Nobody on the internet can `docker pull tryn/tryn-gate:1.0.0`. The project cannot be used by anyone who is not willing to build everything locally from source.

---

### Issue 8 — Helm Chart Never CI-Tested

**Severity:** Medium — chart files exist but correctness is unverified

**What is missing:** The Helm chart has 12 files including Chart.yaml, values.yaml, and templates. But there is no CI step that runs `helm lint` or `helm template` to verify that the chart is syntactically correct and renders valid Kubernetes manifests.

**Root cause:** Helm chart was created as part of Phase 9 but no CI integration was added alongside it.

**Effect:** The chart may have template errors that would only be discovered when a user tries to install it on a Kubernetes cluster. This is the worst time to discover a bug in a distribution artifact.

---

### Issue 9 — Cluster-Loss Runbook Missing

**Severity:** Medium — operational gap

**What is missing:** The `docs/incident-response.md` covers four failure scenarios: collusion event detected, Gate or Heal compromised, Vault seal lost, and audit log tampered with. The scenario of complete host or cluster loss — the machine running Docker Compose is destroyed — is not covered.

**Root cause:** The four covered scenarios were the most security-relevant. Infrastructure disaster recovery was not part of the security documentation focus.

**Effect:** An operator whose machine fails has to figure out recovery on their own. Given that Tryn-Observed stores the trust model for all company AI agents, a long recovery time is a serious operational risk.

---

### Issue 10 — OTel to Elasticsearch Under Load Is Untested

**Severity:** Low-medium — works in development, behavior at scale unknown

**What is missing:** The OTel Collector pipeline that exports traces and metrics to Elasticsearch was enabled in Phase 5 and has never been load tested. The backpressure behavior when Gate or Heal is under high request volume is unknown. The sampling configuration for high-volume environments has not been determined.

**Root cause:** Phase 5 was focused on getting OTel working correctly. Load testing is a separate activity that requires a realistic traffic load, which is not available in a development environment.

**Effect:** In a production environment with high agent request volume, the OTel Collector could become a bottleneck, causing backpressure into Gate and Heal and degrading their response times. Or Elasticsearch could receive more data than it can index, causing write rejections.

---

## 5. Resolutions — How to Fix Every Issue

### Resolution 1 — Fix Docker Desktop Wedge

**Time estimate:** 1 hour

**Steps:**

Run WSL shutdown from PowerShell or Command Prompt as administrator: `wsl --shutdown`

Wait 30 seconds for all WSL processes to terminate cleanly.

Open Docker Desktop and wait for it to fully start. The Docker whale icon in the system tray should show green.

Navigate to the repository root in WSL.

Run the health check first: `docker ps` — should show no containers if starting fresh. Then run: `docker compose ps` from the infra directory to confirm Compose can communicate with Docker.

Run the verification suite: `bash scripts/verify-all-phases.sh`

Record the actual test output. This is the ground truth of where the project stands. The expected output is all phase verifiers passing with the unit test counts matching the 93 test total.

**WSL memory fix (if Elasticsearch fails to start):**

Create or edit `%USERPROFILE%\.wslconfig` on Windows and add:
```
[wsl2]
memory=8GB
processors=4
```

Then run `wsl --shutdown` again and restart Docker Desktop.

**If vm.max_map_count is the issue (Elasticsearch startup error):**

In the WSL terminal run: `sudo sysctl -w vm.max_map_count=262144`

To make it permanent add `vm.max_map_count=262144` to `/etc/sysctl.conf` inside WSL.

---

### Resolution 2 — Wire mTLS via Vault PKI

**Time estimate:** 2-3 days

**What to build:**

Part A — Vault PKI cert-issue flow in `agents/gate/services/vault.py`:

Add a method `issue_agent_certificate(agent_id, common_name)` that calls the Vault PKI secrets engine to generate a client certificate for the agent. The Vault PKI engine must be enabled at the `pki/` path and configured with a root CA and an intermediate CA. The issued certificate has the agent UUID as the common name and a 90-day TTL. The certificate, key, and issuing CA certificate are returned to the caller and the cert serial number is stored as `mtls_cert_id` in the agents table.

Part B — Certificate delivery at agent registration:

The `POST /gate/agents/register` endpoint currently returns the agent UUID and purpose vector ID. After this resolution, it also returns the client certificate and private key in PEM format. The registering team uses this certificate in all subsequent requests to Gate.

Part C — ASGI middleware in Gate FastAPI that validates client certificates:

Add a Starlette middleware class that runs before every request handler. The middleware extracts the client certificate from the TLS connection (available in the ASGI scope as `ssl_object` or through the connection's peer certificate). It verifies the certificate against the Vault PKI CA root certificate. It checks that the certificate is not revoked by calling the Vault PKI CRL endpoint. It extracts the agent UUID from the common name and adds it to the request state so the LangGraph identity verification node can use it without a separate header-based agent ID.

Part D — Update docker-compose.yml to enable TLS on the Gate Nginx upstream:

The Nginx configuration serving Gate must be updated to request client certificates (`ssl_verify_client on; ssl_client_certificate /certs/ca.crt;`). The CA certificate from Vault PKI is mounted into the Nginx container.

Part E — Update the CLI tryn start to configure Vault PKI on first run:

Add a Vault PKI initialization step to the first-run sequence: enable the PKI engine, configure the CA, set the maximum lease TTL, and configure a role for agent certificates.

**Files to modify:**
- `agents/gate/services/vault.py` — add PKI methods
- `agents/gate/main.py` — add ASGI middleware
- `agents/gate/routers/agents.py` — return cert in register response
- `infra/configs/nginx/tryn.conf` — add ssl_verify_client
- `cli/commands/start.py` — add Vault PKI init step
- `infra/migrations/002_mtls.sql` — confirm mtls_cert_id column exists

---

### Resolution 3 — Auto-Suspend on Collusion

**Time estimate:** 1 day

**What to build:**

A Redpanda consumer background task that runs inside the Gate agent process. It subscribes to the `tryn.gate.flags` topic. When it receives a message with `signal_type: collusion_detected`, it extracts the list of `agents_involved` from the payload. For each agent ID in the list, it calls the existing `agents/gate/services/postgres.py` method to update the agent's status to `suspended` and writes the suspension reason and timestamp. It then publishes a suspension event to `tryn.gate.decisions` so the causal fabric delivers the event to Heal and to the Tryn UI's agent registry in real time.

The consumer also handles the Redpanda `tryn.causal.signals` topic for elevated-scrutiny signals from Heal. When a security-investigation signal arrives, it temporarily raises the risk score threshold for agents touching the affected pipeline components for the signal's expiry duration.

**Files to modify:**
- `agents/gate/fabric/consumer.py` — add collusion event handler
- `agents/gate/services/postgres.py` — confirm suspend_agent method exists or add it
- `agents/gate/main.py` — start consumer as background task on application startup

---

### Resolution 4 — Vault AppRole Auto-Rotation

**Time estimate:** 1 day

**What to build:**

A scheduled rotation script at `scripts/rotate-vault-secrets.sh` that performs the AppRole secret-id rotation. The script authenticates to Vault using the current secret-id, generates a new secret-id for each AppRole (tryn-gate, tryn-heal, tryn-observer, tryn-litellm), writes the new secret-ids to a staging location in Vault KV, sends a SIGUSR1 signal to the Gate and Heal Gunicorn processes (or triggers a Docker container restart) so they re-read their credentials, waits for the health endpoints to return healthy, and removes the old secret-ids.

A cron job entry in the tryn Docker Compose stack running the rotation script weekly. For Docker deployments this is a `scheduler` service using a lightweight cron container. The scheduler service mounts the Vault credentials needed to perform rotation.

An update to `cli/commands/update.py` to run the rotation script as part of `tryn update`.

Documentation update in `docs/secrets-rotation.md` to describe the automated rotation and how to trigger manual rotation if needed.

**Files to create:**
- `scripts/rotate-vault-secrets.sh` — the rotation script
- `infra/docker-compose.scheduler.yml` — scheduler service definition

**Files to modify:**
- `docs/secrets-rotation.md` — document automated rotation
- `cli/commands/update.py` — trigger rotation on update

---

### Resolution 5 — Audit Log HMAC Digest

**Time estimate:** 1 day

**What to build:**

Part A — PostgreSQL table `gate_audit_log_hmac`:

A new migration file `infra/migrations/003_audit_hmac.sql` creates the table with columns: id (UUID), digest_date (date, unique), row_count (integer), first_id (UUID), last_id (UUID), hmac_sha256 (varchar 64), computed_at (timestamptz). The HMAC is computed over the concatenated string of all row IDs and risk scores for the day, keyed with a secret stored in Vault.

Part B — `scripts/verify-audit-log.sh`:

A script that retrieves the HMAC key from Vault, queries all rows in gate_audit_log for the specified date range, computes the expected HMAC, and compares it to the stored value in gate_audit_log_hmac. If they match, it exits 0. If they do not match, it exits 1, prints which dates have mismatches, and publishes a tamper-detection alert to `tryn.platform.alerts`.

Part C — Nightly job:

Added to the scheduler service (created in Resolution 4). Runs nightly at 01:00 after the backup job. Queries the previous day's gate_audit_log rows, computes the HMAC, and inserts the record into gate_audit_log_hmac. The HMAC key is retrieved fresh from Vault on each run.

Part D — Integration with `tryn backup`:

The backup command includes the gate_audit_log_hmac table in the pg_dump. When restoring, the verify script is run as a post-restore check to confirm the restored audit log matches the backed-up HMAC digests.

**Files to create:**
- `infra/migrations/003_audit_hmac.sql`
- `scripts/verify-audit-log.sh`

**Files to modify:**
- `cli/commands/backup.py` — run verify script post-backup
- `cli/commands/restore.py` — run verify script post-restore
- `docs/security.md` — update to describe working implementation

---

### Resolution 6 — Production TLS Certificates

**Time estimate:** 2-4 hours (documentation and tooling, not cert generation itself)

**What to build:**

The repository cannot ship real production certificates. What it must ship is clear tooling and documentation for replacing the dev placeholders.

Create `scripts/generate-certs.sh` that accepts a domain name and a CA type (self-signed for internal networks, Let's Encrypt for internet-facing, or path to existing CA) and generates the correct certificate files in the expected locations under `infra/configs/elasticsearch/certs/`.

Update `docs/quickstart.md` to include a required "Before you start production" section that lists certificate replacement as the first step before exposing the platform to a network.

Update the tryn start command to detect whether the dev placeholder certificates are still in place and warn the user with a visible message before starting if they are. The warning should not block startup — it should make the situation impossible to miss.

Add `.gitignore` entries to exclude any real certificate files from ever being committed to the repository.

**Files to create:**
- `scripts/generate-certs.sh`

**Files to modify:**
- `docs/quickstart.md` — add production cert section
- `cli/commands/start.py` — add cert placeholder detection warning
- `.gitignore` — exclude real cert files

---

### Resolution 7 — Public Signed Docker Images (GitHub Actions Release Pipeline)

**Time estimate:** 2-3 days

**What to build:**

A GitHub Actions workflow file at `.github/workflows/release.yml` that triggers on `git tag v*.*.*` push. The workflow has the following jobs in sequence:

Job 1 — test: runs the full pytest suite (93 unit tests must pass), runs pip-audit on all requirements files (no critical vulnerabilities), runs trivy on all built images (no critical CVEs), runs `helm lint` and `helm template` on the Helm chart.

Job 2 — build: uses docker/build-push-action with buildx to build multi-platform images (linux/amd64 and linux/arm64) for tryn-gate, tryn-heal, and tryn-ui. Images are tagged with the git tag version and with latest. Images are pushed to both Docker Hub (tryn/tryn-gate:VERSION) and GitHub Container Registry (ghcr.io/tryn-observed/tryn-gate:VERSION).

Job 3 — sign: uses sigstore/cosign-installer and cosign-action to sign all three images using keyless signing via Sigstore. The signing identity is the GitHub Actions OIDC token for the repository. The signature is attached to the image in the registry.

Job 4 — sbom: uses anchore/syft-action to generate an SBOM in SPDX format for each image. The SBOM is attached to the GitHub release as a downloadable artifact.

Job 5 — release: creates a GitHub release with the git tag, a generated changelog from conventional commits, the SBOM files attached, and links to the published Docker Hub and GHCR images.

Additionally add a PR workflow at `.github/workflows/ci.yml` that runs on every pull request: pytest, pip-audit, trivy image scan, helm lint.

**Files to create:**
- `.github/workflows/release.yml`
- `.github/workflows/ci.yml`

**Docker Hub configuration:**
- Create Docker Hub organization `tryn` or use personal account
- Create repositories: tryn-gate, tryn-heal, tryn-ui
- Add `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` secrets to GitHub repository

**GHCR configuration:**
- GHCR uses the repository's GITHUB_TOKEN automatically — no extra secrets needed

---

### Resolution 8 — Helm Chart CI Testing

**Already covered by Resolution 7.** The GitHub Actions CI workflow (ci.yml) runs `helm lint helm/` and `helm template helm/ --debug > /dev/null` on every pull request. This catches template errors before they reach a user.

Additionally add a Helm chart smoke test: install the chart into a kind (Kubernetes-in-Docker) cluster in the CI environment using the GitHub Actions service containers, wait for all pods to reach Ready state, and run a basic health check against Gate and Heal.

---

### Resolution 9 — Cluster-Loss Runbook

**Time estimate:** 2-3 hours

**What to build:**

Add a section to `docs/incident-response.md` titled "Complete host or cluster loss — disaster recovery".

The section covers: what constitutes cluster loss (machine destroyed, disk corrupted, container runtime unrecoverable), what is at risk (all data since last backup, active approval sessions, current behavioral baselines), and the recovery procedure:

Step 1 — provision a new machine meeting minimum requirements (4 CPU cores, 8GB RAM, 40GB disk, Ubuntu 22.04 LTS or equivalent).

Step 2 — install Git, clone the repository, run `tryn install`. This reinstalls all dependencies and builds or pulls all images.

Step 3 — retrieve the latest backup from wherever it is stored (local path, S3 bucket, network share). The backup file is a timestamped tarball created by `tryn backup`.

Step 4 — run `tryn restore /path/to/backup.tar.gz`. This restores all data: PostgreSQL schema and data, Redis snapshots, Qdrant collection snapshots, Elasticsearch indices, and the config directory.

Step 5 — run `tryn start`. The configuration wizard is skipped because the restored config directory contains the existing configuration.

Step 6 — run `bash scripts/verify-audit-log.sh` to confirm the restored audit log has not been tampered with.

Step 7 — update DNS or inform company agents of the new machine's IP address.

Expected recovery time objective: under 30 minutes from provisioning a new machine to all services healthy, assuming the backup is accessible.

---

### Resolution 10 — OTel Load Testing and Sampling Configuration

**Time estimate:** 1 day

**What to build:**

A load test script at `scripts/load-test-otel.sh` that uses `hey` or `ab` (Apache Bench) to send a burst of 1000 requests per second to Gate for 60 seconds while monitoring the OTel Collector's queue size, Elasticsearch indexing rate, and Gate's p95 response latency.

The test records: does Gate's p95 response latency increase significantly under load, does the OTel Collector's queue back up, does Elasticsearch show write rejections in the cluster health API, and does the OTel Collector recover without dropping spans after the burst ends.

Based on the test results, add OTel Collector sampling configuration to `infra/configs/otelcol/otelcol.yml`. The recommended configuration: probabilistic sampling at 100% for all blocked and escalation decisions, probabilistic sampling at 10% for low-risk approve decisions, and 100% sampling for all healing events. This keeps the critical security events fully traced while reducing Elasticsearch load from routine approvals.

Document the load test results and the chosen sampling configuration in `docs/api-reference.md` under an "Observability at scale" section.

---

## 6. What We Want Next — Full Roadmap

### Immediate — Close Gaps to OSS Launch (2 weeks)

The 10 issues above must all be resolved before tagging v1.0.0. They are ordered by dependency: Docker fix first (gives ground truth), then security gaps (cannot launch a security product with security gaps), then operational items (documentation, runbooks), then release engineering (CI pipeline, public images).

This is 2 weeks of focused work if one person owns it full-time, or 1 week if two people split the security gaps and the release engineering in parallel.

### Near-term — After v1.0.0 (weeks 3-6)

**Universal installer improvements:** The install script currently handles happy-path environments. After seeing real user installs, add automatic detection and resolution of the most common failure modes: WSL memory insufficient, Docker Desktop not running, port conflicts with existing services, Python version mismatch, disk space insufficient. Every common failure gets an automatic fix attempt and a plain-English message if the fix fails.

**Windows native support improvement:** The current install works on Windows via WSL2. Improve the experience for Windows users with better WSL2 detection, automatic .wslconfig optimization for Docker Desktop, and a Windows-specific quickstart doc.

**macOS ARM support:** Build and test the ARM64 images for Apple Silicon. The buildx multi-platform build in Resolution 7 already produces ARM images but they need to be tested end-to-end on an Apple Silicon Mac.

**Grafana alert rules shipped by default:** Currently Grafana dashboards are pre-built but no alerting rules are configured. Add a provisioned alerting rule set: service down more than 60 seconds, drift score above 0.8 for 5 minutes, heal fix success rate below 85% in 1 hour, Elasticsearch red status, Vault sealed.

**Tryn UI real-time graph updates:** The pipeline dependency graph in the Tryn UI currently requires a manual refresh to show updated component health. Add a WebSocket subscription to the Heal API that pushes graph updates to the UI when a component's health status changes during a healing cycle.

### Medium-term — v1.1.0 (month 2-3)

**Native deployment (no Docker) — systemd path:** Based on the no-Docker architecture document, implement the native systemd deployment as an alternative to Docker Compose. Add `tryn install --native` mode that installs all services as systemd units with dedicated system users, SELinux/AppArmor policies, and Gunicorn on Unix sockets. This opens the platform to organizations that do not run Docker in production.

**Cloud deployment — Kubernetes/Helm path:** Based on the cloud architecture document, complete the Terraform module for AWS EKS, GCP GKE, and Azure AKS. The Helm chart already exists — add the surrounding cloud infrastructure provisioning so `tryn cloud init` provisions a production cluster and `tryn cloud install` deploys the Helm chart. Target: under 40 minutes from zero to a cloud-running Tryn-Observed on any supported cloud provider.

**Cloud IAM agent integration:** Allow AWS Lambda functions, GCP Cloud Run services, and Azure Container Apps to authenticate to Gate using their cloud IAM identity tokens rather than requiring a custom mTLS certificate. Gate calls STS GetCallerIdentity (AWS) or the GCP token info endpoint to verify the identity. This makes Tryn-Observed work natively with existing cloud agent architectures without any custom certificate distribution.

**Cloud event bus publishing:** Publish Gate block events and collusion detections to AWS EventBridge, GCP Pub/Sub, or Azure Event Grid in addition to Redpanda. This allows existing SIEM tools (Splunk, Microsoft Sentinel, CrowdStrike) to receive Tryn-Observed security events without any custom integration.

**MCP server scanning:** The causal fabric architecture identified that 492+ MCP servers have been found exposed without authentication in production. Add a scanner module to Gate that discovers registered MCP servers in the organization and flags those without authentication or encryption. This extends Gate's protection to the MCP protocol layer.

### Long-term — v2.0.0 (month 4-6)

**Shadow agent discovery:** Gate currently only governs agents that have been explicitly registered. Shadow agents — AI agents deployed by teams without going through the registration process — are invisible. Add a network monitoring module that detects outbound LLM API calls from any process in the organization, fingerprints the call patterns to identify agent behavior, and flags unregistered agents to the operator for review.

**Tryn Cloud — managed hosted version:** A hosted version of Tryn-Observed where the platform infrastructure is managed by the Tryn team and organizations connect their agent networks to it. The Apache 2.0 license permits this. Organizations with compliance requirements that prevent SaaS would use the self-hosted open-source version. Organizations that want zero infrastructure responsibility would use Tryn Cloud.

**Multi-region active-active:** Implement the full multi-region architecture described in the cloud architecture document. Gate decisions made in one region replicate to all other regions within seconds. Causal signals propagate globally through the geo-replicated Redpanda fabric. This enables global enterprises to deploy Tryn-Observed across all their cloud regions with a unified view.

**Agent behavioral attestation:** Issue a verifiable credential (W3C Verifiable Credential format) for each agent based on its behavioral history and trust score. Third-party services can verify an agent's attestation before granting it access, without calling Gate directly. This extends the trust model beyond the organization boundary.

---

## 7. Priority Order — Step by Step to Launch

### Week 1 — Ground Truth + Security

**Day 1:** Fix Docker Desktop wedge. Run verify-all-phases.sh. Record actual test output. This is the real starting point.

**Day 2:** Wire mTLS Vault PKI cert-issue flow in vault.py. Test certificate generation for a test agent.

**Day 3:** Add ASGI middleware to Gate FastAPI that validates client certificates. Test with a valid cert, an invalid cert, and no cert.

**Day 4:** Build the auto-suspend Redpanda consumer. Build the Vault AppRole rotation script and scheduler service.

**Day 5:** Build the audit log HMAC: migration, nightly job, verify script. Run the verify script against existing audit log data to confirm it works.

### Week 2 — Release Engineering + Distribution

**Day 6:** Replace dev TLS certs guidance and tooling. Write the cluster-loss runbook section in incident-response.md.

**Day 7-8:** Build the GitHub Actions release pipeline: CI workflow with pytest + pip-audit + trivy + helm lint. Test it on a branch.

**Day 9:** Build the release workflow: buildx multi-platform, Cosign signing, Syft SBOM, Docker Hub and GHCR push. Tag a pre-release v1.0.0-rc1 and verify the full pipeline.

**Day 10:** Run the OTel load test. Configure sampling. Update documentation. Verify everything end-to-end on a clean machine — not the development machine. Fix any install issues discovered on the clean machine.

**Tag v1.0.0.** Publish GitHub release. Tweet the link.

---

## 8. Architecture — What It Will Look Like After All Fixes

### After Resolution 2 — mTLS Enforced

```
Company agent
    │
    │  HTTPS + client certificate (issued by Vault PKI CA, 90-day TTL)
    │  Nginx: ssl_verify_client on
    ▼
Tryn-Gate ASGI middleware
    │  verify cert against Vault PKI CRL
    │  extract agent UUID from cert common name
    ▼
LangGraph identity node
    │  lookup agent in PostgreSQL by UUID from cert
    │  no cert → immediate 403 (before graph enters)
    ▼
[remaining 5 decision stages unchanged]
```

### After Resolution 3 — Auto-Suspend on Collusion

```
Gate collusion detection node
    │  detects cross-agent pattern
    │  publishes to Redpanda tryn.gate.flags
    │
    ├──► Causal fabric → Heal (elevated scrutiny on pipeline components)
    │
    └──► Gate Redpanda consumer (background task)
              │
              ▼
         PostgreSQL: UPDATE agents SET status='suspended'
              │
              ▼
         Tryn UI: WebSocket push → agent cards show suspended badge
              │
              ▼
         Slack notification: "Agents X, Y automatically suspended — collusion detected"
```

### After Resolution 7 — Public Images

```
New user:
    git clone https://github.com/tryn-observed/tryn-observed
    cd tryn-observed
    tryn install
        │
        ├── docker pull ghcr.io/tryn-observed/tryn-gate:1.0.0
        ├── cosign verify ghcr.io/tryn-observed/tryn-gate:1.0.0
        │   └── verification: PASS (signed by github-actions[bot]@tryn-observed/tryn-observed)
        └── all 16 services started
    tryn start
        └── all 16 services healthy → startup summary printed
```

### Full Architecture After All Fixes

```
┌────────────────────────────────────────────────────────────────────────────────┐
│  Tryn-Observed v1.0.0 — Production Architecture                                │
│                                                                                 │
│  Authentication:                                                                │
│    Company agents → mTLS (Vault PKI cert, 90-day TTL)         ← NEW           │
│    Human operators → Keycloak OIDC JWT                         ← unchanged     │
│    Services → Vault AppRole (weekly auto-rotation)             ← NEW           │
│                                                                                 │
│  Decision flow (Gate):                                                          │
│    mTLS cert verify → semantic intent → drift → collusion      ← mTLS NEW     │
│    → auto-suspend on collusion                                  ← NEW           │
│    → OPA policy → risk score → approve/block/escalate          ← unchanged     │
│                                                                                 │
│  Audit integrity:                                                               │
│    gate_audit_log (append-only, no DELETE privilege)           ← unchanged     │
│    gate_audit_log_hmac (daily HMAC digest, Vault-keyed)        ← NEW           │
│    scripts/verify-audit-log.sh (tamper detection)              ← NEW           │
│                                                                                 │
│  Operations:                                                                    │
│    Nightly backup (cron) → local path or S3                    ← unchanged     │
│    Weekly Vault rotation (cron)                                 ← NEW           │
│    Nightly HMAC digest (cron)                                   ← NEW           │
│    Grafana alerts → Slack/email/PagerDuty                      ← unchanged     │
│                                                                                 │
│  Distribution:                                                                  │
│    GitHub Actions CI: pytest + pip-audit + trivy + helm lint   ← NEW           │
│    GitHub Actions release: buildx + cosign + syft + push       ← NEW           │
│    Docker Hub: tryn/tryn-gate:1.0.0 (signed)                   ← NEW           │
│    GHCR: ghcr.io/tryn-observed/tryn-gate:1.0.0 (signed)        ← NEW           │
│    Helm chart: tested in CI, published in GitHub release        ← NEW           │
└────────────────────────────────────────────────────────────────────────────────┘
```

---

## 9. Reliability Architecture

### Backup Strategy

```
Schedule: nightly at 02:00 (configurable in ~/.tryn/config.yml)

Components backed up:
    1. PostgreSQL: pg_dump --format=custom (all 6 tables including audit log)
    2. Redis: BGSAVE → dump.rdb + appendonly.aof copy
    3. Qdrant: snapshot API → 3 collection snapshots
    4. Elasticsearch: snapshot API → local repository → all indices
    5. Config: /etc/tryn/ or ~/.tryn/config.yml

Verification: sha256 checksum on every file → stored in archive manifest
Alert: if backup fails → Slack + email (same channels as security alerts)

Output: ~/tryn-backup-YYYY-MM-DD.tar.gz (or configured S3/GCS path)
Retention: 30 daily backups kept locally, older deleted automatically

Restore: tryn restore /path/to/backup.tar.gz
    → stops all services
    → extracts archive
    → restores each component in reverse-dependency order
    → runs verify-audit-log.sh post-restore
    → starts all services
    → prints health check results
```

### Alerting Rules (Grafana)

```
CRITICAL (page immediately):
    Any service health check failing > 60 seconds
    Vault sealed
    Elasticsearch cluster status red
    Audit log HMAC mismatch detected

HIGH (Slack alert):
    Gate drift score > 0.8 for any agent for > 5 minutes
    Heal fix success rate < 85% in any 1-hour window
    Redpanda consumer lag > 10,000 messages on any topic
    Backup job failed

MEDIUM (Slack notification):
    Any service health check failing > 15 seconds
    LiteLLM response latency p95 > 5 seconds
    PostgreSQL connection count > 80 of configured maximum
    Disk usage > 80% on data volume
```

### Recovery Time Objectives

```
Service crash:           RTO < 30 seconds (systemd/Docker auto-restart)
Docker Desktop wedge:    RTO < 15 minutes (WSL restart + docker desktop start)
Data corruption:         RTO < 30 minutes (tryn restore latest backup)
Full machine loss:       RTO < 45 minutes (provision new machine + tryn restore)
Vault sealed:            RTO < 5 minutes (auto-unseal or manual unseal + auto-recovery)
Redpanda topic loss:     RTO < 10 minutes (recreate topics + agents reconnect)
```

---

## 10. Distribution Architecture

### What a New User Does — After All Fixes

```
Step 1: git clone https://github.com/tryn-observed/tryn-observed
Step 2: tryn install
    → detect OS (Windows/WSL, macOS, Linux)
    → install Docker if missing (apt install / brew / winget)
    → fix vm.max_map_count if needed
    → check all required ports are free
    → pull signed images from GHCR (not build locally)
    → verify Cosign signatures on all images
    → run first-time config wizard (email, LLM provider, Slack webhook)
Step 3: tryn start
    → start services in dependency order (Level 1 → Level 2 → Level 3 → Level 4)
    → health poll each service
    → auto-fix known failures (Elasticsearch map count, Redis auth)
    → print startup summary with all URLs and credentials
Total time: under 10 minutes on a machine with decent internet
```

### Image Trust Chain

```
Source code (GitHub)
    │  git tag v1.0.0
    ▼
GitHub Actions runner
    │  pytest 93 tests pass
    │  pip-audit: 0 critical vulnerabilities
    │  trivy: 0 critical CVEs
    │  helm lint: passes
    ▼
docker buildx
    │  builds linux/amd64 + linux/arm64
    ▼
Docker Hub + GHCR
    │
    ├── cosign sign (Sigstore keyless via OIDC)
    │     └── signature: github-actions@tryn-observed/tryn-observed
    │
    └── syft SBOM attached to image
    │
    ▼
New user: docker pull tryn/tryn-gate:1.0.0
    │  cosign verify tryn/tryn-gate:1.0.0
    │  → VERIFIED: signed by actions workflow at tryn-observed/tryn-observed
    ▼
tryn install pulls verified image → runs in Docker Compose
```

### Supported Deployment Paths After v1.0.0

```
Path 1 — Docker Compose (current, all users)
    Platforms: Windows/WSL2, macOS, Linux
    Command: git clone → tryn install → tryn start
    Time: under 10 minutes

Path 2 — Kubernetes/Helm (v1.1.0, production teams)
    Platforms: EKS, GKE, AKS, any CNCF-conformant cluster
    Command: terraform apply → tryn cloud install
    Time: under 40 minutes

Path 3 — Native/systemd (v1.1.0, no-Docker environments)
    Platforms: RHEL 8/9, Ubuntu 22.04/24.04, Debian 12
    Command: tryn install --native
    Time: under 20 minutes

Path 4 — Air-gapped (already supported, improves with v1.0.0)
    Platforms: any of the above without internet
    Command: tryn prepare-offline → transfer bundle → tryn install --offline-bundle
    Time: under 15 minutes (after bundle transfer)
```

---

## 11. Security Architecture — Before vs After

### Before (Current State)

```
Agent authentication:    Bearer token + IP allowlist          WEAK
Audit log integrity:     Append-only permissions only         PARTIAL
Secret rotation:         Manual procedure in docs             MANUAL
Collusion response:      Detection only, no auto-action       INCOMPLETE
TLS certificates:        Dev placeholders                     INSECURE FOR PROD
Image trust:             No signed public images              NONE
```

### After (All Resolutions Applied)

```
Agent authentication:    mTLS via Vault PKI (90-day cert TTL) STRONG
Audit log integrity:     Append-only + daily HMAC digest       STRONG
Secret rotation:         Automated weekly via cron             AUTOMATED
Collusion response:      Detect → auto-suspend → notify       COMPLETE
TLS certificates:        Real CA certs (user-provided/generated) USER-CONFIGURED
Image trust:             Cosign signed + Sigstore attested     VERIFIABLE

Defense-in-depth layers:
    1. Network: UFW/firewalld blocks all ports except 443/80
    2. TLS: mTLS 1.3 between agents and Gate; TLS everywhere else
    3. Identity: SPIFFE SVIDs for all services; Vault AppRole for secrets
    4. Authorization: OPA Rego policies; Keycloak RBAC for UI
    5. Audit: Immutable PostgreSQL log + HMAC tamper detection + OTel traces
    6. Runtime: AppArmor/SELinux profiles (native mode); Falco (Kubernetes mode)
    7. Rotation: Vault secret-id weekly; TLS certs 90-day; API keys on demand
```

---

## 12. Definition of Done — OSS Production Launch

The project is ready for public OSS launch when every item in this checklist passes.

### Verification Checklist

**Code and tests:**
- verify-all-phases.sh returns exit code 0 on a machine that is not the development machine
- All 93 unit tests pass with no skips other than Redpanda-unreachable skips
- All 5 E2E test files produce green results against a running stack
- Bash CLI E2E test completes successfully

**Security gaps:**
- mTLS is enforced: a request without a valid client certificate returns 403 before entering Gate
- Auto-suspend works: triggering a collusion scenario causes the involved agents to be suspended in PostgreSQL within 10 seconds
- Vault rotation runs: the rotate-vault-secrets.sh script executes successfully and all services recover
- HMAC works: scripts/verify-audit-log.sh exits 0 on clean data and exits 1 on tampered data

**Operational:**
- tryn backup runs successfully and the output archive contains all expected components
- tryn restore successfully restores all data from the backup archive
- Grafana alerting rules are provisioned and a test alert fires correctly
- docs/incident-response.md contains the cluster-loss recovery procedure
- The cluster-loss procedure has been tested end-to-end on a clean machine

**Distribution:**
- GitHub Actions release workflow runs successfully on tag v1.0.0-rc1
- Docker images are published at tryn/tryn-gate:1.0.0 and tryn/tryn-heal:1.0.0
- cosign verify succeeds on all published images
- helm lint passes on the current Helm chart
- A user on a clean Ubuntu 22.04 machine with no prior setup can complete: git clone → tryn install → tryn start and reach all UI URLs within 10 minutes

**Documentation:**
- All 9 existing docs are accurate and reflect the current implementation
- docs/security.md references scripts/verify-audit-log.sh and the script exists
- docs/quickstart.md includes the production TLS certificate replacement step
- README.md contains the three-command quickstart and links to all docs

**When all items above are checked: tag v1.0.0, publish GitHub release, post to Hacker News and relevant communities.**

---

*Tryn-Observed — Apache 2.0 — github.com/tryn-observed/tryn-observed*
*Document maintained in docs/status-and-roadmap.md*
