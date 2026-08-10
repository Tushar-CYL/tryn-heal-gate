#!/usr/bin/env bash
# Security scan — Phase 8 — Tryn-Observed hardening
#
# Runs locally the same checks that .github/workflows/security-scan.yml
# runs in CI. Intended for developers who want to know about vulns
# before pushing.
#
# Idempotent — safe to re-run. Skips checks whose tool isn't installed.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
warn() { printf "  \033[33m!\033[0m %s\n" "$*"; }
fail() { printf "  \033[31m✗\033[0m %s\n" "$*"; exit 1; }
hdr()  { printf "\n\033[1m%s\033[0m\n" "$*"; }

# ---------------------------------------------------------------------------
hdr "[1/4] pip-audit on Python requirements"
# ---------------------------------------------------------------------------
if ! command -v pip-audit >/dev/null 2>&1; then
  warn "pip-audit not installed; install with 'pip install pip-audit'"
else
  for req in agents/gate/requirements.txt agents/heal/requirements.txt; do
    if [ -f "$req" ]; then
      printf "\n--- %s ---\n" "$req"
      if pip-audit -r "$req" --format=columns; then
        ok "$req: no findings"
      else
        warn "$req: findings reported above (non-blocking locally)"
      fi
    fi
  done
fi

# ---------------------------------------------------------------------------
hdr "[2/4] trivy on docker-compose config"
# ---------------------------------------------------------------------------
if ! command -v trivy >/dev/null 2>&1; then
  warn "trivy not installed; install from https://aquasecurity.github.io/trivy/"
else
  if trivy config infra/docker-compose.yml --severity CRITICAL,HIGH \
        --format table --exit-code 1; then
    ok "infra/docker-compose.yml: no critical/high findings"
  else
    warn "infra/docker-compose.yml: findings reported above (non-blocking locally)"
  fi
fi

# ---------------------------------------------------------------------------
hdr "[3/4] TLS configuration sanity"
# ---------------------------------------------------------------------------
if grep -q 'xpack.security.enabled: true' infra/configs/elasticsearch/elasticsearch.yml; then
  ok "Elasticsearch TLS enabled"
else
  fail "Elasticsearch TLS not enabled"
fi

if [ -f infra/configs/kibana/kibana.yml ] && \
   grep -q "ssl:" infra/configs/kibana/kibana.yml && \
   grep -q "enabled: true" infra/configs/kibana/kibana.yml; then
  ok "Kibana TLS enabled"
else
  fail "Kibana TLS not enabled"
fi

if [ -f infra/configs/grafana/grafana.ini ] && \
   grep -q "protocol = https" infra/configs/grafana/grafana.ini; then
  ok "Grafana TLS enabled"
else
  fail "Grafana TLS not enabled"
fi

# ---------------------------------------------------------------------------
hdr "[4/4] Network isolation (host-port audit)"
# ---------------------------------------------------------------------------
internal_services=(postgres redis qdrant redpanda vault opa keycloak)
violations=()
for svc in "${internal_services[@]}"; do
  if grep -A2 "^  ${svc}:" infra/docker-compose.yml | grep -q '^    ports:'; then
    violations+=("$svc")
  fi
done
if [ ${#violations[@]} -gt 0 ]; then
  fail "internal services have host-port mappings: ${violations[*]}"
fi
ok "no host ports on internal services: ${internal_services[*]}"

# TOTP policy
if grep -q 'CONFIGURE_TOTP' infra/configs/keycloak/realm-export.json; then
  ok "Keycloak admin has CONFIGURE_TOTP required action"
else
  fail "Keycloak admin missing CONFIGURE_TOTP"
fi

# Rate-limit middleware
for f in agents/gate/middleware/rate_limit.py agents/heal/middleware/rate_limit.py; do
  [ -f "$f" ] || fail "missing middleware: $f"
done
ok "rate-limit middleware exists in both Gate and Heal"

printf "\n\033[1;32msecurity-scan: PASS\033[0m (findings are warnings, not failures)\n"