#!/usr/bin/env bash
# Create Elasticsearch index templates for Tryn-Observed (Phase 1).
# Idempotent — overwrites existing templates with the same name.
# Maps to doc §15.2: tryn-gate and tryn-heal index templates.

set -euo pipefail

ES_URL="${ES_URL:-http://localhost:9200}"
CONFIG_DIR="${CONFIG_DIR:-infra/configs/elasticsearch}"

TEMPLATES=(
    "tryn-gate:${CONFIG_DIR}/gate-template.json"
    "tryn-heal:${CONFIG_DIR}/heal-template.json"
)

echo "Initializing Elasticsearch index templates at ${ES_URL}..."

for entry in "${TEMPLATES[@]}"; do
    name="${entry%%:*}"
    file="${entry##*:}"

    if [ ! -f "$file" ]; then
        echo "  [skip] ${name} (file not found: ${file})"
        continue
    fi

    echo "  [put] ${name} <- ${file}"
    HTTP_CODE=$(curl -s4 -o /tmp/idx-resp.txt -w '%{http_code}' \
        -X PUT "${ES_URL}/_index_template/${name}" \
        -H 'Content-Type: application/json' \
        --data-binary "@${file}")

    if [ "$HTTP_CODE" = "200" ]; then
        echo "    -> created"
    else
        echo "    -> failed (HTTP ${HTTP_CODE})"
        cat /tmp/idx-resp.txt
        exit 1
    fi
done

echo
echo "Verifying templates..."
curl -fsS --max-time 5 --connect-timeout 2 "${ES_URL}/_index_template/tryn-*" | python3 -c "
import json, sys
data = json.load(sys.stdin)
for t in data.get('index_templates', []):
    name = t.get('name')
    patterns = t.get('index_template', {}).get('index_patterns', [])
    print(f\"  - {name}: patterns={patterns}\")
"

echo
echo "Elasticsearch init complete."
