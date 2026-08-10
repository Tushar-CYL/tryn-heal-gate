#!/usr/bin/env bash
# Phase 8 verifier — Tryn-Observed Hardening & Security
#
# Checks that the Phase 8 hardening shipped:
#   1. Rate-limit middleware in Gate + Heal
#   2. Keycloak TOTP enforced on admin
#   3. Elasticsearch TLS enabled
#   4. Kibana TLS enabled
#   5. Grafana TLS enabled
#   6. Internal services have no host ports
#   7. CI security-scan workflow exists
#   8. Phase 8 docs (security.md, incident-response.md, secrets-rotation.md)
#   9. Phase 8 unit tests under tests/unit/security/
#  10. Compose env wires RATE_LIMIT_PER_MINUTE into Gate + Heal

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE="$REPO_ROOT/infra/docker-compose.yml"
ES_CONF="$REPO_ROOT/infra/configs/elasticsearch/elasticsearch.yml"
KIBANA_CONF="$REPO_ROOT/infra/configs/kibana/kibana.yml"
GRAFANA_CONF="$REPO_ROOT/infra/configs/grafana/grafana.ini"
REALM="$REPO_ROOT/infra/configs/keycloak/realm-export.json"
CI_WORKFLOW="$REPO_ROOT/.github/workflows/security-scan.yml"
DOCS_DIR="$REPO_ROOT/docs"

ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
fail() { printf "  \033[31m✗\033[0m %s\n" "$*"; exit 1; }
hdr()  { printf "\n\033[1m%s\033[0m\n" "$*"; }

# ---------------------------------------------------------------------------
hdr "[1/10] Rate-limit middleware present"
# ---------------------------------------------------------------------------
[ -f "$REPO_ROOT/agents/gate/middleware/rate_limit.py" ] || \
  fail "missing agents/gate/middleware/rate_limit.py"
grep -q "rate_limit_check_headers" "$REPO_ROOT/agents/gate/middleware/rate_limit.py" || \
  fail "Gate middleware does not call rate_limit_check_headers"
[ -f "$REPO_ROOT/agents/heal/middleware/rate_limit.py" ] || \
  fail "missing agents/heal/middleware/rate_limit.py"
grep -q "rate_limit_check_headers" "$REPO_ROOT/agents/heal/middleware/rate_limit.py" || \
  fail "Heal middleware does not call rate_limit_check_headers"
ok "Gate + Heal rate-limit middleware exists, calls rate_limit_check_headers"

# ---------------------------------------------------------------------------
hdr "[2/10] Keycloak TOTP enforced on admin"
# ---------------------------------------------------------------------------
grep -q 'otpPolicyType' "$REALM" || fail "otpPolicyType missing"
grep -q '"totp"' "$REALM" || fail 'otpPolicyType is not "totp"'
grep -q 'CONFIGURE_TOTP' "$REALM" || fail "admin user missing CONFIGURE_TOTP required action"
grep -q 'tryn-admin' "$REALM" || fail "admin user missing tryn-admin role"
ok "Keycloak TOTP policy enabled + admin required action set"

# ---------------------------------------------------------------------------
hdr "[3/10] Elasticsearch TLS enabled"
# ---------------------------------------------------------------------------
grep -q 'xpack.security.enabled: true' "$ES_CONF" || \
  fail "Elasticsearch xpack.security.enabled is not true"
grep -q 'xpack.security.http.ssl:' "$ES_CONF" || \
  fail "Elasticsearch http.ssl block missing"
grep -q 'xpack.security.transport.ssl:' "$ES_CONF" || \
  fail "Elasticsearch transport.ssl block missing"
ok "Elasticsearch TLS enabled (http.ssl + transport.ssl)"

# ---------------------------------------------------------------------------
hdr "[4/10] Kibana TLS enabled"
# ---------------------------------------------------------------------------
[ -f "$KIBANA_CONF" ] || fail "missing kibana.yml"
grep -q "ssl:" "$KIBANA_CONF" || fail "Kibana SSL block missing"
grep -q "enabled: true" "$KIBANA_CONF" || fail "Kibana SSL not enabled"
# Kibana must point at HTTPS ES (whether via elasticsearch.hosts config or
# ELASTICSEARCH_HOSTS env var — both shapes are accepted).
if ! grep -q "https://elasticsearch:9200" "$KIBANA_CONF"; then
  if ! grep -q "ELASTICSEARCH_HOSTS: https://elasticsearch:9200" "$COMPOSE"; then
    fail "Kibana not pointing at https://elasticsearch:9200 (neither config nor env)"
  fi
