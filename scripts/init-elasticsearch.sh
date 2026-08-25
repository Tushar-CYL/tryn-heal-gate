#!/usr/bin/env bash
# Create Elasticsearch index templates for Tryn-Observed (Phase 1).
# Idempotent — overwrites existing templates with the same name.
# Maps to doc §15.2: tryn-gate and tryn-heal index templates.

set -euo pipefail

# ES is TLS + xpack-auth enabled, so default to https and pass basic auth.
# Override ES_URL/ES_USER/ES_PASSWORD for other environments.
ES_URL="${ES_URL:-https://localhost:9200}"
ES_USER="${ES_USER:-elastic}"
ES_PASSWORD="${ES_PASSWORD:-${ELASTIC_PASSWORD:-tryn_dev_es_password_change_me}}"
CONFIG_DIR="${CONFIG_DIR:-infra/configs/elasticsearch}"

# curl options: basic auth always; -k (insecure) when talking https to the
# self-signed dev cert. Set ES_INSECURE=0 to enforce cert verification.
ES_CURL_OPTS=(-u "${ES_USER}:${ES_PASSWORD}")
case "${ES_URL}" in
    https://*) [ "${ES_INSECURE:-1}" = "1" ] && ES_CURL_OPTS+=(-k) ;;
esac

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
    HTTP_CODE=$(curl -s4 "${ES_CURL_OPTS[@]}" -o /tmp/idx-resp.txt -w '%{http_code}' \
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
curl -fsS "${ES_CURL_OPTS[@]}" --max-time 5 --connect-timeout 2 "${ES_URL}/_index_template/tryn-*" | python3 -c "
import json, sys
data = json.load(sys.stdin)
for t in data.get('index_templates', []):
    name = t.get('name')
    patterns = t.get('index_template', {}).get('index_patterns', [])
    print(f\"  - {name}: patterns={patterns}\")
"

echo
echo "Elasticsearch init complete."
