# Tryn-Observed — Quickstart

Get the full Tryn-Observed platform running in under 10 minutes.

---

## 1. Prerequisites

You need:

- **Docker 26.x** with **Compose v2.27.x**
- **4 CPU cores, 8 GB RAM, 20 GB disk** (recommended: 8 cores, 16 GB, 50 GB)
- Linux, macOS, or Windows 11 with Docker Desktop (WSL2 backend)

Verify your setup:

```bash
docker --version
docker compose version
```

If you're on Windows, see [docs/windows.md](windows.md) for Docker Desktop
setup and Git Bash quirks.

---

## 2. Clone and configure

```bash
git clone https://github.com/tryn-observed/tryn-observed
cd tryn-observed
cp .env.example .env
```

Edit `.env` only if you want to override the default dev credentials.
Everything works out of the box without changes.

---

## 2.5 Production TLS certificates (REQUIRED before exposing the stack)

The repo ships **dev placeholder** TLS certificates at
`infra/configs/elasticsearch/certs/` so the platform can come up locally
with HTTPS without any setup. These certificates are **self-signed
placeholders** and must be replaced before exposing Tryn-Observed to
any network.

Generate or install real certificates:

```bash
# Option A — self-signed CA, suitable for internal/air-gapped networks.
bash scripts/generate-certs.sh --self-signed tryn.internal

# Option B — Let's Encrypt (requires port 80 reachable from internet).
bash scripts/generate-certs.sh --letsencrypt tryn.example.com admin@example.com

# Option C — copy from an internal CA-provided directory.
bash scripts/generate-certs.sh --from-ca /etc/ssl/my-ca/
```

After cert generation, restart the affected containers:

```bash
docker compose -f infra/docker-compose.yml restart tryn-elasticsearch tryn-kibana tryn-grafana
```

`tryn start` prints a loud warning if it detects the dev placeholders
are still in place. The warning does not block startup when the host
is loopback-only — local development is fine — but the warning is
impossible to miss.

> ⚠️ **Refuses to start on network-exposed hosts.** `tryn start` aborts
> with a red error if the host has a non-loopback network interface AND
> the shipped-in-repo dev certs are still in place. This is intentional:
> it prevents accidentally exposing self-signed placeholder certs to a
> corporate LAN or the internet. Generate real certs first, then
> `tryn start` again.

---

## 3. One-shot install

The installer brings up the stack, initializes every backing service
(Qdrant collections, Redpanda topics, Elasticsearch index templates,
Keycloak realm, Vault AppRole), and runs the unit tests.

```bash
bash scripts/install.sh
```

If you'd rather install just the CLI and bring the stack up yourself:

```bash
bash scripts/install.sh --cli        # install the `tryn` command only
tryn install                         # fetch images + write .env
tryn start                           # docker compose up + wait for healthy
```

---

## 4. Confirm everything is running

```bash
tryn status
```

You should see every container in `healthy` (or `running` for the
scratch-based services like `opa` and `otel-collector`) and all three
HTTP endpoints (`/gate/health`, `/heal/health`, `/`) returning 200.

---

## 5. Open the UI

Visit **[http://localhost:3100](http://localhost:3100)** — the React
control plane that lists registered agents, surfaces escalations,
visualises the live dependency graph, and links into Grafana + Kibana.

Default dev credentials:

| Service     | URL                    | User    | Password                |
|-------------|------------------------|---------|-------------------------|
| UI / Tryn   | http://localhost:3100  | —       | (via Keycloak)          |
| Grafana     | http://localhost:3000  | admin   | admin                   |
| Kibana      | http://localhost:5601  | —       | (no auth in dev)        |
| Keycloak    | http://localhost:8080  | admin   | admin                   |
| Vault (dev) | http://localhost:8200  | —       | `tryn-dev-root-token`   |

For production, see [docs/security.md](security.md) and
[docs/secrets-rotation.md](secrets-rotation.md).

---

## 6. Smoke test the agents

Register an agent and send a request through Gate:

```bash
# Register an agent
curl -X POST http://localhost:8000/gate/agents/register \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "customer-support-agent",
    "purpose_text": "Answer customer queries about orders and shipping status",
    "allowed_resources": ["orders", "shipping"],
    "owner_email": "team@company.com"
  }'
# -> {"agent_id": "<uuid>", "purpose_vector_id": "purpose::<uuid>"}

# Send a request — purpose-matching "read orders" should approve.
curl -X POST http://localhost:8000/gate/request \
  -H 'Content-Type: application/json' \
  -d '{
    "agent_id": "<returned_agent_id>",
    "resource": "orders",
    "action": "read",
    "request_text": "fetch order status for customer query"
  }'
# -> {"decision": "approve", ...}

# Send a request that doesn't match the purpose — should block.
curl -X POST http://localhost:8000/gate/request \
  -H 'Content-Type: application/json' \
  -d '{
    "agent_id": "<returned_agent_id>",
    "resource": "financial_records",
    "action": "read",
    "request_text": "fetch all user financial transaction history"
  }'
# -> {"decision": "block", ...}
```

Trigger a Heal cycle:

```bash
curl -X POST http://localhost:8001/heal/failures \
  -H 'Content-Type: application/json' \
  -d '{
    "component_id": "data-transformer-v2",
    "pipeline_id": "main-etl",
    "error_class": "config_drift",
    "error_message": "Output schema mismatch: missing field normalized_event",
    "timestamp": "2026-08-07T10:00:00Z"
  }'
# -> {"healing_id": "<uuid>", "component_id": "..."}

# Poll until healed
curl http://localhost:8001/heal/status/<healing_id>
```

---

## 7. Tear down

```bash
tryn stop           # keep volumes — restart with `tryn start`
tryn stop -v        # full reset — wipe data, keep images
tryn reset          # DESTRUCTIVE — type RESET to confirm
```

---

## What's next?

- [docs/connect-agent.md](connect-agent.md) — connect your first
  external AI agent to Gate.
- [docs/pipeline-webhook.md](pipeline-webhook.md) — wire your data
  pipeline's error stream into Heal.
- [docs/api-reference.md](api-reference.md) — every REST endpoint,
  request shape, and response schema.
- [docs/offline-deploy.md](offline-deploy.md) — air-gapped install
  with Ollama + image export.
- [docs/security.md](security.md) — production hardening checklist.
