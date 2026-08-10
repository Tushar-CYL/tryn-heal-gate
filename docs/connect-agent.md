# Connecting an AI agent to Tryn-Gate

Tryn-Gate is the access firewall for AI agents. Before an agent can
read or write data on behalf of a user, it has to be registered, get a
purpose embedding, and pass every decision through the Gate's graph
(identity → semantic → drift → collusion → OPA → LiteLLM → risk
score → approve / block / escalate).

This doc walks through wiring a real agent to Gate in 4 steps.

---

## 1. What "an agent" means to Gate

Gate does not host your agent. Gate sits **in front of** every resource
your agent wants to touch. Your agent's code calls Gate's
`POST /gate/request` for every action; Gate returns `approve`, `block`,
or `escalate`. If `approve`, your agent proceeds; if `block`, you should
log the denial and stop; if `escalate`, your agent pauses while a human
approves (or rejects) the request.

This pattern is called the **sidecar firewall**: Gate is a sidecar your
agent makes every call through. It's the same pattern as a database
connection pool or an API gateway — except Gate also evaluates the
*meaning* of the request, not just the resource.

---

## 2. Step 1 — register the agent

Each agent you onboard needs a registration record. The registration
captures the agent's **purpose** (in natural language), the resources
it's allowed to access, and a contact email for the owner.

```bash
curl -X POST http://localhost:8000/gate/agents/register \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "customer-support-agent",
    "purpose_text": "Answer customer queries about orders and shipping status. Never read financial records, PII, or anything outside the orders/shipping scope.",
    "allowed_resources": ["orders", "shipping"],
    "owner_email": "support-team@your-company.com"
  }'
```

The response contains IDs you should persist on the agent's side, plus
an mTLS client certificate issued by Tryn's internal Vault PKI:

```json
{
  "agent_id": "550e8400-e29b-41d4-a716-446655440000",
  "purpose_vector_id": "purpose::550e8400-e29b-41d4-a716-446655440000",
  "client_certificate": "-----BEGIN CERTIFICATE-----\nMII...\n-----END CERTIFICATE-----",
  "client_private_key": "-----BEGIN EC PRIVATE KEY-----\n...\n-----END EC PRIVATE KEY-----",
  "issuing_ca": "-----BEGIN CERTIFICATE-----\nMII...\n-----END CERTIFICATE-----",
  "cert_serial": "1a:2b:3c:...",
  "cert_ttl": "720h"
}
```

**Save the three PEM blobs to disk on the agent's side.** They are the
agent's identity at the network layer — Gate's MTLSMiddleware rejects
any request to `/api/gate/request` that does not present a client cert
signed by `issuing_ca`. The dev experience (when you don't have a real
Vault PKI yet) is to use the pre-generated
`infra/configs/nginx/certs/agent.crt` + `agent.key` pair produced by
`scripts/generate-certs.sh --self-signed`.

Gate embeds the `purpose_text` into a 1024-dim vector and stores it in
Qdrant. The vector is what later gets compared against each request's
intent to decide whether the request matches the agent's purpose.

---

## 2.5. Step 1b — present the client cert on every request

When `TRYN_REQUIRE_MTLS=true` (the production default), Gate's
MTLSMiddleware requires the agent to present the issued client cert on
every call. Without the cert, the response is HTTP 403 with a
`missing_client_certificate` reason:

```bash
# Without a cert → 403
curl -ks -o /dev/null -w "%{http_code}\n" \
  -X POST https://localhost:443/api/gate/request \
  -H 'Content-Type: application/json' \
  -d '{"resource":"orders","action":"read","request_text":"fetch order status for #12345"}'
# expect: 403

# With the cert issued at registration → JSON decision
curl -ks \
  --cert /etc/tryn/agent.crt \
  --key  /etc/tryn/agent.key \
  --cacert /etc/tryn/ca.crt \
  -X POST https://localhost:443/api/gate/request \
  -H 'Content-Type: application/json' \
  -d '{"resource":"orders","action":"read","request_text":"fetch order status for #12345"}'
# expect: {"decision":"approve", ...} or {"decision":"block", ...}
```

For local development where `TRYN_REQUIRE_MTLS=false` (the default in
`infra/docker-compose.yml`), the cert is optional — Gate still resolves
the agent by `agent_id`. Production deployments **must** flip
`TRYN_REQUIRE_MTLS=true` and use the overlay:

```bash
bash scripts/generate-certs.sh --self-signed tryn.local
docker compose -f infra/docker-compose.yml -f infra/docker-compose.mtls.yml up -d nginx tryn-gate
```

---

## 3. Step 2 — call Gate from your agent

