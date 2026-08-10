# Wiring a data pipeline into Tryn-Heal

Tryn-Heal is the self-healing agent for data pipelines. When a
component in your ETL / streaming / batch job fails, the failure event
goes to Heal's webhook. Heal's 8-stage LangGraph isolates the failed
component, runs root-cause analysis against Elasticsearch, picks a
fix from the Qdrant fix-memory, simulates the fix against a NetworkX
shadow graph, applies it, drains the queue, verifies, and writes the
fix into memory.

This doc shows how to wire your pipeline so failures flow into Heal
automatically.

---

## 1. The webhook

Heal exposes one POST endpoint:

```
POST /heal/failures
```

The body is a JSON `FailureEvent`:

```json
{
  "component_id": "data-transformer-v2",
  "pipeline_id": "main-etl",
  "error_class": "config_drift",
  "error_message": "Output schema mismatch: missing field normalized_event",
  "timestamp": "2026-08-07T10:00:00Z",
  "metadata": {
    "log_excerpt": "Exception in transform(): 'normalized_event' is required",
    "previous_runs": 14,
    "consecutive_failures": 3
  }
}
```

Required fields: `component_id`, `pipeline_id`, `error_message`,
`error_class`. `timestamp` defaults to server time. `metadata` is a
free-form object Heal indexes into Elasticsearch for RCA.

The response:

```json
{
  "healing_id": "abc-123-...",
  "component_id": "data-transformer-v2"
}
```

---

## 2. Authentication

The webhook is authenticated by an `X-Tryn-Secret` header. Set the
secret in `.env` (the same secret is also used by Gate for outbound
notifications):

```bash
TRYN_WEBHOOK_SECRET=replace-me-with-something-secret
```

The header is verified inside Heal's `failures` router. Requests
without the header return 401. **This header is the only auth on the
webhook** — Heal is designed to be called by trusted pipeline
infrastructure, not end users.

---

## 3. Choosing an `error_class`

`error_class` is Heal's RCA category. The fix-memory search uses it
as a signal; the LLM RCA prompt also asks the model to confirm or
re-classify it. Pick the closest of:

| error_class            | Meaning                                                |
|------------------------|--------------------------------------------------------|
| `config_drift`         | Component config changed (schema, env, secrets)        |
| `transient_failure`    | Timeout / 5xx / network blip — usually retried         |
| `dependency_failure`   | Upstream/downstream component is down                  |
| `data_anomaly`         | Data shape / volume / null-rate changed                 |
| `permission_denied`    | Auth or IAM role expired                               |
| `resource_exhausted`   | Disk / memory / quota full                              |
| `unknown`              | Catch-all for unclassified errors                       |

The exact class matters less than being consistent — the more
failures you classify the same way, the better Heal's fix-memory
retrieval works over time.

---

## 4. Component registration

Heal needs to know your components' input/output schemas so it can
build the dependency graph and simulate fixes against it. Register
each component once at deploy time:

```bash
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
```

You can also let Heal discover components by watching OTel spans for
the `tryn.data_flow.source` / `tryn.data_flow.target` attributes (see
[§6.3 of the master spec](../tryn-observed-master-doc.md)). The
observer builds the graph automatically; explicit registration is the
fallback.

---

## 5. Polling for status

Heal runs the healing cycle in the background and returns a
`healing_id` immediately. Poll for status:

```bash
curl http://localhost:8001/heal/status/<healing_id>
```

The status response includes the current stage, decision, RCA
summary, and elapsed time. The possible stages are:

| stage            | meaning                                              |
|------------------|------------------------------------------------------|
| `received`       | Event accepted, healing hasn't started yet           |
| `isolated`       | Component pulled out of the rotation                 |
| `graph_queried`  | Blast radius computed                                |
| `rca_complete`   | Root cause analysis finished                          |
| `fix_selected`   | Fix candidate chosen (memory hit or LLM-suggested)   |
| `simulated`      | Shadow simulation passed                              |
| `applying`       | Fix being applied                                    |
| `draining`       | Queue being drained                                  |
| `verifying`      | Component health probes running                      |
| `completed`      | Cycle succeeded                                       |
| `failed`         | Cycle failed (rolled back)                           |

---

## 6. Querying the dependency graph

The full graph:

```bash
curl http://localhost:8001/heal/graph
```

A single component's view (predecessors, successors, blast radius):

```bash
curl http://localhost:8001/heal/graph/data-transformer-v2
```

The blast radius is computed as every node within
`BLAST_RADIUS_MAX_HOPS` (default 3) edges of the failed component —
the components that might have been impacted and that Heal needs to
re-verify after the fix.

---

## 7. Fix memory

When Heal completes a cycle, the fix is written to Qdrant's
`fix_memory` collection. The next time the same kind of failure
happens, Heal retrieves the fix instead of running LLM RCA again.

Search the fix memory:

```bash
curl -X POST http://localhost:8001/heal/memory/search \
  -H 'Content-Type: application/json' \
  -d '{"signature": "config_drift_transformer_schema_missing_field"}'
```

Each hit includes the original component, the fix action, and a
similarity score. Heal takes the highest-similarity hit that exceeds
the threshold (default 0.85) and uses it directly; below the
threshold, it falls through to LLM RCA.

---

## 8. Integrations

### Airflow

Drop a PythonOperator that POSTs the failure event:

```python
def on_failure(context):
    import json, requests
    requests.post(
        "http://tryn-heal:8001/heal/failures",
        headers={"X-Tryn-Secret": os.environ["TRYN_WEBHOOK_SECRET"]},
        json={
            "component_id": context["task_instance"].task_id,
            "pipeline_id": context["dag"].dag_id,
            "error_class": "config_drift",
            "error_message": str(context["exception"]),
            "timestamp": context["ts"],
            "metadata": {"log_url": context["task_instance"].log_url},
        },
        timeout=5,
    )
```

### Dagster

Use an `failure_hook` on the asset / op.

### dbt

Use the `on-run-end` hook to POST failures of model runs.

### Custom pipelines

Any HTTP client works. The endpoint is small and forgiving — if Heal
is briefly down, your pipeline should buffer the event and retry.

---

## 9. Rate limiting and idempotency

The webhook is rate-limited per source IP (Phase 8 default: 600 / min,
configurable). Heal also dedupes events with the same
`component_id + error_message + timestamp` tuple within a 60-second
window — duplicate alarms from the same failure should not each kick
off a separate cycle.

---

## 10. Verifying it works

End-to-end test (from [docs/quickstart.md](quickstart.md)):

```bash
# Send a failure event
HEAL=$(curl -s -X POST http://localhost:8001/heal/failures \
  -H "X-Tryn-Secret: $TRYN_WEBHOOK_SECRET" \
  -H 'Content-Type: application/json' \
  -d '{
    "component_id": "data-transformer-v2",
    "pipeline_id": "main-etl",
    "error_class": "config_drift",
    "error_message": "Output schema mismatch: missing field normalized_event",
    "timestamp": "2026-08-07T10:00:00Z"
  }')
HEALING_ID=$(echo "$HEAL" | python -c 'import json,sys; print(json.load(sys.stdin)["healing_id"])')

# Poll until completion
for i in {1..30}; do
  STATUS=$(curl -s http://localhost:8001/heal/status/$HEALING_ID | python -c 'import json,sys; print(json.load(sys.stdin)["stage"])')
  echo "Stage: $STATUS"
  if [ "$STATUS" = "completed" ]; then break; fi
  sleep 2
done
```

If the cycle reaches `completed`, the integration is wired correctly.
