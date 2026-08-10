# Tryn-Observed

Open-source platform with two autonomous AI agents — **Tryn-Gate** (AI agent trust & access firewall) and **Tryn-Heal** (pipeline self-healing) — connected by a shared causal fabric.

> **Phase 1 — Foundation.** This repository currently ships the full infrastructure substrate (14 services, databases, security, observability). Tryn-Gate, Tryn-Heal, and the `tryn` CLI land in Phases 2/3/7.

See `tryn-observed-master-doc.md` for the complete product specification.

---

## Quickstart

### Prerequisites
- Docker 26.x + Docker Compose 2.27.x
- 4 CPU cores, 8 GB RAM, 20 GB disk minimum
- Linux or Windows 11 with Docker Desktop (WSL2 backend)

### One-shot setup

```bash
cp .env.example .env
# edit .env if you want to override default passwords

bash scripts/verify-phase1.sh
```

The verification script will:
1. Bring up all 14 services
2. Wait for health checks to pass
3. Initialize Qdrant collections, Redpanda topics, ES index templates, Keycloak realm, Vault AppRole
4. Run the 7 unit tests
5. Print a status table

If everything passes, you'll see `Phase 1 complete` followed by a list of URLs and credentials.

### Default credentials (dev only)

| Service     | URL                    | User    | Password                |
|-------------|------------------------|---------|-------------------------|
| Grafana     | http://localhost:3000  | admin   | admin                   |
| Kibana      | http://localhost:5601  | —       | (no auth in dev)        |
| Keycloak    | http://localhost:8080  | admin   | admin                   |
| Vault (dev) | http://localhost:8200  | —       | `tryn-dev-root-token`   |

---

## Architecture (Phase 1)

```
Internet
   │
   ▼
[LiteLLM] ──► External LLM Provider (Groq / OpenAI / etc.)
   │
   ▼
┌─────────────────────────────────────────────────────────────┐
│  tryn-internal (Docker network)                              │
│                                                              │
│  [tryn-gate :8000]  [tryn-heal :8001]   ← Phases 2/3         │
│         │                  │                                │
│         └────────┬─────────┘                                │
│                  │                                          │
│  [postgres :5432] [redis :6379] [qdrant :6333]              │
│  [elasticsearch :9200] [vault :8200] [opa :8181]            │
│  [redpanda :9092] [prometheus :9090] [otel :4317]           │
│  [litellm :4000]                                             │
└─────────────────────────────────────────────────────────────┘
   │
┌──┴──────────────────────────────────────────────────────────┐
│  nginx ingress (:80 / :443 — Grafana + Kibana + API proxy)  │
│                                                              │
│  [keycloak :8080] [grafana :3000] [kibana :5601]            │
└─────────────────────────────────────────────────────────────┘
```

The 16-service count in the master doc includes Tryn-Gate and Tryn-Heal. Phase 1 ships the 14 services they depend on, plus a single nginx ingress (replaces the old React UI), with network aliases reserved so the agents can attach in Phase 2/3 without re-architecting the compose file.

---

## Repository layout

```
.
├── infra/
│   ├── docker-compose.yml          # 14 services, 2 networks
│   ├── .env.example                # All env vars documented
│   ├── configs/                    # Per-service config files
│   │   ├── grafana/                # Provisioning + 3 stub dashboards
│   │   ├── prometheus/             # Scrape configs
│   │   ├── otel-collector/         # Telemetry pipeline
│   │   ├── vault/                  # vault.hcl
│   │   ├── opa/policies/           # gate.rego (default-deny)
│   │   ├── elasticsearch/          # ES config + 2 index templates
│   │   ├── redpanda/               # Cluster config
│   │   ├── keycloak/               # realm-export.json (4 clients, 4 roles)
│   │   └── litellm/                # LiteLLM routing config
│   └── migrations/                 # 001_initial_schema.sql (6 tables)
├── scripts/                        # init-*, wait-healthy, verify-phase1
├── tests/unit/infra/               # 7 pytest files
├── docs/                           # windows.md, more coming
├── .env.example
├── .gitignore
├── .dockerignore
├── LICENSE                         # Apache 2.0
└── README.md
```

---

## Common commands

```bash
# Start everything
docker compose -f infra/docker-compose.yml up -d

# Wait for all services healthy
bash scripts/wait-healthy.sh

# Tail logs
docker compose -f infra/docker-compose.yml logs -f

# Run unit tests
pip install -r tests/requirements.txt
pytest tests/unit/infra/ -v

# Run a one-off command in a service
docker compose -f infra/docker-compose.yml exec postgres psql -U tryn -d tryndb

# Tear down (keeps volumes)
docker compose -f infra/docker-compose.yml down

# Tear down AND remove volumes (full reset)
docker compose -f infra/docker-compose.yml down -v
```

---

## What's NOT in Phase 1

Per the master doc's phase plan, these ship in later phases:

- **Phase 2** — Tryn-Gate agent (LangGraph, semantic intent firewall, collusion detection, mTLS)
- **Phase 3** — Tryn-Heal agent (NetworkX graph observer, surgical fix, queue rerouting)
- **Phase 4** — Causal fabric (Redpanda producer/consumer wiring)
- **Phase 5** — Tryn UI React app, full Grafana dashboards
- **Phase 6** — Offline mode (Ollama, air-gap scripts)
- **Phase 7** — `tryn` CLI (install, start, stop, status, logs, reset, etc.)
- **Phase 8** — Security hardening (pip-audit, trivy, TOTP, network policy)

---

## Windows notes

See [docs/windows.md](docs/windows.md) for Docker Desktop WSL2 setup and Git Bash usage.

---

## License

Apache 2.0 — see [LICENSE](LICENSE).
