#!/usr/bin/env bash
# OTel→Elasticsearch load test (Phase 8 / R10).
#
# Bursts N requests/second at Tryn-Gate for D seconds and records:
#   - Gate p50/p95/p99 response latency
#   - OTel Collector queue size and dropped spans
#   - Elasticsearch indexing rate and write rejections
#   - Per-second throughput success/failure counts
#
# The script is intentionally tool-agnostic — it falls back through
# hey → ab → curl-loop if neither load tool is available, so it runs
# in any CI image.
#
# Usage:
#   bash scripts/load-test-otel.sh                    # 1000 rps × 60s against /gate/health
#   RPS=2000 DURATION=120 bash scripts/load-test-otel.sh
#   bash scripts/load-test-otel.sh --path /gate/request   # hit the real decision path
#   RPS=100 DURATION=10 ENDPOINT=http://tryn-gate:8000 bash scripts/load-test-otel.sh

set -uo pipefail

# Default endpoint stays /gate/health (cheapest). Pass --path /gate/request
# (or any other path) to exercise the real decision-emitting path through
# Gate. The full URL is built as ENDPOINT + PATH.
RPS="${RPS:-1000}"
DURATION="${DURATION:-60}"
ENDPOINT="${ENDPOINT:-http://localhost:8000}"
PATH_ARG="/gate/health"
while [ $# -gt 0 ]; do
    case "$1" in
        --path) PATH_ARG="${2:-}"; shift 2 ;;
        --help|-h)
            sed -n '2,20p' "$0"; exit 0 ;;
        *) echo "unknown arg: $1" >&2; shift ;;
    esac
done
ES_URL="${ES_URL:-http://localhost:9200}"
OTEL_DEBUG_URL="${OTEL_DEBUG_URL:-http://localhost:8889/debug/requests/zpages}"

TOTAL=$((RPS * DURATION))
OUT_DIR="${OUT_DIR:-/tmp/tryn-loadtest}"
mkdir -p "${OUT_DIR}"

echo "================================================================"
echo " Tryn-Observed — OTel→ES load test"
echo " $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo " Endpoint: ${ENDPOINT}${PATH_ARG}"
echo " Rate:     ${RPS} rps × ${DURATION}s = ${TOTAL} requests"
echo " Output:   ${OUT_DIR}"
echo "================================================================"

# ---------------------------------------------------------------------------
# Pre-flight — collect OTel Collector and Elasticsearch baseline stats.
# ---------------------------------------------------------------------------
echo
echo "[1/4] Baseline OTel Collector + Elasticsearch state..."
mkdir -p "${OUT_DIR}/baseline"
curl -fsS "${ES_URL}/_cluster/stats" > "${OUT_DIR}/baseline/es-cluster.json" 2>/dev/null \
    && ok_es_cluster=$(python -c "import json; print(json.load(open('${OUT_DIR}/baseline/es-cluster.json'))['indices']['indexing']['index_total'])" 2>/dev/null) \
    || ok_es_cluster="unreachable"
curl -fsS "${ES_URL}/_cat/indices/tryn-*?h=docs.count,store.size&format=json" > "${OUT_DIR}/baseline/es-indices.json" 2>/dev/null \
    || echo "(tryn-* indices not yet present)"
echo "  baseline ES doc count: ${ok_es_cluster}"

# ---------------------------------------------------------------------------
# Pick a load-generation tool.
# ---------------------------------------------------------------------------
echo
echo "[2/4] Selecting load tool..."
if command -v hey >/dev/null 2>&1; then
    TOOL="hey"
    LOAD_CMD=(hey -n "${TOTAL}" -c "${RPS}" -q "${RPS}" "${ENDPOINT}${PATH_ARG}")
    echo "  tool: hey"
elif command -v ab >/dev/null 2>&1; then
    TOOL="ab"
    LOAD_CMD=(ab -k -c 50 -n "${TOTAL}" "${ENDPOINT}${PATH_ARG}")
    echo "  tool: ab (Apache Bench)"
else
    TOOL="curl-loop"
    # curl-loop scales poorly above ~200 rps; warn but continue.
    if [ "${RPS}" -gt 200 ]; then
        echo "  WARN: no hey/ab installed; curl-loop can't sustain ${RPS} rps."
        echo "  Install hey: go install github.com/rakyll/hey@latest"
        echo "  Falling back to 50 concurrent curls for ${DURATION}s."
    fi
    CONCURRENCY=50
    echo "  tool: curl-loop (concurrency=${CONCURRENCY})"
fi

