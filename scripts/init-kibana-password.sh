#!/usr/bin/env bash
# (Shebang is bash for standalone use; the docker-compose wiring
# invokes the script via `/bin/sh` since the curlimages/curl init
# container doesn't ship bash. All syntax below is POSIX-compatible
# with /bin/sh — no arrays, no `[[`, no process substitution — so
# the same script runs in either environment.)
#
# Background: Elasticsearch ships with a built-in `kibana_system` user
# whose password is randomized on first boot and persisted to the
# `.security` index. Kibana, in turn, is configured with a static
# password via `KIBANA_ELASTICSEARCH_PASSWORD`. On a fresh ES cluster
# these don't match — Kibana can't authenticate, fails the ES round-trip
# during boot, and never binds port 5601.
#
# This init script runs as a one-shot docker-compose service after
# Elasticsearch is healthy. It:
#   1. Polls ES `_cluster/health` until it returns green/yellow
#   2. PUTs the desired password against `/_security/user/kibana_system`
#   3. Verifies Kibana can authenticate with the new password
#   4. Exits 0 on success, non-zero on persistent failure (so docker
#      `condition: service_completed_successfully` blocks Kibana from
#      starting until the password is in sync).
#
# Idempotent — re-running against an already-correct password returns
# 200 from ES and the verify step still passes.

set -euo pipefail

ES_URL="${ES_URL:-https://elasticsearch:9200}"
ES_USER="${ES_ADMIN_USER:-elastic}"
ES_PASSWORD="${ES_ADMIN_PASSWORD:-${ELASTIC_PASSWORD:-tryn_dev_es_password_change_me}}"
KB_USER="${KIBANA_ELASTICSEARCH_USERNAME:-kibana_system}"
KB_PASSWORD="${KIBANA_ELASTICSEARCH_PASSWORD:-tryn_dev_kibana_change_me}"

echo "=== init-kibana-password ==="
echo "ES:           ${ES_URL}"
echo "Admin user:   ${ES_USER}"
echo "Target user:  ${KB_USER}"
echo "Target pass:  ${KB_PASSWORD}"
echo

# ----------------------------------------------------------------------------
# Step 1: Wait for ES cluster health.
# ----------------------------------------------------------------------------
# ES can return 503 during initial security setup. We poll for either
# green/yellow status OR an HTTP 200 from the auth endpoint. The auth
# endpoint (200 vs 401) is the reliable signal that xpack.security is
# up — cluster status can lag by 10-20s.

echo "[1/3] Waiting for Elasticsearch at ${ES_URL}..."
ready=0
for i in $(seq 1 60); do
    code=$(curl -ksS -o /dev/null -w '%{http_code}' \
        --max-time 5 --connect-timeout 2 \
        -u "${ES_USER}:${ES_PASSWORD}" \
        "${ES_URL}/_cluster/health" || echo "000")

    case "${code}" in
        200)
            status=$(curl -ksS --max-time 5 \
                -u "${ES_USER}:${ES_PASSWORD}" \
                "${ES_URL}/_cluster/health" \
                | sed -n 's/.*"status":"\([^"]*\)".*/\1/p')
            echo "  poll $i: HTTP 200, cluster=${status:-unknown}"
            if [ "${status}" = "green" ] || [ "${status}" = "yellow" ]; then
                ready=1
                break
            fi
            # 200 but red — keep waiting for shards to settle
            ;;
        401)
            echo "  poll $i: HTTP 401 — security not ready"
            ;;
        503)
            echo "  poll $i: HTTP 503 — initial bootstrap"
            ;;
        000)
            echo "  poll $i: connection refused"
            ;;
        *)
            echo "  poll $i: HTTP ${code}"
            ;;
    esac
    sleep 2
done

if [ "${ready}" -ne 1 ]; then
    echo "  [fail] Elasticsearch not healthy after 120s"
    exit 1
fi

# ----------------------------------------------------------------------------
# Step 2: Set the kibana_system password.
# ----------------------------------------------------------------------------

echo
echo "[2/3] Setting password for ${KB_USER}..."
HTTP_CODE=$(curl -ksS -o /tmp/kibana-pw-resp.txt -w '%{http_code}' \
    -X PUT "${ES_URL}/_security/user/${KB_USER}/_password" \
    -u "${ES_USER}:${ES_PASSWORD}" \
    -H 'Content-Type: application/json' \
    --data "{\"password\":\"${KB_PASSWORD}\"}")

case "${HTTP_CODE}" in
    200)
        echo "  [ok] password set"
        ;;
    400)
        # Often "password must be at least N characters" — surface it
        echo "  [fail] HTTP 400 — password rejected"
        cat /tmp/kibana-pw-resp.txt
        exit 1
        ;;
    *)
        echo "  [fail] HTTP ${HTTP_CODE}"
        cat /tmp/kibana-pw-resp.txt
        exit 1
        ;;
esac

# ----------------------------------------------------------------------------
# Step 3: Verify the new credentials work.
# ----------------------------------------------------------------------------

echo
echo "[3/3] Verifying ${KB_USER} can authenticate..."
VERIFY_CODE=$(curl -ksS -o /dev/null -w '%{http_code}' \
    --max-time 5 --connect-timeout 2 \
    -u "${KB_USER}:${KB_PASSWORD}" \
    "${ES_URL}/_cluster/health")

if [ "${VERIFY_CODE}" = "200" ]; then
    echo "  [ok] ${KB_USER} authenticated (HTTP 200)"
    echo
    echo "=== init-kibana-password: success ==="
    exit 0
else
    echo "  [fail] ${KB_USER} auth returned HTTP ${VERIFY_CODE}"
    exit 1
fi
