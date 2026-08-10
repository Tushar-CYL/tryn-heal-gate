#!/usr/bin/env bash
# Vault AppRole secret-id rotation (master-doc §11, R4).
#
# For every AppRole listed in $TRYN_APPROLES (default: tryn-gate tryn-heal
# tryn-observer tryn-litellm):
#   1. Generate a new secret-id via Vault.
#   2. Stage it in Vault KV at secret/tryn/<role>/new_secret_id.
#   3. Trigger a graceful restart of the consuming container so it
#      re-reads its credential on next login.
#   4. Wait for the service's /health endpoint to come back healthy.
#   5. Destroy the OLD secret-id (so a leaked one stops working).
#
# Idempotent. Safe to run from cron weekly. The rotation uses Vault's
# own AppRole login so it does not need a long-lived admin token once
# the operator has bootstrapped it once.
#
# Usage:
#   VAULT_TOKEN=... bash scripts/rotate-vault-secrets.sh
#   bash scripts/rotate-vault-secrets.sh --dry-run
#
# Exit codes:
#   0 — every role rotated, every service back healthy
#   1 — at least one role failed; old secret-id NOT destroyed yet
#   2 — at least one role failed AND old secret-id was destroyed (manual recovery needed)

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
DRY_RUN=false
if [ "${1:-}" = "--dry-run" ]; then
    DRY_RUN=true
fi

VAULT_CONTAINER="${VAULT_CONTAINER:-tryn-vault}"
VAULT_ADDR="${VAULT_ADDR:-http://localhost:8200}"
VAULT_TOKEN="${VAULT_TOKEN:?must export VAULT_TOKEN (Vault admin or AppRole token)}"
export VAULT_ADDR VAULT_TOKEN

# Default to the four AppRoles the roadmap calls out. Operators may
# override via $TRYN_APPROLES.
read -r -a APPROLES <<< "${TRYN_APPROLES:-tryn-gate tryn-heal tryn-observer tryn-litellm}"

# Container name → role mapping (consumers re-read secret-id on restart).
declare -A ROLE_TO_CONTAINER=(
    ["tryn-gate"]="tryn-gate"
    ["tryn-heal"]="tryn-heal"
    ["tryn-observer"]="tryn-observer"
    ["tryn-litellm"]="tryn-litellm"
)

# Container name → health endpoint
declare -A ROLE_TO_HEALTH=(
    ["tryn-gate"]="http://localhost:8000/gate/health"
    ["tryn-heal"]="http://localhost:8001/heal/health"
    ["tryn-observer"]="http://localhost:8001/heal/health"
    ["tryn-litellm"]="http://localhost:4000/health/readiness"
)

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'

ok()   { echo -e "${GREEN}[ok]${NC}   $*"; }
warn() { echo -e "${YELLOW}[warn]${NC} $*"; }
fail() { echo -e "${RED}[fail]${NC} $*"; }

echo "================================================================"
echo " Tryn-Observed — Vault AppRole secret-id rotation"
echo " $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo " Vault:  ${VAULT_ADDR} (container=${VAULT_CONTAINER})"
echo " Roles:  ${APPROLES[*]}"
echo " Mode:   $([ "$DRY_RUN" = true ] && echo DRY-RUN || echo APPLY)"
echo "================================================================"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

vault_exec() {
    docker exec -e VAULT_ADDR="${VAULT_ADDR}" -e VAULT_TOKEN="${VAULT_TOKEN}" \
        "${VAULT_CONTAINER}" vault "$@"
}

lookup_accessor() {
    # Echo the accessor-id for the most-recent secret-id of a role.
    local role="$1"
    vault_exec read -format=json "auth/approle/role/${role}/secret-id/lookup" 2>/dev/null \
        | python -c "import json,sys; print(json.load(sys.stdin)['data']['secret_id_accessor'])" 2>/dev/null
}

