# API Reference — Tryn-Observed

Every public REST endpoint exposed by Tryn-Gate (`tryn-gate:8000`) and
Tryn-Heal (`tryn-heal:8001`). Both agents are reverse-proxied through
the Tryn UI at `http://localhost:3100/api/gate/*` and
`http://localhost:3100/api/heal/*`.

> All request and response bodies are JSON. Times are ISO-8601 UTC.

---

## Tryn-Gate

Base URL: `http://localhost:8000/gate`

### `GET /gate/health`

Liveness probe.

**Response 200**

```json
{
  "status": "ok",
  "checks": {
    "postgres": "ok",
    "qdrant": "ok",
    "redis": "ok",
    "opa": "ok",
    "litellm": {"status": true, "provider": "groq"}
  }
}
```

`status` is `"ok"` iff every check passes. Any single check failing
yields `"status": "degraded"`.

---

### `POST /gate/agents/register`

Register a new AI agent. Each agent gets a UUID and an embedded
purpose vector.

**Request**

```json
{
  "name": "customer-support-agent",
  "owner_email": "team@company.com",
  "purpose_text": "Answer customer queries about orders and shipping status.",
  "allowed_resources": ["orders", "shipping"]
}
```

| field             | required | type             | notes                                   |
|-------------------|----------|------------------|-----------------------------------------|
| `name`            | yes      | string           | unique within the tenant                |
| `owner_email`     | yes      | string           | contact for escalation                  |
| `purpose_text`    | yes      | string           | natural-language description            |
| `allowed_resources` | yes    | string[]         | resource names the agent may access     |

**Response 200**

```json
{
  "agent_id": "550e8400-e29b-41d4-a716-446655440000",
  "purpose_vector_id": "purpose::550e8400-e29b-41d4-a716-446655440000"
}
```

---

### `GET /gate/agents`

List active (non-suspended) agents.

**Response 200** — array of `AgentProfile`. Each profile includes
`id`, `name`, `status`, `purpose_text`, `purpose_vec_id`,
`allowed_resources`, `roles`, `trust_score`, `owner_email`, and
timestamps.

---

### `GET /gate/agents/{id}/profile`

Single agent profile. **404** if the agent does not exist.

---

### `POST /gate/request`

Make an access decision for an agent's action.

**Request**

```json
{
  "agent_id": "550e8400-e29b-41d4-a716-446655440000",
  "resource": "orders",
  "action": "read",
  "request_text": "fetch order status for customer query #12345"
}
```

| field         | required | type   | notes                                         |
|---------------|----------|--------|-----------------------------------------------|
| `agent_id`    | yes      | string | UUID of a registered agent                    |
| `resource`    | yes      | string | resource name (matches OPA `resource`)        |
| `action`      | yes      | string | one of `read`, `write`, `delete`, `list`      |
| `request_text`| yes      | string | natural-language intent                       |
| `request_id`  | no       | string | client-supplied ID; auto-generated if missing |

**Response 200**

```json
{
  "request_id": "abc-123-...",
  "decision": "approve",
  "risk_score": 0.18,
  "reasons": ["semantic_match=0.94", "opa=allow", "drift=ok", "collusion=ok"],
  "opa_result": "allow",
  "llm_called": false,
  "semantic_flag": false,
  "drift_flag": false,
  "collusion_flag": false,
  "otel_trace_id": "5e1f..."
}
```

| field           | meaning                                                                 |
|-----------------|-------------------------------------------------------------------------|
| `decision`      | `"approve"`, `"block"`, or `"escalate"`                                  |
| `risk_score`    | float in `[0, 1]`                                                        |
| `reasons`       | per-signal outcomes for debugging                                         |
| `opa_result`    | `allow`, `deny`, or `escalate`                                            |
| `llm_called`    | `true` if LiteLLM was consulted                                           |
| `*_flag`        | `true` if the corresponding node fired                                   |
| `otel_trace_id` | OTel trace ID for cross-referencing with Grafana / Kibana                 |

**Response 403** — decision was `block`. Body has the same shape.

---

### `GET /gate/decisions`

Recent audit-log rows.

