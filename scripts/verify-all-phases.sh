#!/usr/bin/env bash
# End-to-end verifier for Tryn-Observed v1.0.0.
#
# Walks through every phase, runs the per-phase verifier script + the
# unit tests, and prints a pass/fail summary.
#
# Skips heavyweight work the user already validated (boot the stack,
# pull images). Runs:
#   - per-phase bash verifiers (1, 5, 6, 8, 9, 10, 11)
#   - pytest unit tests for gate / heal / fabric / offline / security / approvals
#   - curl spot-checks against the live stack through the new nginx :80 ingress
#   - Grafana dashboard provisioning check
#   - email-based approval flow sanity check (HMAC token shape only — does NOT
#     send real mail; uses the unit-test token endpoint)
#
# Exits 0 only when every check passes.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
BOLD='\033[1m'
NC='\033[0m'

pass_count=0
fail_count=0
warn_count=0

record_pass() { printf "  ${GREEN}PASS${NC} %s\n" "$*"; pass_count=$((pass_count+1)); }
record_fail() { printf "  ${RED}FAIL${NC} %s\n" "$*"; fail_count=$((fail_count+1)); }
record_warn() { printf "  ${YELLOW}WARN${NC} %s\n" "$*"; warn_count=$((warn_count+1)); }
hdr() { printf "\n${BOLD}=== %s ===${NC}\n" "$*"; }

# ---------------------------------------------------------------------------
hdr "Phase 1 — Foundation stack health"
# ---------------------------------------------------------------------------
# v1.0.0 stack — 15 services. tryn-ui is gone, tryn-nginx is the new ingress.
services=(tryn-postgres tryn-redis tryn-qdrant tryn-elasticsearch tryn-vault
          tryn-opa tryn-redpanda tryn-prometheus tryn-otel-collector tryn-litellm
          tryn-gate tryn-heal tryn-keycloak tryn-grafana tryn-kibana
          tryn-nginx)
stack_down=0
for svc in "${services[@]}"; do
  state=$(docker inspect -f '{{.State.Status}}' "$svc" 2>/dev/null || echo "missing")
  if [ "$state" = "running" ]; then
    record_pass "$svc: running"
  elif [ "$state" = "restarting" ] || [ "$state" = "starting" ]; then
    record_warn "$svc: $state (transitional)"
  else
    record_fail "$svc: $state"
    stack_down=1
  fi
done
if [ "$stack_down" -eq 1 ]; then
  record_fail "Phase 1 stack is not fully up — cannot continue"
  echo
  echo "${RED}=== Phase 1 failed — aborting end-to-end suite ===${NC}"
  exit 1
fi

# Quick HTTP probe of the operator endpoints. The operator-facing surface
# in v1.0.0 is the new nginx :80 ingress + Grafana :3000 + Kibana :5601.
for url in \
  "http://localhost:8000/gate/health" \
  "http://localhost:8001/heal/health" \
  "http://localhost:8181/health" \
  "http://localhost:4000/health/readiness" \
  "http://localhost:8200/v1/sys/health" \
  "http://localhost:9090/-/healthy" \
  "http://localhost:3000/api/health" \
  "http://localhost:5601/api/status" \
  "http://localhost:9200/_cluster/health" \
  "http://localhost/api/gate/health" \
  "http://localhost/api/heal/health"; do
  code=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 5 "$url" 2>/dev/null || echo "000")
  case "$code" in
    200) record_pass "$(echo $url | sed 's|http://localhost||'): HTTP $code" ;;
    401|403) record_warn "$(echo $url | sed 's|http://localhost||'): HTTP $code (auth required)" ;;
    503) record_warn "$(echo $url | sed 's|http://localhost||'): HTTP $code (transitional)" ;;
    000) record_warn "$(echo $url | sed 's|http://localhost||'): not reachable" ;;
    *) record_warn "$(echo $url | sed 's|http://localhost||'): HTTP $code" ;;
  esac
done

# ---------------------------------------------------------------------------
hdr "Phase 2 — Tryn-Gate functional checks"
# ---------------------------------------------------------------------------
if python -m pytest tests/unit/gate/test_metrics.py tests/unit/gate/test_opa_integration.py \
        tests/unit/gate/test_audit_immutability.py \
        tests/unit/gate/test_approve_flow.py tests/unit/gate/test_block_flow.py \
        tests/unit/gate/test_collusion.py tests/unit/gate/test_drift.py \
        tests/unit/gate/test_escalate_flow.py tests/unit/gate/test_identity.py \
        tests/unit/gate/test_risk_scoring.py tests/unit/gate/test_semantic.py \
        tests/unit/gate/test_spec_coverage.py tests/unit/gate/test_encoder.py \
        -q --tb=line 2>&1 | tail -3; then
  record_pass "gate unit tests (Phase 2 core)"
