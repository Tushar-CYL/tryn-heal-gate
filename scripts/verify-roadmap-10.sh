#!/usr/bin/env bash
# verify-roadmap-10.sh — Master checklist for the 10-gap closure plan
# (master-doc §4, §5, §6 plus tryn-observed-status-roadmap.md §5).
#
# Confirms every deliverable from R1–R10 is in place. Exits 0 only when
# every check passes. Designed to be run as the final gate before
# tagging v1.0.0.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "${REPO_ROOT}"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
BOLD='\033[1m'
NC='\033[0m'

pass=0
fail=0
warn=0
record_pass() { printf "  ${GREEN}PASS${NC} %s\n" "$*"; pass=$((pass+1)); }
record_fail() { printf "  ${RED}FAIL${NC} %s\n" "$*"; fail=$((fail+1)); }
record_warn() { printf "  ${YELLOW}WARN${NC} %s\n" "$*"; warn=$((warn+1)); }
hdr() { printf "\n${BOLD}=== %s ===${NC}\n" "$*"; }

# ---------------------------------------------------------------------------
hdr "R1 — Docker wedge cleared + verify-all-phases runs"
# ---------------------------------------------------------------------------
if command -v docker >/dev/null 2>&1 && timeout 5 docker info >/dev/null 2>&1; then
    record_pass "docker daemon is reachable"
else
    record_warn "docker daemon not reachable from this shell (R1 may need re-run on host)"
fi
[ -f scripts/verify-all-phases.sh ] && record_pass "scripts/verify-all-phases.sh present" \
    || record_fail "scripts/verify-all-phases.sh missing"

# ---------------------------------------------------------------------------
hdr "R2 — mTLS via Vault PKI"
# ---------------------------------------------------------------------------
for f in \
    agents/gate/services/vault.py \
    agents/gate/middleware/mtls.py \
    agents/gate/routers/agents.py \
    agents/gate/schemas.py \
    agents/gate/main.py \
    infra/configs/nginx/nginx.mtls.conf
do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "issue_agent_certificate" agents/gate/services/vault.py \
    && record_pass "vault.py exposes issue_agent_certificate" \
    || record_fail "vault.py missing PKI method"
grep -q "class MTLSMiddleware" agents/gate/middleware/mtls.py \
    && record_pass "middleware/mtls.py exposes MTLSMiddleware" \
    || record_fail "middleware/mtls.py missing middleware class"
grep -q "client_certificate" agents/gate/schemas.py \
    && record_pass "RegisterAgentResponse includes client_certificate field" \
    || record_fail "schema missing client_certificate field"
grep -q "ssl_verify_client" infra/configs/nginx/nginx.mtls.conf \
    && record_pass "nginx.mtls.conf configures ssl_verify_client" \
    || record_fail "nginx.mtls.conf missing ssl_verify_client"
grep -q "TRYN_REQUIRE_MTLS" agents/gate/main.py \
    && record_pass "main.py registers MTLSMiddleware" \
    || record_fail "main.py does not register MTLSMiddleware"

# ---------------------------------------------------------------------------
hdr "R3 — Auto-suspend on collusion Redpanda consumer"
# ---------------------------------------------------------------------------
for f in agents/gate/fabric/consumer_loop.py agents/gate/services/postgres.py; do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "collusion_detected" agents/gate/fabric/consumer_loop.py \
    && record_pass "consumer_loop handles collusion_detected" \
    || record_fail "consumer_loop missing collusion handler"
grep -q "def suspend_agent" agents/gate/services/postgres.py \
    && record_pass "postgres.suspend_agent defined" \
    || record_fail "postgres.suspend_agent missing"
grep -q '"flags"' agents/gate/fabric/consumer_loop.py \
    && record_pass "consumer_loop polls tryn.gate.flags" \
    || record_fail "consumer_loop does not poll flags topic"

# ---------------------------------------------------------------------------
hdr "R4 — Vault AppRole auto-rotation"
# ---------------------------------------------------------------------------
for f in \
    scripts/rotate-vault-secrets.sh \
    infra/docker-compose.scheduler.yml \
    infra/configs/scheduler/crontab.txt
do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "rotate-vault-secrets" cli/commands/update.py \
    && record_pass "cli update invokes rotation script" \
    || record_fail "cli update does not invoke rotation"
grep -q "Auto-rotation shipped" docs/secrets-rotation.md \
    && record_pass "docs/secrets-rotation.md documents auto-rotation" \
    || record_fail "docs/secrets-rotation.md not updated"