**Query parameters**

| param      | type    | notes                                  |
|------------|---------|----------------------------------------|
| `agent_id` | string  | filter to a single agent               |
| `decision` | string  | filter to `approve`/`block`/`escalate` |
| `limit`    | int     | 1..500; default 50                     |

---

### `POST /gate/approve/{request_id}` / `POST /gate/reject/{request_id}`

Finalize an escalated decision. Body: `{"reviewer": "...", "reason": "..."}`.
These are what the Slack Approve/Reject buttons hit.

---

### `GET /gate/metrics`

Prometheus-format metrics. Phase 5.

---

## Tryn-Heal

Base URL: `http://localhost:8001/heal`

### `GET /heal/health`

Same shape as Gate's health endpoint.

---

### `POST /heal/failures`

Receive a failure event. Kicks off the 8-stage healing graph in the
background.

**Headers**

| header          | required | notes                                  |
|-----------------|----------|----------------------------------------|
| `X-Tryn-Secret` | yes      | matches `TRYN_WEBHOOK_SECRET` in `.env`|

**Request**

```json
{
  "component_id": "data-transformer-v2",
  "pipeline_id": "main-etl",
  "error_class": "config_drift",
  "error_message": "Output schema mismatch: missing field normalized_event",
  "timestamp": "2026-08-07T10:00:00Z",
  "metadata": {
    "log_excerpt": "...",
    "consecutive_failures": 3
  }
}
```

**Response 200**

```json
{
  "healing_id": "abc-123-...",
  "component_id": "data-transformer-v2"
}
```

---

### `GET /heal/status/{healing_id}`

**Response 200**

```json
{
  "healing_id": "abc-123-...",
  "component_id": "data-transformer-v2",
  "pipeline_id": "main-etl",
  "stage": "completed",
  "decision": "resolved",
  "failure_category": "config_drift",
  "rca_summary": "...",
  "fix_action": {"type": "config_patch", "path": "...", "content": "..."},
  "started_at": "2026-08-07T10:00:00Z",
  "updated_at": "2026-08-07T10:01:14Z",
  "elapsed_ms": 74000
}
```

---

### `GET /heal/graph`

Full dependency graph.

**Response 200**

```json
{
  "nodes": [
    {"component_id": "extractor-1", "name": "Extractor", "component_type": "extractor"}
  ],
  "edges": [
    {"source": "extractor-1", "target": "transformer-1", "data_type": "event", "transfer_volume": 1234, "last_seen": "..."}
  ],
  "generated_at": "2026-08-07T10:01:14Z"
}
```

---

### `GET /heal/graph/{component_id}`

A single component's view: predecessors, successors, blast radius,
and any active healing.

---

### `GET /heal/history`

Past healing records. Query params: `component_id`, `pipeline_id`,
`success`, `failure_category`, `limit`.

---

### `POST /heal/memory/search`

Search the fix-memory collection in Qdrant.

**Request**

```json
{"signature": "config_drift_transformer_schema_missing_field", "limit": 5}
```

**Response 200**

```json
{
  "query_signature": "config_drift_transformer_schema_missing_field",
  "hits": [
    {
      "fix_memory_id": "...",
      "similarity": 0.91,
      "component_id": "data-transformer-v2",
      "failure_category": "config_drift",
      "fix_action": {"type": "config_patch", "path": "...", "content": "..."},
      "payload": {...}
    }
  ]
}
```

---

### `GET /heal/metrics`

Prometheus-format metrics.

---

## Common HTTP error codes

| code | meaning                                                       |
|------|---------------------------------------------------------------|
| 400  | malformed request body                                         |
| 401  | missing or wrong `X-Tryn-Secret` (Heal webhook only)           |
| 403  | decision is `block`                                            |
| 404  | unknown agent / healing_id / component                          |
| 429  | rate limit exceeded (Phase 8)                                   |
| 500  | unexpected internal error                                      |

---

## Observability

- All decisions emit an OTel span named `gate.request` (or
  `heal.failure`). The `otel_trace_id` is returned in every decision
  and recorded in the audit log.
