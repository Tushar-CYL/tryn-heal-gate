#!/usr/bin/env bash
# Verify gate_audit_log integrity using HMAC-SHA256 digests (Phase 8 / R5).
#
# Walks every row in gate_audit_log_hmac and recomputes the digest for
# the date it covers. The HMAC key is read from Vault (path
# secret/tryn/audit/hmac_key). If the computed digest matches the stored
# one, the day is intact. If the digest is missing from the table for a
# day that has audit rows, that's a gap (the nightly job failed).
#
# Exit codes:
#   0 — every expected digest matches (or no rows exist)
#   1 — at least one mismatch (tampering) OR gap (missing job)
#   2 — Vault unreachable / Postgres unreachable (cannot run)
#
# Usage:
#   bash scripts/verify-audit-log.sh
#   bash scripts/verify-audit-log.sh --since 2026-08-01
#   bash scripts/verify-audit-log.sh --until 2026-08-07

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

# ---------------------------------------------------------------------------
# Args
# ---------------------------------------------------------------------------
SINCE=""
UNTIL=""
while [ $# -gt 0 ]; do
    case "$1" in
        --since)  SINCE="$2"; shift 2 ;;
        --until)  UNTIL="$2"; shift 2 ;;
        --help|-h)
            sed -n '2,18p' "$0"; exit 0 ;;
        *) echo "unknown arg: $1" >&2; exit 2 ;;
    esac
done

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
PG_HOST="${POSTGRES_HOST:-localhost}"
PG_PORT="${POSTGRES_PORT:-5432}"
PG_USER="${POSTGRES_USER:-tryn}"
PG_PASSWORD="${POSTGRES_PASSWORD:-tryn_dev_password_change_me}"
PG_DB="${POSTGRES_DB:-tryndb}"
VAULT_URL="${VAULT_ADDR:-http://localhost:8200}"
HMAC_KEY_PATH="${AUDIT_HMAC_KEY_PATH:-secret/tryn/audit/hmac_key}"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'

ok()   { echo -e "${GREEN}[ok]${NC}   $*"; }
warn() { echo -e "${YELLOW}[warn]${NC} $*"; }
fail() { echo -e "${RED}[fail]${NC} $*"; }

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Pull HMAC key from Vault. Returns empty string on failure.
fetch_hmac_key() {
    local token="${VAULT_TOKEN:-}"
    if [ -z "$token" ]; then
        # Try to read the docker-mounted vault token.
        if [ -f "${ROOT_DIR}/.env" ]; then
            token=$(grep -E '^VAULT_TOKEN=' "${ROOT_DIR}/.env" | cut -d= -f2- | tr -d '"')
        fi
    fi
    if [ -z "$token" ]; then
        echo ""
        return 1
    fi
    curl -fsS -H "X-Vault-Token: ${token}" \
        "${VAULT_URL}/v1/${HMAC_KEY_PATH}" 2>/dev/null \
        | python -c "import json,sys; print(json.load(sys.stdin).get('data',{}).get('data',{}).get('key',''))" 2>/dev/null
}

# Compute HMAC over every audit row in the given date range.
# Emits two tab-separated values: <row_count>\t<hmac_sha256>
compute_hmac() {
    local since="$1" until="$2" key="$3"
    PGPASSWORD="${PG_PASSWORD}" psql -h "${PG_HOST}" -p "${PG_PORT}" \
        -U "${PG_USER}" -d "${PG_DB}" -tA -F $'\t' -v ON_ERROR_STOP=1 <<SQL
SELECT count(*),
       encode(
           hmac(
               convert_to(
                   string_agg(
                       id::text || '|' || risk_score::text,
                       ',' ORDER BY created_at
                   ),
                   'UTF8'
               ),
               '${key}',
               'sha256'
           ),
           'hex'
       )
FROM gate_audit_log
WHERE created_at >= '${since}'::timestamptz
  AND created_at <  '${until}'::timestamptz + INTERVAL '1 day';
SQL
}