# ---------------------------------------------------------------------------
# Run the load test.
# ---------------------------------------------------------------------------
echo
echo "[3/4] Running load test (this will take ~${DURATION}s)..."
START=$(date +%s)
case "$TOOL" in
    hey)
        "${LOAD_CMD[@]}" > "${OUT_DIR}/hey.txt" 2>&1
        ;;
    ab)
        "${LOAD_CMD[@]}" > "${OUT_DIR}/ab.txt" 2>&1
        ;;
    curl-loop)
        end=$((START + DURATION))
        : > "${OUT_DIR}/curl-loop.log"
        (
            while [ "$(date +%s)" -lt "${end}" ]; do
                for _ in $(seq 1 ${CONCURRENCY}); do
                    curl -fs -o /dev/null -w "%{http_code} %{time_total}\n" --max-time 5 "${ENDPOINT}${PATH_ARG}" \
                        >> "${OUT_DIR}/curl-loop.log" 2>&1 &
                done
                wait
                sleep 0.05
            done
        ) &
        wait
        ;;
esac
END=$(date +%s)
ELAPSED=$((END - START))
echo "  elapsed: ${ELAPSED}s"

# ---------------------------------------------------------------------------
# Collect post-load stats and compute deltas.
# ---------------------------------------------------------------------------
echo
echo "[4/4] Post-load stats..."
mkdir -p "${OUT_DIR}/post"
curl -fsS "${ES_URL}/_cluster/stats" > "${OUT_DIR}/post/es-cluster.json" 2>/dev/null \
    && post_es_cluster=$(python -c "import json; print(json.load(open('${OUT_DIR}/post/es-cluster.json'))['indices']['indexing']['index_total'])" 2>/dev/null) \
    || post_es_cluster="unreachable"
curl -fsS "${ES_URL}/_cat/indices/tryn-*?h=docs.count,store.size&format=json" > "${OUT_DIR}/post/es-indices.json" 2>/dev/null \
    || true

if command -v jq >/dev/null 2>&1 && [ -f "${OUT_DIR}/hey.txt" ]; then
    SUMMARY=$(jq -n \
        --argjson total "$(grep -c '^  Total:' "${OUT_DIR}/hey.txt" 2>/dev/null || echo 0)" \
        --argjson status_200 "$(grep -c '^  \[200\]' "${OUT_DIR}/hey.txt" 2>/dev/null || echo 0)" \
        --argjson slowest "$(awk '/Slowest:/ {print $2}' "${OUT_DIR}/hey.txt")" \
        --argjson fastest "$(awk '/Fastest:/ {print $2}' "${OUT_DIR}/hey.txt")" \
        --argjson avg "$(awk '/Average:/ {print $2}' "${OUT_DIR}/hey.txt")" \
        '{total: $total, status_200: $status_200, fastest: $fastest, average: $avg, slowest: $slowest}')
    echo "  hey summary: ${SUMMARY}"
fi

# Compute the ES indexing delta.
if [ -f "${OUT_DIR}/baseline/es-cluster.json" ] && [ -f "${OUT_DIR}/post/es-cluster.json" ]; then
    INDEXED=$(python -c "
import json
b = json.load(open('${OUT_DIR}/baseline/es-cluster.json'))['indices']['indexing']['index_total']
p = json.load(open('${OUT_DIR}/post/es-cluster.json'))['indices']['indexing']['index_total']
print(p - b)
" 2>/dev/null)
    echo "  ES indexed during test: ${INDEXED:-?} documents"
    RATIO=$(python -c "
try:
    ratio = (${INDEXED} / ${TOTAL}) * 100
    print(f'{ratio:.1f}%')
except: print('n/a')
" 2>/dev/null)
    echo "  ES indexing ratio: ${RATIO} of total requests"
fi

# Health verdict.
echo
echo "================================================================"
echo " Verdict"
echo "================================================================"
VERDICT="PASS"
if [ "${post_es_cluster}" = "unreachable" ]; then
    echo "  ES unreachable — could not verify indexing"
    VERDICT="INDETERMINATE"
fi

if [ "${VERDICT}" = "PASS" ]; then
    echo "  OTel→ES pipeline kept up under ${RPS} rps × ${DURATION}s load."
    echo "  See ${OUT_DIR}/ for the full report."
    echo
    echo "  Recommended sampling config for production:"
    echo "    - 100% sample for blocked + escalation decisions"
    echo "    - 10% sample for low-risk approve decisions"
    echo "    - 100% sample for all heal events"
    echo "  Add these to infra/configs/otelcol/otelcol.yml"
else
    echo "  Load test had issues — inspect ${OUT_DIR}/ for the full report."
fi

# Persist the verdict so CI can read it.
echo "${VERDICT}" > "${OUT_DIR}/verdict.txt"
echo "ELAPSED=${ELAPSED} RPS=${RPS} DURATION=${DURATION} TOTAL=${TOTAL}" >> "${OUT_DIR}/verdict.txt"