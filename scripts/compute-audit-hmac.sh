#!/usr/bin/env bash
# Nightly audit-log HMAC digest job (Phase 8 / R5).
#
# Computes the HMAC-SHA256 digest of every gate_audit_log row written
# on the previous calendar day (UTC) and inserts the result into
# gate_audit_log_hmac. Idempotent on re-run for the same date — ON
# CONFLICT (digest_date) DO UPDATE.
#
# Run nightly at 01:00 UTC via the tryn-scheduler container.

set -uo pipefail

# Defaults match the compose stack (service name `postgres`, db `tryndb`).
# The scheduler container passes these explicitly via env; the defaults only
# apply when the script is run by hand.
PG_HOST="${POSTGRES_HOST:-postgres}"
PG_PORT="${POSTGRES_PORT:-5432}"
PG_USER="${POSTGRES_USER:-tryn}"
PG_PASSWORD="${POSTGRES_PASSWORD:-tryn_dev_password_change_me}"
PG_DB="${POSTGRES_DB:-tryndb}"
VAULT_URL="${VAULT_ADDR:-http://tryn-vault:8200}"
HMAC_KEY_PATH="${AUDIT_HMAC_KEY_PATH:-secret/tryn/audit/hmac_key}"

# ---------------------------------------------------------------------------
# Resolve HMAC key from Vault. If missing, generate one and seed it.
# ---------------------------------------------------------------------------
hmac_key=$(curl -fsS -H "X-Vault-Token: ${VAULT_TOKEN}" \
    "${VAULT_URL}/v1/${HMAC_KEY_PATH}" 2>/dev/null \
    | python -c "import json,sys; print(json.load(sys.stdin).get('data',{}).get('data',{}).get('key',''))" 2>/dev/null)

if [ -z "$hmac_key" ]; then
    echo "[audit-hmac] no key in Vault, generating one"
    hmac_key=$(python -c "import secrets; print(secrets.token_hex(32))")
    curl -fsS -H "X-Vault-Token: ${VAULT_TOKEN}" -X POST \
        -d "{\"data\": {\"key\": \"${hmac_key}\", \"created_at\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}}" \
        "${VAULT_URL}/v1/${HMAC_KEY_PATH}" >/dev/null
fi

# ---------------------------------------------------------------------------
# Compute and insert the digest for the previous UTC day.
# ---------------------------------------------------------------------------
target_date=$(date -u -d 'yesterday' +%Y-%m-%d 2>/dev/null || date -u -v-1d +%Y-%m-%d)

PGPASSWORD="${PG_PASSWORD}" psql -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" -tA -v ON_ERROR_STOP=1 <<SQL
INSERT INTO gate_audit_log_hmac (digest_date, row_count, first_id, last_id, hmac_sha256)
SELECT
    '${target_date}'::date,
    count(*),
    (array_agg(id ORDER BY created_at))[1],
    (array_agg(id ORDER BY created_at DESC))[1],
    encode(
        hmac(
            convert_to(
                coalesce(
                    string_agg(id::text || '|' || risk_score::text, ',' ORDER BY created_at),
                    ''
                ),
                'UTF8'
            ),
            '${hmac_key}',
            'sha256'
        ),
        'hex'
    )
FROM gate_audit_log
WHERE created_at >= '${target_date}'::timestamptz
  AND created_at <  '${target_date}'::timestamptz + INTERVAL '1 day'
ON CONFLICT (digest_date) DO UPDATE
   SET row_count   = EXCLUDED.row_count,
       first_id    = EXCLUDED.first_id,
       last_id     = EXCLUDED.last_id,
       hmac_sha256 = EXCLUDED.hmac_sha256,
       computed_at = NOW();
SQL

echo "[audit-hmac] digest for ${target_date} recorded"