# ---------------------------------------------------------------------------
# Pre-flight
# ---------------------------------------------------------------------------
echo "================================================================"
echo " Tryn-Observed — Audit log HMAC verification"
echo " $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo " Range: ${SINCE:-<earliest>} .. ${UNTIL:-<latest>}"
echo "================================================================"

if ! command -v psql >/dev/null 2>&1; then
    fail "psql not found — install postgres-client"
    exit 2
fi

echo
echo "[1/3] Fetching HMAC key from Vault..."
hmac_key=$(fetch_hmac_key)
if [ -z "${hmac_key}" ]; then
    fail "could not fetch HMAC key from Vault at ${HMAC_KEY_PATH}"
    exit 2
fi
ok "HMAC key loaded (${#hmac_key} chars)"

# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
sql="SELECT digest_date, row_count, hmac_sha256 FROM gate_audit_log_hmac"
[ -n "$SINCE" ] && sql="${sql} WHERE digest_date >= '${SINCE}'"
[ -n "$UNTIL" ] && sql="${sql}${sql:+ AND }digest_date <= '${UNTIL}'"
sql="${sql} ORDER BY digest_date"

days_checked=0
days_ok=0
days_mismatch=0
days_gap=0
mismatched_dates=()

echo
echo "[2/3] Verifying each digested date..."
while IFS=$'\t' read -r digest_date row_count stored_hmac; do
    [ -z "$digest_date" ] && continue
    days_checked=$((days_checked + 1))
    computed=$(compute_hmac "$digest_date" "$digest_date" "$hmac_key")
    computed_count=$(echo "$computed" | cut -f1)
    computed_hmac=$(echo "$computed" | cut -f2)
    if [ "$computed_count" = "$row_count" ] && [ "$computed_hmac" = "$stored_hmac" ]; then
        days_ok=$((days_ok + 1))
        ok "$digest_date: HMAC match (rows=$row_count)"
    else
        days_mismatch=$((days_mismatch + 1))
        mismatched_dates+=("$digest_date")
        fail "$digest_date: HMAC MISMATCH (stored=$stored_hmac computed=$computed_hmac, rows stored=$row_count computed=$computed_count)"
    fi
done < <(PGPASSWORD="${PG_PASSWORD}" psql -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" -tA -F $'\t' -c "$sql" 2>&1)

# ---------------------------------------------------------------------------
# Gap detection — dates that have audit rows but no digest
# ---------------------------------------------------------------------------
echo
echo "[3/3] Checking for missing digests (gaps)..."
gaps=$(PGPASSWORD="${PG_PASSWORD}" psql -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" -tA -c "SELECT day FROM v_audit_hmac_gaps ORDER BY day" 2>/dev/null)
if [ -n "$gaps" ]; then
    while IFS= read -r gap_date; do
        [ -z "$gap_date" ] && continue
        days_gap=$((days_gap + 1))
        warn "gap: $gap_date has audit rows but no digest (nightly job failed?)"
    done <<< "$gaps"
else
    ok "no gaps"
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo
echo "================================================================"
echo " Verified: $days_checked digest(s)"
echo "   ok:           $days_ok"
echo "   mismatch:     $days_mismatch"
echo "   gaps:         $days_gap"
echo "================================================================"

if [ "$days_mismatch" -gt 0 ] || [ "$days_gap" -gt 0 ]; then
    if [ "$days_mismatch" -gt 0 ]; then
        echo -e "${RED}TAMPERING DETECTED on: ${mismatched_dates[*]}${NC}"
    fi
    if [ "$days_gap" -gt 0 ]; then
        echo -e "${YELLOW}Missing digests indicate the nightly job failed. Check scheduler logs.${NC}"
    fi
    exit 1
fi

echo -e "${GREEN}Audit log integrity verified${NC}"
exit 0