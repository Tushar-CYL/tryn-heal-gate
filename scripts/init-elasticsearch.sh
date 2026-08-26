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
    "tryn-otel-retention:${CONFIG_DIR}/otel-retention-template.json"
)

# Log retention: delete log/span indices this many days after creation.
# Overridable so operators can lengthen/shorten retention without editing JSON.
LOG_RETENTION_DAYS="${LOG_RETENTION_DAYS:-7}"
ILM_POLICY_NAME="tryn-logs-7d"
ILM_POLICY_FILE="${CONFIG_DIR}/ilm-logs-7d.json"

echo "Initializing Elasticsearch at ${ES_URL}..."

# ---------------------------------------------------------------------------
# 1. ILM policy — must exist BEFORE the templates that reference it, otherwise
#    ES accepts the template but logs a warning and never manages the indices.
#    Idempotent: PUT overwrites. The delete-phase min_age is templated from
#    LOG_RETENTION_DAYS so operators can override the shipped 7-day default.
# ---------------------------------------------------------------------------
if [ -f "${ILM_POLICY_FILE}" ]; then
    echo "  [ilm] ${ILM_POLICY_NAME} (delete after ${LOG_RETENTION_DAYS}d)"
    ILM_BODY=$(sed "s/\"7d\"/\"${LOG_RETENTION_DAYS}d\"/" "${ILM_POLICY_FILE}")
    HTTP_CODE=$(printf '%s' "${ILM_BODY}" | curl -s4 "${ES_CURL_OPTS[@]}" -o /tmp/ilm-resp.txt -w '%{http_code}' \
        -X PUT "${ES_URL}/_ilm/policy/${ILM_POLICY_NAME}" \
        -H 'Content-Type: application/json' \
        --data-binary @-)
    if [ "$HTTP_CODE" = "200" ]; then
        echo "    -> applied"
    else
        echo "    -> failed (HTTP ${HTTP_CODE})"
        cat /tmp/ilm-resp.txt
        exit 1
    fi
else
    echo "  [skip] ILM policy (file not found: ${ILM_POLICY_FILE})"
fi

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
