# Docker reliability & the "daemon never restarts" guarantee

This platform runs its full stack in Docker. On some hosts — especially
**Docker Desktop on Windows** — a badly-behaved stack can overload the Docker
API socket (the `//./pipe/dockerDesktopLinuxEngine` named pipe on Windows) and
**wedge the whole daemon**, forcing a manual Docker Desktop restart. This
document explains the guarantees Tryn makes, the changes that prevent the
wedge, and the one-time host settings you should apply for a rock-solid run.

## The guarantee: Tryn restarts *services*, never *Docker*

- **Tryn never restarts the Docker daemon or Docker Desktop.** No CLI command,
  install step, or scheduler job runs `docker desktop restart`, `wsl --shutdown`,
  or `systemctl restart docker`.
- **Individual service containers self-heal.** Every long-running service has
  `restart: unless-stopped`, so a crashed container is restarted by Docker with
  exponential backoff — the daemon is untouched.
- **`tryn restart [service]`** does `docker compose restart` (a rolling restart
  of containers, volumes preserved). It never touches the daemon.
- If the daemon *is* wedged, every Tryn command detects it up front
  (`docker version` probe) and **tells you to restart Docker manually** rather
  than doing it for you. Your data volumes are always preserved.

## What was changed to prevent the wedge

1. **Healthcheck cadence slowed to 30s** (was 10–15s) with generous
   `start_period`s, via the shared `x-healthcheck` anchor in
   `infra/docker-compose.yml`. Each in-container healthcheck is a Docker API
   call; polling every 30s instead of every 10s cuts that load ~3×. Slow-booting
   services (Elasticsearch, Keycloak 120s; gate/heal/LiteLLM 60s; Redpanda 45s)
   get longer start_periods so retries don't stack during boot.
2. **The CLI no longer hammers the daemon.** `tryn start`/`status` used to run
   one `docker inspect` **per service every 5s** (13+ API calls/cycle for up to
   5 minutes — a primary wedge cause). It now issues a **single
   `docker compose ps` per poll cycle**, every 10s, with a short cache
   (`cli/utils/docker.py`).
3. **Log rotation on every service** (`x-logging` anchor: `json-file`,
   `max-size 10m`, `max-file 3`). Unbounded container logs filling the disk is a
   silent cause of daemon instability in long dev sessions. (The prod overlay
   already had this; base compose now does too.)
4. **Kibana has no in-compose healthcheck** (it was removed after it flooded the
   socket) — the CLI treats it as healthy once `running`.

## One-time host hardening (do this once, then restart Docker once)

These are host settings, not repo files. Apply them a single time; they need
one Docker restart to take effect (the only Docker restart you should ever need).

### 1. Global log rotation (all containers, belt-and-suspenders)

`%USERPROFILE%\.docker\daemon.json` (Windows) or `/etc/docker/daemon.json` (Linux):

```json
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
```

### 2. Cap the WSL2 VM memory (Windows only)

Docker Desktop's WSL2 VM will otherwise consume most of your RAM and thrash,
which is a common trigger for the wedge. Create `%USERPROFILE%\.wslconfig`:

```ini
[wsl2]
memory=10GB      # leave headroom for Windows; the stack needs ~8GB
processors=4
swap=2GB
```

Then apply once: `wsl --shutdown` and reopen Docker Desktop.

### 3. Give Docker Desktop enough resources

Docker Desktop → Settings → Resources: at least **8 GB RAM**, **4 CPUs**,
**40 GB disk**. The stack runs Elasticsearch, Kafka/Redpanda, Keycloak and
Vault (all JVM-heavy) — under-provisioning is the usual root cause of
instability.

## If the daemon still wedges

Symptoms: `docker ps` hangs or returns `500 Internal Server Error` /
`request returned 500 ... _ping`; `tryn status` reports the daemon is not
responding.

1. Quit Docker Desktop completely (system tray → Quit).
2. `wsl --shutdown` (Windows).
3. Reopen Docker Desktop; wait for the whale icon to go steady.
4. `tryn start` — your volumes (Postgres, Qdrant, ES, Vault, Redpanda) are
   intact, so the stack comes straight back.

This is the **only** time you should ever restart Docker. If it recurs, revisit
the WSL2 memory cap and Docker resource settings above — recurrence almost
always means the VM is starved for RAM.

## Verifying the daemon stays healthy

After `tryn start`, in a second terminal run this for a few minutes while the
stack boots — it should never hang or error:

```bash
while true; do docker version --format '{{.Server.Version}}' || echo WEDGED; sleep 5; done
```

If it prints the version continuously (never `WEDGED`), the daemon is stable
under the boot storm.
