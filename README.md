# Tryn-Observed

Production-ready observability platform with two autonomous AI agents — **Tryn-Gate** (AI agent trust & access firewall) and **Tryn-Heal** (pipeline self-healing) — connected by a shared causal fabric.

> **v1.0.0 — Full platform.** All 10 roadmap phases complete. This repository ships the complete infrastructure (15 services), both agents, the causal fabric, observability, offline mode, email-based approval flow, and production hardening.

See `tryn-observed-master-doc.md` for the complete product specification.

---

## Quick Start

### Prerequisites
- Docker 24+ with Compose v2 (Docker Desktop on Windows/macOS, or Docker Engine on Linux)
- Python 3.12+ and pip
- 8 GB RAM minimum (16 GB recommended)
- Git Bash on Windows (to run `scripts/install.sh`)

> **Read `docs/docker-reliability.md` first.** A couple of one-time host
> settings (WSL2 memory cap, global log rotation) keep the Docker daemon
> rock-solid under the boot storm. Tryn **never restarts Docker itself** — only
> individual service containers.

### Get running

```bash
git clone https://github.com/<your-org>/tryn-observed
cd tryn-observed
bash scripts/install.sh
```

`scripts/install.sh`:
1. Installs the `tryn` CLI (`pip install -e .`; falls back to `python -m cli.tryn` if `tryn` isn't on PATH yet).
2. Pulls the third-party images and builds the Tryn service images (`tryn install`).
3. Runs `tryn start`, which walks you through a ~2-minute setup wizard (admin
   identity, LLM provider + API key with a live connection test, Slack/email,
   deployment mode), **generates strong secrets automatically**, boots the full
   stack, self-initializes it (Postgres schema, Qdrant collections, Redpanda
   topics, Keycloak realm), runs health checks, and prints your URLs.

Your one-time login credentials are saved to `~/.tryn/init-creds.txt` (chmod 600).

### Day-to-day CLI

```bash
tryn doctor          # diagnose install/start problems and print how to fix them
tryn status          # health of every service (one Docker call, daemon-friendly)
tryn logs gate       # tail a service's logs (also: tryn logs heal)
tryn restart         # rolling restart — containers only, never the daemon
tryn stop            # graceful shutdown (data volumes preserved)
tryn update          # pull latest + rebuild + restart
tryn backup          # dump all data to an archive
tryn resetpassword   # rotate Grafana / Kibana / Keycloak / control-plane passwords
tryn config          # re-run the setup wizard
```

**Install or startup failing?** Run `tryn doctor` first — it checks the Docker
daemon, host-port conflicts, system resources, `.env`, and whether the compose
file is valid, then prints the exact fix. A failed `tryn start` also
auto-dumps the logs of any container that never became healthy, so you see the
real error (bad password, port bind, OOM) instead of a bare timeout. Log
retention is 7 days everywhere by default — see [docs/logging.md](docs/logging.md).

**Low on RAM?** On hosts with under 8 GB, `tryn start` **auto-enables a low-RAM
profile** (`infra/docker-compose.lite.yml`) that trims memory limits (ES heap
1 GB → 512 MB, leaner Redpanda, tighter per-service caps) so the full stack
fits in ~6 GB. Force it with `tryn start --lite`, or disable with
`--no-lite`. It works with both online and offline (Ollama) LLM modes — for
offline on a small host, pick a small model (`llama3.2:1b`) and set Docker
Desktop's memory to ≥ 6 GB.

> On Windows, if `tryn` isn't found, run commands as `python -m cli.tryn <cmd>`
> (or `pip install -e .` once to put the short `tryn` command on your PATH).

### Reachable URLs (default prod-posture compose)

| Service    | URL                          | Notes                     |
|------------|------------------------------|---------------------------|
| Ingress    | http://localhost/            | nginx → Grafana           |
| Gate API   | http://localhost:8000/docs   | OpenAPI docs              |
| Heal API   | http://localhost:8001/docs   | OpenAPI docs              |
| Grafana    | https://localhost:3000       | self-signed dev cert      |
| Kibana     | https://localhost:5601       | self-signed dev cert      |
| Prometheus | http://localhost:9090        |                           |

Internal services (PostgreSQL, Redis, Qdrant, Redpanda, Vault, OPA, Keycloak)
have **no host ports** in the default posture — reach them through the nginx
ingress or `docker compose exec`. Passwords are the generated ones in
`~/.tryn/init-creds.txt`, not `admin/admin`.

> **Deploying on a server (non-loopback host)?** The repo ships self-signed
> **dev** TLS certs, and `tryn start` will refuse to boot with them on a
> networked host. Generate real certs first:
> `bash scripts/generate-certs.sh --self-signed <your-domain>` (or
> `--letsencrypt` / `--from-ca`), then `tryn start`.

---

## Production Deployment

### Prerequisites
- Docker 24+ with Compose v2
- 16 GB RAM minimum (32 GB recommended for production workloads)
- External PostgreSQL (Cloud SQL, RDS, etc.) strongly recommended
- TLS certificates from internal CA or Let's Encrypt
- SMTP server for approval emails (Gmail, SendGrid, SES, etc.)

### 1. Configure Environment

```bash
cp .env.example .env
# Edit .env — ALL [REQUIRED] fields MUST be set
# Generate strong passwords: openssl rand -hex 32
# Set TRYN_PUBLIC_URL to your external hostname (e.g. https://tryn.example.com)
# Set APPROVER_EMAILS for escalation emails (comma-separated)
# Set SMTP_* for email notifications
# Leave VAULT_DEV_ROOT_TOKEN_ID EMPTY for production Vault
```

### 2. Generate Production TLS Certificates

```bash
# Option A: Self-signed (internal/air-gapped networks)
bash scripts/generate-certs.sh --self-signed tryn.internal

# Option B: Let's Encrypt (public internet required on port 80)
bash scripts/generate-certs.sh --letsencrypt tryn.example.com admin@example.com

# Option C: Use certs from your internal CA
bash scripts/generate-certs.sh --from-ca /etc/ssl/my-ca/
```

### 3. Deploy Production Stack

```bash
# Start production stack (no dev host ports, resource limits, logging)
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml up -d

# Initialize Vault (production mode: operator init + unseal)
bash scripts/init-vault.sh

# IMPORTANT: Copy Root Token from .vault-init.txt to VAULT_TOKEN in .env
# Then restart agent services so they pick up AppRole credentials:
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml restart tryn-gate tryn-heal tryn-litellm

# Initialize remaining services
bash scripts/init-qdrant.sh
bash scripts/init-redpanda.sh
bash scripts/init-elasticsearch.sh
bash scripts/init-keycloak.sh

# Verify full stack
bash scripts/verify-all-phases.sh
```

### 4. Enable mTLS (Optional — Phase 11)

```bash
# Client CA + agent cert already generated by generate-certs.sh
# Switch nginx to mTLS config
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml -f infra/docker-compose.mtls.yml up -d nginx tryn-gate

# Set TRYN_REQUIRE_MTLS=true in .env
# Gate now rejects requests without valid client cert
```

### 5. Offline Mode (Air-gapped)

```bash
# Export all images to tarball
bash scripts/export-images.sh tryn-images-v1.0.0.tar.gz

# On air-gapped target:
docker load -i tryn-images-v1.0.0.tar.gz
# Start with offline compose override (adds Ollama, routes LiteLLM to it)
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml -f infra/docker-compose.offline.yml up -d
```

---

## Architecture (v1.0.0)

```
┌─────────────────────────────────────────────────────────────────┐
│                        NGINX Ingress (80/443)                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐             │
│  │ /api/gate/* │  │ /api/heal/* │  │ /grafana/   │             │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘             │
└─────────┼────────────────┼────────────────┼─────────────────────┘
          ▼                ▼                ▼
    ┌───────────┐    ┌───────────┐    ┌───────────┐
    │ Tryn-Gate │    │ Tryn-Heal │    │  Grafana  │
    │   :8000   │    │   :8001   │    │   :3000   │
    └─────┬─────┘    └─────┬─────┘    └─────┬─────┘
          │                │                │
          └────────────────┼────────────────┘
                           ▼
              ┌────────────────────────────┐
              │      tryn-internal         │
              │   Docker Bridge Network    │
              ├────────────────────────────┤
              │ Postgres  │ Redis          │
              │ Qdrant    │ Elasticsearch  │
              │ Vault     │ OPA            │
              │ Redpanda  │ Prometheus     │
              │ OTel      │ LiteLLM        │
              │ Keycloak  │ Scheduler      │
              └────────────────────────────┘
```

### Service Inventory

| Service | Internal Port | Purpose |
|---------|---------------|---------|
| nginx | 80/443 | Ingress, TLS termination, mTLS |
| Tryn-Gate | 8000 | Policy agent (LangGraph) |
| Tryn-Heal | 8001 | Self-healing agent (8-stage graph) |
| Grafana | 3000 | Dashboards + unified alerting |
| Kibana | 5601 | Log/trace exploration |
| Elasticsearch | 9200 | Logs + traces + audit HMAC |
| Prometheus | 9090 | Metrics |
| OTel Collector | 4317/4318 | Trace ingestion |
| LiteLLM | 4000 | LLM routing (Groq/Ollama) |
| Redpanda | 9092 | Event bus (Kafka compat) |
| Vault | 8200 | Secrets + PKI |
| OPA | 8181 | Policy engine |
| Keycloak | 8080 | Auth (OIDC) |
| PostgreSQL | 5432 | Audit + state |
| Redis | 6379 | Rate limit + queues |
| Qdrant | 6333 | Vector search |
| Scheduler | — | Cron: Vault rotation + audit HMAC |

---

## Key Features

- **Tryn-Gate**: Semantic intent firewall with OPA + LangGraph agent (approve/block/escalate)
- **Tryn-Heal**: 8-stage healing graph (Observe → Isolate → Diagnose → Simulate → Fix → Verify → Record → Drain)
- **Causal Fabric**: Gate↔Heal signal exchange via Redpanda (flags, decisions, resolutions, causal)
- **Approval Flow**: Email-based HMAC-signed approve/reject links (no UI)
- **Audit Log**: Immutable Postgres + nightly HMAC verification
- **Vault Integration**: AppRole auth, PKI for mTLS, secret rotation
- **Observability**: OTel traces → Elasticsearch, Prometheus metrics, Grafana dashboards
- **Security**: TLS everywhere, network isolation, rate limiting (fail-closed), TOTP

---

## Operations

```bash
# View logs
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml logs -f tryn-gate

# Health checks (through nginx ingress)
curl https://tryn.example.com/api/gate/health
curl https://tryn.example.com/api/heal/health

# Vault rotation (weekly via scheduler, or manual)
bash scripts/rotate-vault-secrets.sh

# Audit HMAC verification (daily via scheduler, or manual)
bash scripts/verify-audit-log.sh

# Export images for air-gapped deploy
bash scripts/export-images.sh tryn-images-v1.0.0.tar.gz

# Helm deploy (Kubernetes)
helm install tryn helm/ --namespace tryn --create-namespace
```

---

## Security

See [docs/security.md](docs/security.md) for the complete hardening checklist.

Production must satisfy:
- ✅ No host ports on internal services (postgres, redis, qdrant, redpanda, vault, opa, keycloak)
- ✅ TLS on Elasticsearch, Kibana, Grafana
- ✅ Vault in production mode (operator init, not dev)
- ✅ Rate limiting fail-closed (RATE_LIMIT_FAIL_CLOSED=true)
- ✅ TOTP on admin user
- ✅ Immutable audit log (no UPDATE/DELETE)
- ✅ Nightly HMAC verification
- ✅ Weekly secret rotation via scheduler

---

## Repository Layout

```
.
├── infra/
│   ├── docker-compose.yml          # Base 15-service stack
│   ├── docker-compose.dev.yml      # Dev host-port override
│   ├── docker-compose.prod.yml     # Production override
│   ├── docker-compose.offline.yml  # Offline mode (Ollama)
│   ├── docker-compose.mtls.yml     # mTLS nginx overlay
│   ├── docker-compose.scheduler.yml # Vault rotation + audit HMAC cron
│   ├── .env.example                # All env vars documented
│   ├── configs/                    # Per-service config files
│   │   ├── grafana/                # Provisioning + dashboards
│   │   ├── prometheus/             # Scrape configs
│   │   ├── otel-collector/         # Telemetry pipeline
│   │   ├── vault/                  # vault.hcl
│   │   ├── opa/policies/           # gate.rego (default-deny)
│   │   ├── elasticsearch/          # ES config + index templates
│   │   ├── redpanda/               # Cluster config
│   │   ├── keycloak/               # realm-export.json (4 roles)
│   │   ├── nginx/                  # nginx.conf, nginx.mtls.conf
│   │   └── litellm/                # LiteLLM routing config
│   ├── migrations/                 # SQL schemas (001, 003)
│   └── scheduler/                  # crontab.txt
├── scripts/                        # init-*, verify-*, rotate-*, export-*
├── agents/
│   ├── gate/                       # Tryn-Gate (FastAPI + LangGraph)
│   │   ├── services/               # Postgres, Redis, Qdrant, OPA, Vault
│   │   ├── middleware/             # Rate limit, mTLS
│   │   ├── routers/                # API endpoints
│   │   ├── fabric/                 # Causal fabric publishers
│   │   ├── observability/          # OTel tracing
│   │   └── Dockerfile              # Multi-stage, non-root
│   └── heal/                       # Tryn-Heal (LangGraph 8-stage)
│       ├── graph/                  # Healing graph stages
│       ├── observer/               # Graph observer
│       ├── services/               # Postgres, Redis, Qdrant, Vault
│       ├── routers/                # API endpoints
│       └── Dockerfile              # Multi-stage, non-root
├── tests/
│   ├── unit/                       # 93+ unit tests
│   ├── quality/                    # Cross-verification (opt-in)
│   ├── e2e/                        # End-to-end tests
│   └── requirements.txt
├── docs/                           # windows.md, security.md, secrets-rotation.md, incident-response.md
├── helm/                           # Kubernetes Helm chart
├── .env.example
├── .dockerignore
├── .gitignore
├── LICENSE                         # Apache 2.0
└── README.md
```

---

## Common Commands

```bash
# Start dev stack (with host ports)
docker compose -f infra/docker-compose.yml -f infra/docker-compose.dev.yml up -d

# Start production stack
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml up -d

# Wait for all services healthy
bash scripts/wait-healthy.sh

# Tail logs
docker compose -f infra/docker-compose.yml logs -f tryn-gate

# Run unit tests
pip install -r tests/requirements.txt
pytest tests/unit/ -v

# Run a one-off command in a service
docker compose -f infra/docker-compose.yml exec postgres psql -U tryn -d tryndb

# Tear down (keeps volumes)
docker compose -f infra/docker-compose.yml down

# Tear down AND remove volumes (full reset)
docker compose -f infra/docker-compose.yml down -v

# Security scan (local)
bash scripts/security-scan.sh

# Verify audit log integrity
bash scripts/verify-audit-log.sh
```

---

## Windows Notes

See [docs/windows.md](docs/windows.md) for Docker Desktop WSL2 setup, `vm.max_map_count`, and Git Bash usage.

---

## License

Apache 2.0 — see [LICENSE](LICENSE).