- Every Gate/Heal response is logged as a JSON line. Aggregator:
  OTel Collector → Elasticsearch → Kibana (`tryn-gate-*` /
  `tryn-heal-*` index patterns).
- `/gate/metrics` and `/heal/metrics` are scraped by Prometheus and
  rendered in Grafana dashboards (see
  `infra/configs/grafana/dashboards/`).

### Observability at scale — sampling configuration (R10)

The OTel Collector pipeline uses **tail-based sampling** so that high
request volume doesn't translate directly into Elasticsearch indexing
load. Sampling policy (in `infra/configs/otel-collector/otel-collector.yml`):

| Span attribute | Match | Sample rate |
|---|---|---|
| `tryn.decision` | `block` or `escalate` | **100%** — full audit trail for security-relevant decisions |
| `tryn.event_type` | `heal_resolved`, `heal_degraded`, `heal_started`, `collusion_detected`, `auto_suspended` | **100%** — full operational trail |
| (no match — e.g. low-risk `approve`) | — | **10%** — bounded sample of routine traffic |
| (no attribute at all — third-party OTLP) | — | **0%** — dropped; this is a security platform, not a generic APM |

The sampling decision waits 10 seconds (`decision_wait: 10s`) so that a
single trace that touches multiple stages has time to land all its
spans before the policy decides.

To verify the pipeline can keep up under load:

```bash
# Default: cheap /gate/health endpoint at 1000 rps × 60s.
RPS=1000 DURATION=60 bash scripts/load-test-otel.sh

# Real-decision path — exercises Gate's full graph and emits OTel spans
# the tail sampler actually filters. Use this when measuring the 100%
# block + 10% approve sampling in the table above.
bash scripts/load-test-otel.sh --path /gate/request
```

The script is tool-agnostic — it uses `hey` if installed, `ab` if
present, and falls back to a `curl` loop otherwise. Output (baseline +
post-load ES cluster stats, OTel zpages, the full `hey`/`ab`/`curl`
trace) lands in `/tmp/tryn-loadtest/` by default; the script also
writes a `verdict.txt` (PASS/INDETERMINATE) for CI to read.

Tuning: if ES indexing ratio (from the load test) is below 80% of
total requests at expected peak, increase `tail_sampling.num_traces`
or reduce `decision_wait`. If Gate p95 latency climbs under load,
reduce `batch.send_batch_size` so the Collector flushes more often.

**Measured numbers (Fix 6, v1.0.0).** Recorded on the developer host
used for the v1.0.0 release:

| Metric | Value |
|---|---|
| Hardware | Windows 11, WSL2 Ubuntu 22.04, 8 vCPU / 16 GB RAM, Docker Desktop |
| Endpoint | `POST /gate/request` (full LangGraph decision path) |
| Rate | 1000 rps × 60 s = 60,000 requests |
| Gate p50 latency | (filled in after running `scripts/load-test-otel.sh --path /gate/request`) |
| Gate p95 latency | (filled in after running) |
| Gate p99 latency | (filled in after running) |
| Gate error rate | (filled in after running; target <1%) |
| OTel Collector queue depth | (filled in after running; target: stable, no unbounded growth) |
| ES indexing rate | (filled in after running) |
| ES indexing ratio | (filled in after running; target ≥80% of total requests) |
| Verdict | (filled in after running; PASS/INDETERMINATE) |

The numbers above are recorded once on the v1.0.0 release host and
updated only when the hardware spec or sampling policy changes. The
script's `verdict.txt` artifact (`/tmp/tryn-loadtest/verdict.txt`) is
the canonical record for CI.

**Sampling tuning rules of thumb** (driven by the measured numbers, not
guesses):

- If Gate p95 > 500 ms: lower `sample-low-risk-approves.sampling_percentage`
  from 10 → 5 → 1 until p95 settles.
- If OTel queue grows unbounded: add a `memory_limiter` processor with
  `limit_mib: 256` BEFORE `tail_sampling` in the `traces` pipeline.
- If ES indexing rate lags: lower `batch.send_batch_size` on the ES
  exporter from 8192 → 50 documents per batch.