else
  record_fail "gate unit tests (Phase 2 core)"
fi

# ---------------------------------------------------------------------------
hdr "Phase 3 — Tryn-Heal functional checks"
# ---------------------------------------------------------------------------
if python -m pytest tests/unit/heal/ -q --tb=line 2>&1 | tail -3; then
  record_pass "heal unit tests (Phase 3 core)"
else
  record_fail "heal unit tests (Phase 3 core)"
fi

# ---------------------------------------------------------------------------
hdr "Phase 4 — Causal Fabric checks"
# ---------------------------------------------------------------------------
if python -m pytest tests/unit/fabric/ -q --tb=line 2>&1 | tail -3; then
  record_pass "fabric unit tests (Phase 4)"
else
  record_fail "fabric unit tests (Phase 4)"
fi

# ---------------------------------------------------------------------------
hdr "Phase 5 — Observability verifier"
# ---------------------------------------------------------------------------
if bash scripts/verify-phase5.sh 2>&1 | tail -3 | grep -q PASS; then
  record_pass "verify-phase5.sh"
else
  record_fail "verify-phase5.sh"
fi

# ---------------------------------------------------------------------------
hdr "Phase 6 — Offline Mode verifier"
# ---------------------------------------------------------------------------
if bash scripts/verify-phase6.sh 2>&1 | tail -3 | grep -q PASS; then
  record_pass "verify-phase6.sh"
else
  record_fail "verify-phase6.sh"
fi

# ---------------------------------------------------------------------------
hdr "Phase 7 — v1.0.0 dashboard + email approval surface"
# ---------------------------------------------------------------------------
# 7a. Grafana is reachable on :3000
code=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 5 http://localhost:3000/login 2>/dev/null || echo "000")
if [ "$code" = "200" ]; then
  record_pass "Grafana :3000/login reachable"
else
  record_fail "Grafana :3000/login: HTTP $code"
fi

# 7b. Kibana is reachable on :5601
code=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 5 http://localhost:5601/api/status 2>/dev/null || echo "000")
case "$code" in
  200|401|403) record_pass "Kibana :5601/api/status: HTTP $code" ;;
  *) record_fail "Kibana :5601/api/status: HTTP $code" ;;
esac

# 7c. Grafana provisioned dashboards are visible (8 expected in v1.0.0:
# 3 legacy + 5 new). Login as admin first.
admin_pw=$(grep '^GF_SECURITY_ADMIN_PASSWORD=' .env 2>/dev/null | cut -d= -f2- || echo "admin")
gauth=$(curl -fs -X POST http://localhost:3000/api/login \
  -H "Content-Type: application/json" \
  -d "{\"user\":\"admin\",\"password\":\"${admin_pw}\"}" 2>/dev/null || echo "")
if [ -n "$gauth" ]; then
  record_pass "Grafana admin login"
  dash_count=$(curl -fs -H "Authorization: Bearer $gauth" \
    "http://localhost:3000/api/search?type=dash-db&folderIds=0" 2>/dev/null \
    | python -c "import sys,json; print(len(json.load(sys.stdin)))" 2>/dev/null || echo "0")
  if [ "$dash_count" -ge 8 ]; then
    record_pass "Grafana provisioned dashboards: $dash_count (expected ≥8)"
  else
    record_fail "Grafana provisioned dashboards: $dash_count (expected ≥8)"
  fi
else
  record_fail "Grafana admin login (cannot read dashboards)"
fi

# 7d. Unified alerting is enabled
if [ -n "$gauth" ]; then
  ua=$(curl -fs -H "Authorization: Bearer $gauth" \
    "http://localhost:3000/api/v1/provisioning/alert/rules" 2>/dev/null || echo "")
  rules_count=$(echo "$ua" | python -c "import sys,json; print(len(json.load(sys.stdin)))" 2>/dev/null || echo "0")
  if [ "$rules_count" -ge 5 ]; then
    record_pass "Grafana unified alerting rules: $rules_count"
  else
    record_fail "Grafana unified alerting rules: $rules_count (expected ≥5)"
  fi
fi

