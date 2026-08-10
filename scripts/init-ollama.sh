#!/usr/bin/env bash
# Pull the default Ollama model weights for offline mode (Phase 6).
#
# Usage: bash scripts/init-ollama.sh [model-name]
#        (default: llama3.2:3b — small enough to fit on a laptop GPU)
#
# Idempotent — if the model is already present in the running tryn-ollama
# container, this exits 0 without re-pulling. If the container is not
# running, we attempt to start it via docker-compose.offline.yml first.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
MODEL="${1:-llama3.2:3b}"
COMPOSE_FILE="${ROOT_DIR}/infra/docker-compose.yml"
OFFLINE_FILE="${ROOT_DIR}/infra/docker-compose.offline.yml"

cd "${ROOT_DIR}"

if ! command -v docker >/dev/null 2>&1; then
    echo "[fail] docker not found in PATH" >&2
    exit 1
fi

CONTAINER="tryn-ollama"

# If tryn-ollama isn't running, try to bring it up via the offline override.
if ! docker inspect "${CONTAINER}" >/dev/null 2>&1 || [ "$(docker inspect -f '{{.State.Running}}' "${CONTAINER}" 2>/dev/null)" != "true" ]; then
    if [ -f "${OFFLINE_FILE}" ]; then
        echo "[info] ${CONTAINER} not running; starting via offline override..."
        docker compose -f "${COMPOSE_FILE}" -f "${OFFLINE_FILE}" up -d "${CONTAINER}"
        # Wait a moment for the Ollama server to bind 11434.
        for i in {1..30}; do
            if docker exec "${CONTAINER}" ollama --version >/dev/null 2>&1; then
                break
            fi
            sleep 1
        done
    else
        echo "[fail] ${CONTAINER} not running and ${OFFLINE_FILE} missing" >&2
        exit 1
    fi
fi

# Check if the model is already cached.
if docker exec "${CONTAINER}" ollama list 2>/dev/null | grep -q "^${MODEL%%:*}"; then
    echo "[ok] ${MODEL} already present in ${CONTAINER}; skipping pull"
    exit 0
fi

echo "[info] Pulling ${MODEL} into ${CONTAINER}..."
docker exec "${CONTAINER}" ollama pull "${MODEL}"

if docker exec "${CONTAINER}" ollama list 2>/dev/null | grep -q "${MODEL%%:*}"; then
    echo "[ok] ${MODEL} ready in ${CONTAINER}"
else
    echo "[fail] ${MODEL} not visible in 'ollama list' after pull" >&2
    exit 1
fi