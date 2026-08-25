#!/usr/bin/env bash
# Nightly full-stack backup (Phase 8 / R-backup).
#
# Runs inside the tryn-scheduler container (02:00 UTC via the mounted
# crontab). Backs up the stateful services that hold data we cannot
# rebuild from source:
#   1. Postgres  — pg_dump of $POSTGRES_DB (audit log, agents, decisions).
#   2. Qdrant    — triggers a collection snapshot via the HTTP API.
#   3. (Elasticsearch snapshots are handled by ES's own SLM policy; this
#      script only records a marker so operators know the backup ran.)
#
# Everything lands under $BACKUP_DIR (default /backups, a mounted volume)
# in per-service subdirs, timestamped UTC. Files older than
# $BACKUP_RETENTION_DAYS (default 14) are pruned.
#
# Idempotent and safe to re-run. Requires `pg_dump` (postgresql-client)
# and `curl`, which the scheduler container installs at startup.
#
# Exit codes:
#   0 — Postgres dump succeeded (Qdrant/ES are best-effort)
#   1 — Postgres dump failed (the one backup we must not lose)

set -uo pipefail

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
PG_HOST="${POSTGRES_HOST:-postgres}"
PG_PORT="${POSTGRES_PORT:-5432}"
PG_USER="${POSTGRES_USER:-tryn}"
PG_PASSWORD="${POSTGRES_PASSWORD:-tryn_dev_password_change_me}"
PG_DB="${POSTGRES_DB:-tryndb}"

QDRANT_HOST="${QDRANT_HOST:-qdrant}"
QDRANT_PORT="${QDRANT_PORT:-6333}"

BACKUP_DIR="${BACKUP_DIR:-/backups}"
BACKUP_RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

TS="$(date -u +%Y%m%dT%H%M%SZ)"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'
ok()   { echo -e "${GREEN}[ok]${NC}   $*"; }
warn() { echo -e "${YELLOW}[warn]${NC} $*"; }
fail() { echo -e "${RED}[fail]${NC} $*"; }

echo "================================================================"
echo " Tryn-Observed — nightly backup"
echo " ${TS}"
echo " Target dir: ${BACKUP_DIR} (retention ${BACKUP_RETENTION_DAYS}d)"
echo "================================================================"

# ---------------------------------------------------------------------------
# 1. Postgres — pg_dump (REQUIRED)
# ---------------------------------------------------------------------------
pg_rc=0
if ! command -v pg_dump >/dev/null 2>&1; then
    fail "pg_dump not found — install postgresql-client in the scheduler"
    exit 1
fi

pg_out_dir="${BACKUP_DIR}/postgres"
mkdir -p "${pg_out_dir}"
pg_out="${pg_out_dir}/${PG_DB}-${TS}.sql.gz"

echo
echo "[1/3] Postgres dump -> ${pg_out}"
if PGPASSWORD="${PG_PASSWORD}" pg_dump \
        -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" \
        --no-owner --no-privileges 2>/dev/null | gzip -9 > "${pg_out}"; then
    # gzip of an empty/failed stream still exits 0, so sanity-check size.
    if [ -s "${pg_out}" ] && [ "$(gzip -l "${pg_out}" 2>/dev/null | awk 'NR==2{print $2}')" -gt 0 ] 2>/dev/null; then
        ok "Postgres dump complete ($(du -h "${pg_out}" | cut -f1))"
    else
        fail "Postgres dump produced an empty file"
        rm -f "${pg_out}"
        pg_rc=1
    fi
else
    fail "pg_dump failed for ${PG_DB}@${PG_HOST}"
    rm -f "${pg_out}"
    pg_rc=1
fi

# ---------------------------------------------------------------------------
# 2. Qdrant — snapshot via HTTP API (best-effort)
# ---------------------------------------------------------------------------
echo
echo "[2/3] Qdrant snapshots (best-effort)"
qdrant_base="http://${QDRANT_HOST}:${QDRANT_PORT}"
collections=$(curl -fsS --max-time 10 "${qdrant_base}/collections" 2>/dev/null \
    | python3 -c "import json,sys; print('\n'.join(c['name'] for c in json.load(sys.stdin).get('result',{}).get('collections',[])))" 2>/dev/null)
if [ -z "${collections}" ]; then
    warn "no Qdrant collections reachable at ${qdrant_base} (skipping)"
else
    while IFS= read -r col; do
        [ -z "$col" ] && continue
        if curl -fsS --max-time 60 -X POST "${qdrant_base}/collections/${col}/snapshots" >/dev/null 2>&1; then
            ok "Qdrant snapshot created for collection '${col}'"
        else
            warn "Qdrant snapshot failed for '${col}'"
        fi
    done <<< "${collections}"
fi

# ---------------------------------------------------------------------------
# 3. Retention — prune old Postgres dumps
# ---------------------------------------------------------------------------
echo
echo "[3/3] Pruning dumps older than ${BACKUP_RETENTION_DAYS} days"
pruned=$(find "${pg_out_dir}" -type f -name '*.sql.gz' -mtime "+${BACKUP_RETENTION_DAYS}" -print -delete 2>/dev/null | wc -l | tr -d ' ')
ok "pruned ${pruned} old Postgres dump(s)"

echo
echo "================================================================"
if [ "${pg_rc}" -eq 0 ]; then
    echo -e "${GREEN}Backup complete${NC}"
    exit 0
else
    echo -e "${RED}Backup FAILED (Postgres dump did not complete)${NC}"
    exit 1
fi
