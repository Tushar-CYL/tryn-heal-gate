#!/usr/bin/env bash
# Wait for all Tryn-Observed services to be healthy.
# Polls docker compose ps and exits 0 when all services are healthy,
# non-zero on timeout.
#
# Usage: bash scripts/wait-healthy.sh [timeout_seconds]
# Default timeout: 300 seconds (5 minutes).

set -euo pipefail

TIMEOUT="${1:-300}"
COMPOSE_FILE="${COMPOSE_FILE:-infra/docker-compose.yml}"
ELAPSED=0
SLEEP_INTERVAL=5

# Map of service-name -> actual container-name (because compose `container_name:`
# can override the default `tryn-<service>` pattern).
declare -A CONTAINER_NAMES=(
    [postgres]=tryn-postgres
    [redis]=tryn-redis
    [qdrant]=tryn-qdrant
    [elasticsearch]=tryn-elasticsearch
    [vault]=tryn-vault
    [opa]=tryn-opa
    [redpanda]=tryn-redpanda
    [prometheus]=tryn-prometheus
    [otel-collector]=tryn-otel-collector
    [litellm]=tryn-litellm
    [keycloak]=tryn-keycloak
    [grafana]=tryn-grafana
    [kibana]=tryn-kibana
    [nginx]=tryn-nginx
)
# Services that have healthcheck disabled in compose (scratch images).
# We treat them as healthy once the container is in "running" state.
declare -A NO_HEALTHCHECK=(
    [opa]=1
    [otel-collector]=1
)
SERVICES=("${!CONTAINER_NAMES[@]}")

echo "Waiting for ${#SERVICES[@]} services to become healthy (timeout: ${TIMEOUT}s)..."
echo

while [ "$ELAPSED" -lt "$TIMEOUT" ]; do
    ALL_HEALTHY=true
    STATUS_LINES=()

    for svc in "${SERVICES[@]}"; do
        CONTAINER="${CONTAINER_NAMES[$svc]}"
        # For services without healthcheck, check running state instead.
        if [ "${NO_HEALTHCHECK[$svc]:-}" = "1" ]; then
            STATE=$(docker inspect --format='{{.State.Status}}' "${CONTAINER}" 2>/dev/null || echo "missing")
            if [ "$STATE" = "running" ]; then
                STATUS_LINES+=("  OK  $svc")
            else
                ALL_HEALTHY=false
                STATUS_LINES+=("  --  $svc ($STATE)")
            fi
            continue
        fi
        # Check container state. `docker inspect` returns JSON we can grep.
        HEALTH=$(docker inspect --format='{{.State.Health.Status}}' "${CONTAINER}" 2>/dev/null || echo "missing")
        case "$HEALTH" in
            healthy)
                STATUS_LINES+=("  OK  $svc")
                ;;
            starting)
                ALL_HEALTHY=false
                STATUS_LINES+=("  ..  $svc (starting)")
                ;;
            unhealthy)
                ALL_HEALTHY=false
                STATUS_LINES+=("  XX  $svc (UNHEALTHY)")
                ;;
            missing)
                ALL_HEALTHY=false
                STATUS_LINES+=("  --  $svc (not running)")
                ;;
            *)
                ALL_HEALTHY=false
                STATUS_LINES+=("  ??  $svc ($HEALTH)")
                ;;
        esac
    done

    if [ "$ALL_HEALTHY" = true ]; then
        echo
        echo "All services healthy after ${ELAPSED}s."
        printf '%s\n' "${STATUS_LINES[@]}"
        exit 0
    fi

    # Show compact progress (just the not-yet-healthy ones) every 10s
    if [ $((ELAPSED % 10)) -eq 0 ]; then
        echo
        echo "[t=${ELAPSED}s]"
        printf '%s\n' "${STATUS_LINES[@]}"
    else
        printf '.'
    fi

    sleep "$SLEEP_INTERVAL"
    ELAPSED=$((ELAPSED + SLEEP_INTERVAL))
done

echo
echo
echo "ERROR: Timeout after ${TIMEOUT}s. Last status:"
printf '%s\n' "${STATUS_LINES[@]}"
echo
echo "Inspect logs with: docker compose -f ${COMPOSE_FILE} logs <service>"
exit 1