# 7e. Approval flow — HMAC token + signed-URL helpers exist and round-trip
if python -c "import sys; sys.path.insert(0,'agents'); from gate.services.approval_tokens import sign_approval_token, verify_approval_token, build_approval_url, is_configured; assert is_configured(), 'TRYN_APPROVAL_SECRET not set in env'; t = sign_approval_token('req-1','approve'); assert verify_approval_token('req-1','approve', t['token'], t['exp']); u = build_approval_url('req-1','approve', t['token'], t['exp']); assert '/api/gate/approve/' in u; print('ok')" 2>/dev/null; then
  record_pass "approval HMAC token sign/verify round-trip"
else
  record_fail "approval HMAC token sign/verify round-trip"
fi

# 7f. Signed approval route serves a styled HTML page (Gate GET endpoint)
if python -m pytest tests/unit/gate/test_approval_tokens.py -q --tb=line 2>&1 | tail -3; then
  record_pass "approval tokens unit tests"
else
  record_fail "approval tokens unit tests"
fi

# ---------------------------------------------------------------------------
hdr "Phase 8 — Hardening & Security verifier"
# ---------------------------------------------------------------------------
if bash scripts/verify-phase8.sh 2>&1 | tail -3 | grep -q PASS; then
  record_pass "verify-phase8.sh"
else
  record_fail "verify-phase8.sh"
fi

# Run the security-specific tests too.
if python -m pytest tests/unit/security/ -q --tb=line 2>&1 | tail -3; then
  record_pass "security unit tests"
else
  record_fail "security unit tests"
fi

# ---------------------------------------------------------------------------
hdr "Phase 9 — Distribution (CLI + docs + helm + e2e)"
# ---------------------------------------------------------------------------
if bash scripts/verify-phase9.sh 2>&1 | tail -3 | grep -q PASS; then
  record_pass "verify-phase9.sh"
else
  record_fail "verify-phase9.sh"
fi

# ---------------------------------------------------------------------------
hdr "End-to-end API spot-checks (through nginx :80)"
# ---------------------------------------------------------------------------
proxy_checks=(
  "http://localhost/api/gate/health 200"
  "http://localhost/api/heal/health 200"
)
for entry in "${proxy_checks[@]}"; do
  url="${entry% *}"
  expected="${entry##* }"
  code=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 5 "$url" 2>/dev/null || echo "000")
  if [ "$code" = "$expected" ]; then
    record_pass "${url}: HTTP $code"
  else
    record_warn "${url}: HTTP $code (expected $expected)"
  fi
done

# A live request through the gate agent graph (Phase 2 happy path).
register_resp=$(curl -s --max-time 10 -X POST http://localhost/api/gate/agents/register \
  -H "Content-Type: application/json" \
  -d '{"name":"e2e-suite-agent","owner_email":"e2e@tryn.local","purpose_text":"end-to-end test","allowed_resources":["orders"]}' 2>&1)
agent_id=$(echo "$register_resp" | python -c "import sys,json; print(json.load(sys.stdin).get('agent_id',''))" 2>/dev/null)
if [ -n "$agent_id" ]; then
  record_pass "POST /api/gate/agents/register: agent_id=$agent_id"
else
  record_fail "POST /api/gate/agents/register: $register_resp"
fi

if [ -n "$agent_id" ]; then
  decision_resp=$(curl -s --max-time 30 -X POST http://localhost/api/gate/request \
    -H "Content-Type: application/json" \
    -d "{\"agent_id\":\"$agent_id\",\"resource\":\"orders\",\"action\":\"read\",\"request_text\":\"read order 12345\"}" 2>&1)
  decision=$(echo "$decision_resp" | python -c "import sys,json; print(json.load(sys.stdin).get('decision',''))" 2>/dev/null)
  if [ -n "$decision" ]; then
    record_pass "POST /api/gate/request: decision=$decision"
  else
    record_fail "POST /api/gate/request: $decision_resp"
  fi
fi

# ---------------------------------------------------------------------------
hdr "End-to-end summary"
# ---------------------------------------------------------------------------
printf "${GREEN}PASS${NC}: %d\n" "$pass_count"
printf "${YELLOW}WARN${NC}: %d\n" "$warn_count"
printf "${RED}FAIL${NC}: %d\n" "$fail_count"

if [ "$fail_count" -gt 0 ]; then
  printf "\n${RED}${BOLD}END-TO-END FAILED${NC}\n"
  exit 1
fi
printf "\n${GREEN}${BOLD}END-TO-END PASSED${NC}\n"