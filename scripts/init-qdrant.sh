#!/usr/bin/env bash
# Create Qdrant collections for Tryn-Observed (Phase 1).
# Idempotent — skips collections that already exist.
# Maps to doc §9.2: agent_purposes, agent_baselines, fix_memory (all 1024-dim Cosine).

set -euo pipefail

QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"
VECTOR_SIZE=1024
DISTANCE="Cosine"

COLLECTIONS=(
    "agent_purposes"
    "agent_baselines"
    "fix_memory"
)

echo "Initializing Qdrant collections at ${QDRANT_URL}..."

for col in "${COLLECTIONS[@]}"; do
    # Check if collection already exists
    HTTP_CODE=$(curl -s4 -o /dev/null -w '%{http_code}' "${QDRANT_URL}/collections/${col}")

    if [ "$HTTP_CODE" = "200" ]; then
        echo "  [skip] ${col} (already exists)"
        continue
    fi

    echo "  [create] ${col}"
    curl -fsS --max-time 5 --connect-timeout 2 -X PUT "${QDRANT_URL}/collections/${col}" \
        -H 'Content-Type: application/json' \
        -d "{\"vectors\": {\"size\": ${VECTOR_SIZE}, \"distance\": \"${DISTANCE}\"}}" \
        > /dev/null
    echo "    -> created"
done

echo
echo "Verifying..."
curl -fsS --max-time 5 --connect-timeout 2 "${QDRANT_URL}/collections" | python3 -c "
import json, sys
data = json.load(sys.stdin)
print('Collections present:')
for c in data.get('result', {}).get('collections', []):
    name = c.get('name')
    info = json.loads(__import__('urllib.request').request.urlopen(f'${QDRANT_URL}/collections/{name}').read())
    cfg = info.get('result', {}).get('config', {}).get('params', {}).get('vectors', {})
    print(f\"  - {name}: size={cfg.get('size')}, distance={cfg.get('distance')}\")
"

echo
echo "Qdrant init complete."