fi
ok "Kibana TLS enabled (server.ssl + elasticsearch.https)"

# ---------------------------------------------------------------------------
hdr "[5/10] Grafana TLS enabled"
# ---------------------------------------------------------------------------
[ -f "$GRAFANA_CONF" ] || fail "missing grafana.ini"
grep -q "protocol = https" "$GRAFANA_CONF" || fail "Grafana protocol not https"
grep -q "\[security\]" "$GRAFANA_CONF" || fail "Grafana security section missing"
grep -q "cookie_secure = true" "$GRAFANA_CONF" || fail "Grafana cookie_secure not set"
ok "Grafana TLS + security headers configured"

# ---------------------------------------------------------------------------
hdr "[6/10] Internal services have no host ports"
# ---------------------------------------------------------------------------
internal_services=(postgres redis qdrant redpanda vault opa keycloak)
violations=()
for svc in "${internal_services[@]}"; do
  if grep -A2 "^  ${svc}:" "$COMPOSE" | grep -q '^    ports:'; then
    violations+=("$svc")
  fi
done
if [ ${#violations[@]} -gt 0 ]; then
  fail "internal services have host-port mappings: ${violations[*]}"
fi
ok "no host ports on internal services: ${internal_services[*]}"

# ---------------------------------------------------------------------------
hdr "[7/10] CI security-scan workflow exists"
# ---------------------------------------------------------------------------
[ -f "$CI_WORKFLOW" ] || fail "missing .github/workflows/security-scan.yml"
grep -q "pip-audit" "$CI_WORKFLOW" || fail "CI workflow missing pip-audit step"
grep -q "trivy" "$CI_WORKFLOW" || fail "CI workflow missing trivy step"
grep -q "tryn:ratelimit\|rate_limit\|RATE_LIMIT" "$CI_WORKFLOW" || \
  fail "CI workflow missing rate-limit assertion"
ok "CI security-scan workflow includes pip-audit + trivy + rate-limit assertion"

# ---------------------------------------------------------------------------
hdr "[8/10] Phase 8 docs exist"
# ---------------------------------------------------------------------------
for doc in security.md incident-response.md secrets-rotation.md; do
  [ -f "$DOCS_DIR/$doc" ] || fail "missing docs/$doc"
done
ok "docs/security.md, docs/incident-response.md, docs/secrets-rotation.md present"

# ---------------------------------------------------------------------------
hdr "[9/10] Phase 8 unit tests present"
# ---------------------------------------------------------------------------
test_files=(
  test_opa_denies_unknown_resource.py
  test_opa_denies_suspended_agent.py
  test_rate_limit_middleware.py
  test_audit_log_immutability.py
  test_keycloak_totp_required.py
  test_pip_audit_clean.py
  test_network_policy.py
)
for tf in "${test_files[@]}"; do
  [ -f "$REPO_ROOT/tests/unit/security/$tf" ] || fail "missing tests/unit/security/$tf"
done
ok "7 Phase 8 test files present"

# ---------------------------------------------------------------------------
hdr "[10/10] Compose wires RATE_LIMIT_PER_MINUTE into Gate + Heal"
# ---------------------------------------------------------------------------
# Extract each service block (from `^  name:` until the next top-level key).
extract_block() {
  awk -v svc="$1" '
    $0 ~ "^  " svc ":$" { in_block = 1; next }
    in_block && /^[a-zA-Z][a-zA-Z0-9_-]*:$/ { in_block = 0 }
    in_block { print }
  ' "$COMPOSE"
}
for svc in tryn-gate tryn-heal; do
  if ! extract_block "$svc" | grep -q "RATE_LIMIT_PER_MINUTE"; then
    fail "${svc} env does not include RATE_LIMIT_PER_MINUTE"
  fi
done
ok "RATE_LIMIT_PER_MINUTE wired into tryn-gate + tryn-heal"

printf "\n\033[1;32mPhase 8 — PASS\033[0m\n"