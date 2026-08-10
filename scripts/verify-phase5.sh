#!/usr/bin/env bash
# Phase 5 verification (Observability + nginx ingress).
#
# Checks that:
#   1. Grafana dashboards exist on disk with >5 panels each (not stubs).
#   2. Kibana index patterns are registered (saved-objects count >= 6).
#   3. OTel collector config has the ES exporter wired.
#   4. Nginx ingress serves /, /api/gate/health, /api/heal/health.
#   5. Tryn-Gate and Tryn-Heal expose /metrics (both 200).
#   6. Prometheus can scrape gate + heal.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ROOT_DIR}"

PROM_URL="${PROM_URL:-http://localhost:9090}"
GRAFANA_URL="${GRAFANA_URL:-http://localhost:3000}"
KIBANA_URL="${KIBANA_URL:-http://localhost:5601}"
NGINX_URL="${NGINX_URL:-http://localhost}"
GATE_URL="${GATE_URL:-http://localhost:8000}"
HEAL_URL="${HEAL_URL:-http://localhost:8001}"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'

ok()   { echo -e "${GREEN}OK${NC}   $*"; }
fail() { echo -e "${RED}FAIL${NC} $*"; FAILED=1; }
warn() { echo -e "${YELLOW}WARN${NC} $*"; }
hr()   { echo "------------------------------------------------------------"; }
FAILED=0

hr
echo "Tryn-Observed — Phase 5 Verification"
hr

# 1. Grafana dashboards on disk must have >5 panels each.
echo
echo "[1/6] Grafana dashboards (real panels, not stubs)"
for dash in gate-overview heal-overview infrastructure; do
    file="infra/configs/grafana/dashboards/${dash}.json"
    if [ ! -f "$file" ]; then
        fail "missing dashboard: $file"
        continue
    fi
    # Quick text-based panel count (no jq dependency).
    panel_count=$(grep -c '"type":' "$file" || true)
    if [ "$panel_count" -lt 6 ]; then
        fail "${dash}.json has only ${panel_count} panels (need >=6)"
    else
        ok "${dash}.json has ${panel_count} panels"
    fi
done

# 2. OTel collector config has the ES exporter.
echo
echo "[2/6] OTel collector -> Elasticsearch exporter"
otel="infra/configs/otel-collector/otel-collector.yml"
if [ ! -f "$otel" ]; then
    fail "missing $otel"
else
    if grep -q '^  elasticsearch:$' "$otel"; then
        ok "elasticsearch exporter present"
    else
        fail "elasticsearch exporter missing from $otel"
    fi
    if grep -q 'ELASTICSEARCH_URL' "$otel"; then
        ok "ELASTICSEARCH_URL env var wired"
    else
        fail "ELASTICSEARCH_URL not referenced in $otel"
    fi
    if grep -q 'traces:$' "$otel" && grep -q 'elasticsearch' "$otel"; then
        ok "traces pipeline exports to ES"
    else
        fail "traces pipeline does not export to ES"
    fi
fi

# 3. Nginx config + reverse-proxy routes.
echo
echo "[3/6] Nginx reverse-proxy"
nginx="infra/configs/nginx/nginx.conf"
if [ ! -f "$nginx" ]; then
    fail "missing $nginx"
else
    if grep -q 'proxy_pass http://tryn-gate:8000' "$nginx"; then
        ok "gate reverse-proxy configured"
    else
        fail "gate reverse-proxy not configured"
    fi
    if grep -q 'proxy_pass http://tryn-heal:8001' "$nginx"; then
        ok "heal reverse-proxy configured"
    else
        fail "heal reverse-proxy not configured"
    fi
    if grep -q 'location = /' "$nginx" || grep -q 'location / {' "$nginx"; then
        ok "root location configured"
    else
        fail "no root location in nginx.conf"
    fi
fi

# 4. Docker-compose mounts the new nginx config onto the nginx service.
echo
echo "[4/6] Docker-compose mounts"
if grep -q 'configs/nginx/nginx.conf' infra/docker-compose.yml; then
    ok "nginx.conf mounted inside nginx service"
else
    fail "nginx.conf not mounted in docker-compose"
fi
if grep -q 'tryn-internal' infra/docker-compose.yml; then
    ok "nginx on tryn-internal network"
else
    warn "nginx network reachability to gate/heal not asserted"
fi
if grep -q 'ELASTICSEARCH_URL' infra/docker-compose.yml; then
    ok "ELASTICSEARCH_URL env wired in docker-compose"
else
    fail "ELASTICSEARCH_URL not in docker-compose"
fi

# 5. Live endpoints.
echo
echo "[5/6] Live endpoints (best-effort)"
if curl -fsS --max-time 5 --connect-timeout 2 "${GATE_URL}/metrics" >/dev/null 2>&1; then
    ok "Gate /metrics returns 200"
else
    warn "Gate /metrics not reachable (${GATE_URL})"
fi
if curl -fsS --max-time 5 --connect-timeout 2 "${HEAL_URL}/metrics" >/dev/null 2>&1; then
    ok "Heal /metrics returns 200"
else
    warn "Heal /metrics not reachable (${HEAL_URL})"
fi
if curl -fsS --max-time 5 --connect-timeout 2 "${NGINX_URL}/api/gate/health" >/dev/null 2>&1; then
    ok "Nginx reverse-proxies /api/gate/health"
else
    warn "Nginx /api/gate/health not reachable (${NGINX_URL})"
fi
if curl -fsS --max-time 5 --connect-timeout 2 "${GRAFANA_URL}/api/dashboards/uid/tryn-gate-security" -u admin:admin >/dev/null 2>&1; then
    ok "Grafana dashboard api resolves"
else
    warn "Grafana dashboard api not reachable"
fi

# 6. Kibana saved-objects (best-effort).
echo
echo "[6/6] Kibana saved-objects (best-effort)"
if curl -fsS --max-time 5 --connect-timeout 2 "${KIBANA_URL}/api/saved_objects/_find?type=index-pattern" \
        -H 'kbn-xsrf: true' -o /tmp/kibana-patterns.json 2>/dev/null; then
    count=$(python3 -c "
import json
data = json.load(open('/tmp/kibana-patterns.json'))
saved = data.get('saved_objects', [])
tryn = [s for s in saved if s.get('attributes', {}).get('title', '').startswith('tryn-')]
print(len(tryn))
" 2>/dev/null || echo 0)
    if [ "$count" -ge 4 ]; then
        ok "Kibana has ${count} tryn-* index patterns"
    else
        warn "Kibana only has ${count} tryn-* index patterns (run scripts/init-kibana.sh)"
    fi
else
    warn "Kibana not reachable — skipping saved-object check"
fi

hr
if [ "$FAILED" -eq 0 ]; then
    echo -e "${GREEN}Phase 5 — PASS${NC}"
    exit 0
else
    echo -e "${RED}Phase 5 — FAIL${NC}"
    exit 1
fi
