# Logging & 7-day retention

Every log the platform produces is bounded to **7 days by default**. Retention
is enforced at three layers so nothing grows unbounded on a client host — no
manual cleanup, no disk-full outages.

Change the window everywhere with a single knob in `.env`:

```dotenv
LOG_RETENTION_DAYS=7
```

## The three layers

| Layer | What it covers | Mechanism | Where |
|-------|----------------|-----------|-------|
| **1. Searchable logs (Elasticsearch)** | `tryn-gate-*`, `tryn-heal-*`, `tryn-otel-logs*`, `tryn-otel-spans*`, `tryn-pipeline-events*` | ILM policy `tryn-logs-7d` deletes each index 7 days after creation | `scripts/init-elasticsearch.sh` applies it on every boot (idempotent) |
| **2. Gate / Heal file logs** | The two Tryn services' own application logs | `TimedRotatingFileHandler` rotates at midnight (UTC) and keeps `LOG_RETENTION_DAYS` files, deleting older ones | `LOG_DIR=/var/log/tryn` on the shared `tryn_logs` volume |
| **3. Scheduler cron logs** | `tryn-scheduler` job output (backup, HMAC, Vault rotation) | `logrotate` runs daily (00:30 UTC), keeps 7 compressed days | `infra/scheduler/logrotate.conf` |

## Docker container stdout

Container stdout/stderr (`docker logs`, `tryn logs <svc>`) is capped by **size**,
not time: `max-size: 10m`, `max-file: 5` per service (`x-logging` anchor in
`infra/docker-compose.yml`, and the prod overlay). That guarantees container
logs can never fill the disk; the searchable 7-day history lives in
Elasticsearch (layer 1). This is intentional — the `json-file` driver has no
time-based option, and stdout is a live tail, not the system of record.

## How the ILM window is applied

`ilm-logs-7d.json` defines a `delete` phase with `min_age: 7d`, measured from
index creation, so **no rollover alias is required**. The three index templates
(`gate-template.json`, `heal-template.json`, `otel-retention-template.json`)
set `index.lifecycle.name: tryn-logs-7d`, so every matching index is managed
automatically. `init-elasticsearch.sh` substitutes `LOG_RETENTION_DAYS` into the
policy at apply time, so overriding the env var changes ES retention too.

## Verifying

```bash
# ILM policy present and pointed at 7 days
curl -ks -u elastic:$ELASTIC_PASSWORD https://localhost:9200/_ilm/policy/tryn-logs-7d

# Gate/Heal rotating files
docker compose exec tryn-gate ls -la /var/log/tryn
docker compose exec tryn-heal ls -la /var/log/tryn

# Scheduler rotation (after first daily run)
docker compose -f infra/docker-compose.yml -f infra/docker-compose.scheduler.yml \
  exec tryn-scheduler ls -la /var/log
```
