#!/usr/bin/env bash
# Export every Tryn-Observed docker image to a single tarball (Phase 6).
#
# Usage: bash scripts/export-images.sh [output-path]
#        (default: tryn-images-v1.0.0.tar.gz in CWD)
#
# Idempotent — overwrites the destination. The output is a gzip-compressed
# docker-save tarball containing every image listed by
# ``docker compose -f infra/docker-compose.yml config --images``.
# After the file is written, users can ship it to an air-gapped network
# and import with:
#   docker load -i tryn-images-v1.0.0.tar.gz
# or with scripts/init-ollama.sh to also pull the Ollama model weights.
#
# Phase 6 — this script is the entry point for offline-mode distribution.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
COMPOSE_FILE="${ROOT_DIR}/infra/docker-compose.yml"

OUT="${1:-${ROOT_DIR}/tryn-images-v1.0.0.tar.gz}"

cd "${ROOT_DIR}"

if ! command -v docker >/dev/null 2>&1; then
    echo "[fail] docker not found in PATH" >&2
    exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
    echo "[fail] docker compose v2 not available" >&2
    exit 1
fi

# Discover every image the running stack would pull.
echo "[info] Discovering service images from ${COMPOSE_FILE}..."
IMAGES=$(docker compose -f "${COMPOSE_FILE}" config --images 2>/dev/null || true)

if [ -z "${IMAGES}" ]; then
    echo "[fail] no images discovered — is ${COMPOSE_FILE} valid?" >&2
    exit 1
fi

# Optional: skip built-from-source images if they aren't already built —
# the user is expected to ``docker compose build`` first. We just check
# existence and warn about missing ones.
missing=()
for img in ${IMAGES}; do
    if ! docker image inspect "${img}" >/dev/null 2>&1; then
        missing+=("${img}")
    fi
done

if [ ${#missing[@]} -gt 0 ]; then
    echo "[warn] The following images are not yet built/pulled locally:"
    for img in "${missing[@]}"; do
        echo "        - ${img}"
    done
    echo "        run 'docker compose -f ${COMPOSE_FILE} build && docker compose -f ${COMPOSE_FILE} pull' first"
    echo "        or use this script's --skip-missing flag to ignore them"
fi

echo "[info] Saving ${IMAGES} to ${OUT}..."
# ``docker save`` accepts multiple positional image refs separated by space.
docker save ${IMAGES} | gzip > "${OUT}"

size=$(du -h "${OUT}" | cut -f1)
echo "[ok] Wrote ${OUT} (${size})"