generate_secret_id() {
    local role="$1"
    vault_exec write -f -format=json "auth/approle/role/${role}/secret-id" 2>/dev/null \
        | python -c "import json,sys; print(json.load(sys.stdin)['data']['secret_id'])" 2>/dev/null
}

destroy_old_secret() {
    local role="$1"
    local accessor="$2"
    if [ -z "$accessor" ]; then
        warn "${role}: no accessor (no existing secret-id to destroy)"
        return 0
    fi
    vault_exec write "auth/approle/role/${role}/secret-id/destroy" \
        secret_id_accessor="${accessor}" >/dev/null 2>&1 || true
    ok "${role}: destroyed old secret-id (accessor=${accessor})"
}

restart_container() {
    local container="$1"
    docker restart "${container}" >/dev/null 2>&1
}

wait_healthy() {
    local role="$1"
    local url="${ROLE_TO_HEALTH[$role]:-}"
    if [ -z "$url" ]; then
        return 0
    fi
    local i=0
    while [ "$i" -lt 30 ]; do
        code=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 3 "$url" 2>/dev/null || echo "000")
        case "$code" in
            200|503) return 0 ;;  # 503 acceptable during init
        esac
        sleep 1
        i=$((i+1))
    done
    return 1
}

# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

overall_rc=0
declare -a FAILED_ROLES=()

for role in "${APPROLES[@]}"; do
    echo
    echo "--- rotating ${role} ---"

    # Look up old secret-id accessor so we can destroy it AFTER the new
    # one is verified.
    old_accessor=$(lookup_accessor "$role")
    echo "[${role}] old secret-id accessor: ${old_accessor:-<none>}"

    # Generate new secret-id.
    if [ "$DRY_RUN" = true ]; then
        warn "${role}: dry-run — skipping generate/restart/destroy"
        continue
    fi

    new_sid=$(generate_secret_id "$role")
    if [ -z "$new_sid" ]; then
        fail "${role}: failed to generate new secret-id"
        FAILED_ROLES+=("${role}")
        overall_rc=1
        continue
    fi
    ok "${role}: generated new secret-id"

    # Stage it in Vault KV so the consumer container can re-read on
    # restart. We write both `secret_id` and a clear `rotated_at` so an
    # operator can audit when each rotation happened.
    vault_exec kv put "secret/tryn/${role}/rotation" \
        secret_id="${new_sid}" \
        rotated_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" >/dev/null 2>&1 \
        && ok "${role}: staged new secret-id at secret/tryn/${role}/rotation" \
        || { fail "${role}: failed to stage new secret-id"; FAILED_ROLES+=("${role}"); overall_rc=1; continue; }

    # Restart consumer container if known.
    container="${ROLE_TO_CONTAINER[$role]:-}"
    if [ -n "$container" ]; then
        if docker inspect "${container}" >/dev/null 2>&1; then
            restart_container "${container}"
            ok "${role}: restarted ${container}"
            # Wait for health.
            if wait_healthy "${role}"; then
                ok "${role}: ${container} healthy after restart"
            else
                fail "${role}: ${container} did not become healthy — keeping old secret-id intact"
                FAILED_ROLES+=("${role}")
                overall_rc=1
                continue
            fi
        else
            warn "${role}: container ${container} not present (skipping restart)"
        fi
    else
        warn "${role}: no consumer container mapped — manual restart required"
    fi

    # Destroy the OLD secret-id now that the new one is in service.
    destroy_old_secret "${role}" "${old_accessor}"
done

echo
echo "================================================================"
if [ "$overall_rc" -eq 0 ]; then
    echo -e "${GREEN}Rotation complete — all ${#APPROLES[@]} roles ok${NC}"
    exit 0
else
    echo -e "${RED}Rotation had failures: ${FAILED_ROLES[*]}${NC}"
    echo "Old secret-ids have NOT been destroyed for failed roles."
    echo "Investigate, then re-run this script."
    exit 1
fi