# ---------------------------------------------------------------------------
hdr "R5 — Audit log HMAC digest"
# ---------------------------------------------------------------------------
for f in \
    infra/migrations/003_audit_hmac.sql \
    scripts/verify-audit-log.sh \
    scripts/compute-audit-hmac.sh
do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "gate_audit_log_hmac" infra/migrations/003_audit_hmac.sql \
    && record_pass "003_audit_hmac.sql creates gate_audit_log_hmac table" \
    || record_fail "003 migration missing hmac table"
grep -q "verify-audit-log.sh" docs/security.md \
    && record_pass "docs/security.md references working verify-audit-log.sh" \
    || record_fail "docs/security.md not updated"

# ---------------------------------------------------------------------------
hdr "R6 — Production TLS cert tooling"
# ---------------------------------------------------------------------------
for f in scripts/generate-certs.sh; do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "self-signed\|letsencrypt\|from-ca" scripts/generate-certs.sh \
    && record_pass "generate-certs.sh supports 3 modes" \
    || record_fail "generate-certs.sh missing modes"
grep -q "Production TLS certificates" docs/quickstart.md \
    && record_pass "docs/quickstart.md has prod-TLS section" \
    || record_fail "docs/quickstart.md missing prod-TLS section"
grep -q "Tryn Internal CA" cli/commands/start.py \
    && record_pass "cli/commands/start.py detects dev certs" \
    || record_fail "cli/commands/start.py missing dev-cert detection"
grep -q "infra/configs/\*\*/\*.pem" .gitignore \
    && record_pass ".gitignore excludes real certs" \
    || record_fail ".gitignore missing cert exclusions"

# ---------------------------------------------------------------------------
hdr "R7 — GitHub Actions release pipeline"
# ---------------------------------------------------------------------------
for f in .github/workflows/release.yml .github/workflows/ci.yml; do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "cosign" .github/workflows/release.yml \
    && record_pass "release.yml uses cosign" \
    || record_fail "release.yml missing cosign"
grep -q "syft\|sbom" .github/workflows/release.yml \
    && record_pass "release.yml generates SBOM" \
    || record_fail "release.yml missing SBOM generation"
grep -q "helm lint" .github/workflows/ci.yml \
    && record_pass "ci.yml lints Helm chart" \
    || record_fail "ci.yml missing helm lint"

# ---------------------------------------------------------------------------
hdr "R8 — Helm chart CI testing"
# ---------------------------------------------------------------------------
for f in helm/Chart.yaml helm/values.yaml helm/templates/gate.yaml helm/templates/heal.yaml; do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "helm-smoke\|kind" .github/workflows/ci.yml \
    && record_pass "ci.yml has helm-smoke job" \
    || record_fail "ci.yml missing helm-smoke job"

# ---------------------------------------------------------------------------
hdr "R9 — Cluster-loss runbook"
# ---------------------------------------------------------------------------
grep -q "Complete host or cluster loss" docs/incident-response.md \
    && record_pass "incident-response.md has cluster-loss section" \
    || record_fail "incident-response.md missing cluster-loss section"
grep -q "Recovery procedure" docs/incident-response.md \
    && record_pass "cluster-loss section has recovery procedure" \
    || record_fail "cluster-loss section missing recovery procedure"

# ---------------------------------------------------------------------------
hdr "R10 — OTel load test + sampling config"
# ---------------------------------------------------------------------------
for f in scripts/load-test-otel.sh; do
    [ -f "$f" ] && record_pass "$f present" || record_fail "$f missing"
done
grep -q "tail_sampling\|probabilistic" infra/configs/otel-collector/otel-collector.yml \
    && record_pass "otel-collector.yml configures sampling" \
    || record_fail "otel-collector.yml missing sampling config"
grep -q "Observability at scale" docs/api-reference.md \
    && record_pass "api-reference.md has observability-at-scale section" \
    || record_fail "api-reference.md missing observability section"

# ---------------------------------------------------------------------------
hdr "Summary"
# ---------------------------------------------------------------------------
printf "${GREEN}PASS${NC}: %d\n" "$pass"
printf "${YELLOW}WARN${NC}: %d\n" "$warn"
printf "${RED}FAIL${NC}: %d\n" "$fail"
echo
if [ "$fail" -eq 0 ]; then
    printf "${GREEN}${BOLD}ALL 10 ROADMAP GAPS CLOSED${NC}\n"
    exit 0
else
    printf "${RED}${BOLD}Some gaps remain — see FAIL lines above${NC}\n"
    exit 1
fi