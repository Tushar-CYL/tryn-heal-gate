#!/usr/bin/env bash
# Create Kibana index-pattern saved-objects for Tryn-Observed (Phase 5).
# Idempotent — re-running with an existing pattern returns 409 from
# Kibana, which we treat as "already there" and continue.
#
# Phase 5 patterns (the apps emit these via their direct ES clients):
#   tryn-gate-*      /  primary field: @timestamp
#   tryn-heal-*      /  primary field: @timestamp
#   tryn-pipeline-*  /  primary field: @timestamp
#   tryn-audit-*     /  primary field: @timestamp
# Phase 5 OTel-collector-written indexes:
#   tryn-otel-spans-* /  primary field: @timestamp
#   tryn-otel-logs-*  /  primary field: @timestamp

set -euo pipefail

# Phase 8 — Kibana serves HTTPS with a self-signed dev cert and xpack
# security is on, so the saved-objects API requires basic auth. Default to
# https + the elastic superuser; override for other environments. -k tolerates
# the self-signed cert (set KB_INSECURE=0 to enforce verification).
KIBANA_URL="${KIBANA_URL:-https://127.0.0.1:5601}"
ES_URL="${ES_URL:-https://127.0.0.1:9200}"
KB_USER="${KIBANA_ADMIN_USER:-elastic}"
KB_PASSWORD="${KIBANA_ADMIN_PASSWORD:-${ELASTIC_PASSWORD:-tryn_dev_es_password_change_me}}"
DASHBOARD_DIR="${DASHBOARD_DIR:-infra/configs/kibana/dashboards}"

KB_CURL_OPTS=(-u "${KB_USER}:${KB_PASSWORD}")
case "${KIBANA_URL}" in
    https://*) [ "${KB_INSECURE:-1}" = "1" ] && KB_CURL_OPTS+=(-k) ;;
esac

# Each line: <id>|<title>|<index-pattern>|<time-field>
PATTERNS=(
  "tryn-gate-pattern|tryn-gate-*|tryn-gate-*|@timestamp"
  "tryn-heal-pattern|tryn-heal-*|tryn-heal-*|@timestamp"
  "tryn-pipeline-pattern|tryn-pipeline-*|tryn-pipeline-*|@timestamp"
  "tryn-audit-pattern|tryn-audit-*|tryn-audit-*|@timestamp"
  "tryn-otel-spans-pattern|tryn-otel-spans*|tryn-otel-spans*|@timestamp"
  "tryn-otel-logs-pattern|tryn-otel-logs*|tryn-otel-logs*|@timestamp"
)

# Saved searches (id|title|pattern-id|query)
SEARCHES=(
  "tryn-gate-recent-decisions|Recent Gate decisions|tryn-gate-pattern|@timestamp:*"
  "tryn-heal-recent-resolutions|Recent Heal resolutions|tryn-heal-pattern|@timestamp:*"
  "tryn-otel-recent-spans|Recent OTel spans|tryn-otel-spans-pattern|@timestamp:*"
  "tryn-audit-tail|Tail audit log|tryn-audit-pattern|@timestamp:*"
)

# Phase 5 — first wait for Kibana to be reachable (the docker-compose
# stack can bring it up after this script runs).
echo "Waiting for Kibana at ${KIBANA_URL}..."
for i in {1..60}; do
    if curl -fsS "${KB_CURL_OPTS[@]}" --max-time 5 --connect-timeout 2 "${KIBANA_URL}/api/status" >/dev/null 2>&1; then
        break
    fi
    sleep 2
done

if ! curl -fsS "${KB_CURL_OPTS[@]}" --max-time 5 --connect-timeout 2 "${KIBANA_URL}/api/status" >/dev/null 2>&1; then
    echo "  [fail] Kibana not reachable; skipping saved-object setup"
    exit 0
fi

# Ensure the underlying ES indexes exist — Kibana will create patterns
# even if there are no matching indices yet, but a smoke test can confirm
# the data flow is wired.
echo "Checking Elasticsearch at ${ES_URL}..."
if ! curl -fsS "${KB_CURL_OPTS[@]}" --max-time 5 --connect-timeout 2 "${ES_URL}/_cluster/health" >/dev/null 2>&1; then
    echo "  [warn] Elasticsearch not reachable; patterns will still be created"