Every time your agent wants to do something, it calls
`POST /gate/request`:

```bash
curl -X POST http://localhost:8000/gate/request \
  -H 'Content-Type: application/json' \
  -d '{
    "agent_id": "550e8400-e29b-41d4-a716-446655440000",
    "resource": "orders",
    "action": "read",
    "request_text": "fetch order status for customer query #12345"
  }'
```

Gate's response includes the decision and the reasons behind it:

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

The risk score is on `[0, 1]`. Below `LOW_THRESHOLD` (default 0.35) →
approve; above `HIGH_THRESHOLD` (default 0.65) → block; in between →
escalate.

Your agent should:

1. Honour the decision (`approve` → proceed; `block` → refuse the
   user; `escalate` → wait for human).
2. Persist the `request_id` so the audit log can be cross-referenced.
3. Surface `reasons` to a developer-facing log (not the end user) so
   operators can debug policy outcomes later.

---

## 4. Step 3 — handle escalations

When the decision is `escalate`, Gate publishes an `escalation` event.
The simplest way to handle this is the `POST /gate/approve/{request_id}`
and `POST /gate/reject/{request_id}` endpoints, which a human reviewer
hits from your internal console:

```bash
# Reviewer approves the request — the original caller gets a 200 with
# `decision: "approve"` on the next poll.
curl -X POST http://localhost:8000/gate/approve/abc-123-... \
  -H 'Content-Type: application/json' \
  -d '{"reviewer": "alice@your-company.com", "reason": "OK, customer support ticket"}'
```

You can also wire the escalate flow into Slack by setting
`SLACK_WEBHOOK_URL` in `.env`. Gate posts a Slack message with
**Approve** and **Reject** buttons; the click goes back to the same
endpoints.

---

## 5. What Gate looks at

Gate's LangGraph runs six nodes in order on every request:

1. **Identity** — verifies the agent exists and is not suspended
   (Phase 9 will also verify an mTLS client cert).
2. **Semantic** — embeds the `request_text` and computes cosine
   similarity with the agent's stored purpose vector. A high
   similarity → no flag. A low similarity → flag.
3. **Drift** — checks the running EMA of recent request embeddings
   against the agent's purpose. A request that's far from the EMA →
   flag (catches gradual prompt-injection drift).
4. **Collusion** — looks at Redis for other agents that read related
   resources inside the collusion window (default 10 minutes). If
   another agent is reading data that, combined with this one, would
   leak PII → flag.
5. **OPA** — evaluates `infra/configs/opa/policies/gate.rego` with
   the agent, resource, and action as inputs. Returns `allow`,
   `deny`, or `escalate`.
6. **LiteLLM** — only called when the previous signals leave the
   decision ambiguous. Sends the (request, agent purpose) tuple to
   the LLM and asks for an independent risk assessment.

The risk score combines the flags into a single number; thresholds map
to approve/block/escalate. See [docs/api-reference.md](api-reference.md)
for the exact formula and weights.

---

## 6. Registering many agents

A real deployment has dozens or hundreds of agents. The CLI script
in `scripts/register-agent.sh` (or `tryn agents register` in future
releases) wraps the curl above. For bulk registration, write a small
script that loops over your agent registry CSV and posts each row.

---

## 7. What to do when something blocks

When an agent's request is blocked, the agent's user-facing experience
should:

1. Show the end user a polite refusal. Do **not** expose `reasons` or
   `risk_score` to the end user — those are operator-facing.
2. Log the `request_id` and decision. Your agent code should keep
   enough context to debug "why did my agent get blocked yesterday?"
3. If the block was unexpected, the agent owner can look at the
   audit log row via `GET /gate/decisions?agent_id=<uuid>` and see
   exactly which signal fired (semantic, drift, collusion, OPA,
   LiteLLM).

If a legitimate request keeps getting blocked, the agent's
`purpose_text` is probably too narrow. Edit it via
`PUT /gate/agents/{id}/purpose` (coming in Phase 9.2) to widen the
scope.

---

## 8. Production checklist

Before connecting real production agents:

- [ ] Change every default password in `.env`.
- [ ] Switch Elasticsearch, Kibana, Grafana to production TLS
      certs (see [docs/secrets-rotation.md](secrets-rotation.md#tls-cert-rotation)).
- [ ] Rotate the Vault root token; create AppRoles for each agent.
- [ ] Configure the Slack webhook URL for escalations.
- [ ] Configure the LiteLLM API key for your chosen provider.
- [ ] Run [docs/security.md](security.md) checklist end to end.

After all of that, the `tryn status` table should still show all
services healthy and the quickstart smoke tests should pass.
