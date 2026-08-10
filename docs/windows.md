# Tryn-Observed on Windows 11

This document covers Windows-specific setup gotchas for Phase 1. The platform
itself is Linux-first; everything in this repo runs identically inside Docker
containers regardless of host OS. The gotchas are all about the host.

---

## 1. Docker Desktop backend

Tryn-Observed needs **WSL2 backend** (not Hyper-V). Open Docker Desktop →
Settings → General → "Use the WSL 2 based engine" → enable → Apply & Restart.

Verify in PowerShell:

```powershell
wsl --list --verbose
# Should show "docker-desktop" with VERSION 2
```

---

## 2. Elasticsearch — `vm.max_map_count`

Elasticsearch refuses to start if the host's `vm.max_map_count` is below
`262144`. On Windows, you have to set this inside the WSL2 VM that Docker
Desktop uses.

Open a PowerShell admin terminal:

```powershell
wsl -d docker-desktop sysctl -w vm.max_map_count=262144
```

This setting does not survive a reboot. To persist it, run it from Task
Scheduler at logon, or use the [`wsl-vm-max-map-count`](https://github.com/tryn-observed/tryn-observed/discussions)
workaround in the project wiki.

Verify from inside the WSL VM:

```bash
wsl -d docker-desktop
sysctl vm.max_map_count
# Should print: vm.max_map_count = 262144
exit
```

---

## 3. Shell scripts — use Git Bash, not PowerShell

The shell scripts in `scripts/` are written in POSIX bash (not pwsh). Run them
from **Git Bash** (installed alongside Git for Windows):

```bash
# Git Bash, from the repo root
bash scripts/verify-phase1.sh
```

PowerShell equivalents (Phase 1 convenience):

```powershell
# Start
docker compose -f infra/docker-compose.yml up -d

# Wait
bash scripts/wait-healthy.sh

# Init
bash scripts/init-qdrant.sh
bash scripts/init-redpanda.sh
bash scripts/init-elasticsearch.sh
bash scripts/init-keycloak.sh
bash scripts/init-vault.sh

# Tests
pip install -r tests/requirements.txt
pytest tests/unit/infra/ -v
```

The `tryn` CLI (Phase 7) is a Python Typer app and will work natively on both
PowerShell and Git Bash without changes.

---

## 4. Line endings

The shell scripts have Unix LF endings. If you ever edit them in Notepad or
Visual Studio and save with CRLF, they will fail with cryptic errors.

Verify before committing:

```bash
file scripts/*.sh
# Should say "Bourne-Again shell script, ASCII text executable, with LF line endings"
```

Fix CRLF back to LF:

```bash
sed -i 's/\r$//' scripts/*.sh
```

A `.gitattributes` file pinning shell scripts to LF is a good idea for
collaboration (not yet added — the `.gitignore` already excludes most
binary traps, but `.gitattributes` would be belt-and-suspenders).

---

## 5. Path conventions

Use forward slashes in `.env` paths even on Windows. Docker Compose on
Windows handles either, but `${PWD}/...` style in the shell scripts assumes
POSIX paths.

If you see a "no such file or directory" error from a `bash` script, check
that the path in the script matches the casing of the actual file — Windows
file lookups are case-insensitive but the scripts are case-sensitive.

---

## 6. Memory allocation

Docker Desktop on Windows defaults to 4 GB RAM. Tryn-Observed's Elasticsearch
(512 MB heap) + Grafana + Kibana + Vault + Redpanda all in one stack is
tight at 4 GB.

**Recommended: 8 GB.** Docker Desktop → Settings → Resources → Memory → 8 GB.

If Kibana keeps crashing with OOM, lower Kibana's heap:

```yaml
# in infra/docker-compose.yml, under kibana:
environment:
  - "NODE_OPTIONS=--max-old-space-size=512"
```

---

## 7. Vault dev mode vs prod mode

Phase 1 ships Vault in **dev mode** (`vault server -dev -dev-root-token-id=...`).
This is fine for local dev — no unseal dance, the root token is static.

**For anything resembling production:** the dev mode container will not work.
The `scripts/init-vault.sh` script has the production path wired up
(`operator init`, `unseal`, AppRole bootstrap), but it requires:

- A non-dev Vault container (remove the `-dev` flags from compose)
- A persistent volume for `/vault/file`
- Saving `.vault-init.txt` to a secret manager, not the repo

Phase 8 (Hardening) covers the production Vault setup. Don't run dev mode
in any non-dev environment.

---

## 8. WSL2 vs Hyper-V — when in doubt

If you hit inexplicable failures (containers exit immediately, network not
reachable between containers, etc.), check which backend Docker Desktop is
using. WSL2 is the only supported backend for Tryn-Observed on Windows.

```powershell
docker info | Select-String "Operating System"
# Should mention "Ubuntu" (WSL2) not "Windows Server" (Hyper-V)
```

---

## 9. Bash tests on Windows (pytest + Windows Python)

The unit tests are pure Python and run fine on Windows Python (3.10+).
Install:

```powershell
python -m pip install -r tests\requirements.txt
pytest tests\unit\infra\ -v
```

Kafka client (`confluent-kafka`) requires librdkafka. On Windows this is
bundled in the wheel — `pip install confluent-kafka` should "just work."
If it fails, install the [Confluent .NET client prerequisites](https://github.com/confluentinc/confluent-kafka-python#install-from-source)
or skip `test_redpanda.py` for local-only testing.

---

## 10. Known issues (filed in the project tracker)

- **Kibana first-boot can take 2-3 minutes** on slow disks. The healthcheck
  has a 90s `start_period` and 10 retries (150s total) which is usually
  enough. If it still fails, increase the `start_period` in compose.
- **Redpanda "advertised address" warnings** in logs are harmless on
  single-node dev. The compose file sets `--advertise-kafka-addr=INTERNAL://redpanda:9092`
  which is the internal Docker network address.

---

## TL;DR for a clean Windows setup

1. Install Docker Desktop, enable WSL2 backend, allocate 8 GB.
2. Set `vm.max_map_count=262144` in the docker-desktop WSL VM.
3. Install Git for Windows (for Git Bash) and Python 3.10+.
4. From Git Bash in the repo root:
   ```bash
   cp .env.example .env
   bash scripts/verify-phase1.sh
   ```
5. Open http://localhost:3000 (Grafana, admin/admin) and confirm the three
   stub dashboards are present.