fi

echo
echo "Creating index patterns..."
created=0
for entry in "${PATTERNS[@]}"; do
    IFS='|' read -r pid ptitle ppattern ptime <<<"$entry"
    payload=$(cat <<JSON
{
  "attributes": {
    "title": "${ptitle}",
    "timeFieldName": "${ptime}"
  }
}
JSON
)
    HTTP_CODE=$(curl -s "${KB_CURL_OPTS[@]}" -o /tmp/kibana-resp.txt -w '%{http_code}' \
        -X POST "${KIBANA_URL}/api/saved_objects/index-pattern/${pid}" \
        -H 'kbn-xsrf: true' \
        -H 'Content-Type: application/json' \
        -d "${payload}")
    if [ "$HTTP_CODE" = "200" ]; then
        echo "  [ok]   ${pid} (${ptitle})"
        created=$((created + 1))
    elif [ "$HTTP_CODE" = "409" ]; then
        echo "  [skip] ${pid} (already exists)"
    else
        echo "  [fail] ${pid} (HTTP ${HTTP_CODE})"
        cat /tmp/kibana-resp.txt
    fi
done

echo
echo "Creating saved searches..."
created_searches=0
for entry in "${SEARCHES[@]}"; do
    IFS='|' read -r sid stitle spattern sqery <<<"$entry"
    payload=$(cat <<JSON
{
  "attributes": {
    "title": "${stitle}",
    "columns": ["_source"],
    "kibanaSavedObjectMeta": {
      "searchSourceJSON": "{\"index\":\"${spattern}\",\"query\":{\"language\":\"kuery\",\"query\":\"${sqery}\"},\"filter\":[]}"
    }
  }
}
JSON
)
    HTTP_CODE=$(curl -s "${KB_CURL_OPTS[@]}" -o /tmp/kibana-resp.txt -w '%{http_code}' \
        -X POST "${KIBANA_URL}/api/saved_objects/search/${sid}" \
        -H 'kbn-xsrf: true' \
        -H 'Content-Type: application/json' \
        -d "${payload}")
    if [ "$HTTP_CODE" = "200" ]; then
        echo "  [ok]   ${sid} (${stitle})"
        created_searches=$((created_searches + 1))
    elif [ "$HTTP_CODE" = "409" ]; then
        echo "  [skip] ${sid} (already exists)"
    else
        echo "  [fail] ${sid} (HTTP ${HTTP_CODE})"
        cat /tmp/kibana-resp.txt
    fi
done

echo
echo "Importing dashboards from ${DASHBOARD_DIR}..."
imported=0
if [ -d "${DASHBOARD_DIR}" ]; then
    for ndjson in "${DASHBOARD_DIR}"/*.ndjson; do
        [ -f "${ndjson}" ] || continue
        name=$(basename "${ndjson}")
        HTTP_CODE=$(curl -s "${KB_CURL_OPTS[@]}" -o /tmp/kibana-import.txt -w '%{http_code}' \
            -X POST "${KIBANA_URL}/api/saved_objects/_import?overwrite=true" \
            -H 'kbn-xsrf: true' \
            --form file=@"${ndjson}")
        if [ "${HTTP_CODE}" = "200" ] && grep -q '"success":true' /tmp/kibana-import.txt; then
            count=$(sed -n 's/.*"successCount":\([0-9]*\).*/\1/p' /tmp/kibana-import.txt)
            echo "  [ok]   ${name} (${count:-?} objects)"
            imported=$((imported + 1))
        else
            echo "  [fail] ${name} (HTTP ${HTTP_CODE})"
            cat /tmp/kibana-import.txt
        fi
    done
else
    echo "  [skip] no dashboard directory at ${DASHBOARD_DIR}"
fi

echo
echo "Kibana init complete: ${created} patterns + ${created_searches} saved searches + ${imported} dashboard file(s) imported."
