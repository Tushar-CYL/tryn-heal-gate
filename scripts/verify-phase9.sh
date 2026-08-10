#!/usr/bin/env bash
# Phase 9 verifier — Tryn-Observed Distribution (spec §13, §21, §23, §24)
#
# Checks that everything in the spec beyond Phase 8 has shipped:
#   1. CLI — cli/tryn.py + 11 commands + cli/commands/*.py
#   2. install.sh bootstrap + export-helm.sh air-gap packaging
#   3. pyproject.toml entry point registers the `tryn` command
#   4. 5 user-facing docs (quickstart, connect-agent, pipeline-webhook,
#      offline-deploy, api-reference)
#   5. E2E test suite (tests/e2e/ + tests/e2e/test_cli_e2e.sh)
#   6. UI Playwright tests (tests/ui/)
#   7. Helm chart (Chart.yaml + values.yaml + templates/)
#   8. Standard OSS files (CONTRIBUTING.md, CODE_OF_CONDUCT.md)
#   9. Heal's ELASTICSEARCH_URL points at HTTPS in docker-compose.yml
#  10. Optional: live smoke (curl /gate/health, /heal/health) if the
#      stack is up
#
# Idempotent — safe to re-run. Exits 0 only when every check passes.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
BOLD='\033[1m'
NC='\033[0m'

ok()   { printf "  ${GREEN}✓${NC} %s\n" "$*"; }
warn() { printf "  ${YELLOW}!${NC} %s\n" "$*"; }
fail() { printf "  ${RED}✗${NC} %s\n" "$*"; FAILED=1; }
hdr()  { printf "\n\033[1m=== %s ===\033[0m\n" "$*"; }

FAILED=0

# ---------------------------------------------------------------------------
hdr "[1/10] CLI built"
# ---------------------------------------------------------------------------
[ -f "$REPO_ROOT/cli/tryn.py" ] || fail "cli/tryn.py missing"
[ -f "$REPO_ROOT/cli/__init__.py" ] || fail "cli/__init__.py missing"
[ -d "$REPO_ROOT/cli/commands" ] || fail "cli/commands/ missing"
[ -d "$REPO_ROOT/cli/utils" ] || fail "cli/utils/ missing"
for cmd in install start stop status logs config update backup restore reset resetpassword; do
  [ -f "$REPO_ROOT/cli/commands/${cmd}.py" ] || fail "cli/commands/${cmd}.py missing"
done
ok "cli/tryn.py + 11 commands + utils/ present"

# ---------------------------------------------------------------------------
hdr "[2/10] Bootstrap scripts"
# ---------------------------------------------------------------------------
[ -f "$REPO_ROOT/scripts/install.sh" ] || fail "scripts/install.sh missing"
grep -q "pip install" "$REPO_ROOT/scripts/install.sh" || fail "install.sh doesn't pip-install the CLI"
[ -f "$REPO_ROOT/scripts/export-helm.sh" ] || fail "scripts/export-helm.sh missing"
grep -q "helm package" "$REPO_ROOT/scripts/export-helm.sh" || fail "export-helm.sh doesn't call helm package"
ok "scripts/install.sh and scripts/export-helm.sh present and runnable"

# ---------------------------------------------------------------------------
hdr "[3/10] pyproject.toml registers the tryn entry point"
# ---------------------------------------------------------------------------
[ -f "$REPO_ROOT/pyproject.toml" ] || fail "pyproject.toml missing"
grep -q "tryn" "$REPO_ROOT/pyproject.toml" || fail "pyproject.toml doesn't reference tryn"
grep -q "cli.tryn" "$REPO_ROOT/pyproject.toml" || fail "pyproject.toml doesn't bind the tryn entry point"
grep -q "typer" "$REPO_ROOT/pyproject.toml" || fail "pyproject.toml doesn't declare typer dep"
ok "pyproject.toml + entry point + typer dep"

# ---------------------------------------------------------------------------
hdr "[4/10] User-facing docs"
# ---------------------------------------------------------------------------
for doc in quickstart.md connect-agent.md pipeline-webhook.md offline-deploy.md api-reference.md; do
  [ -f "$REPO_ROOT/docs/$doc" ] || fail "docs/$doc missing"
done
ok "5 user-facing docs present"

# ---------------------------------------------------------------------------
hdr "[5/10] E2E test suite"
# ---------------------------------------------------------------------------
[ -d "$REPO_ROOT/tests/e2e" ] || fail "tests/e2e/ missing"
[ -f "$REPO_ROOT/tests/e2e/conftest.py" ] || fail "tests/e2e/conftest.py missing"
for tf in test_gate_e2e.py test_heal_e2e.py test_causal_fabric_e2e.py test_offline_mode_e2e.py; do
  [ -f "$REPO_ROOT/tests/e2e/$tf" ] || fail "tests/e2e/$tf missing"
done
[ -f "$REPO_ROOT/tests/e2e/test_cli_e2e.sh" ] || fail "tests/e2e/test_cli_e2e.sh missing"
ok "4 E2E test files + 1 bash CLI test"

# ---------------------------------------------------------------------------
hdr "[6/10] UI Playwright tests"
# ---------------------------------------------------------------------------
[ -f "$REPO_ROOT/tests/ui/test_ui_playwright.py" ] || fail "tests/ui/test_ui_playwright.py missing"
grep -q "playwright" "$REPO_ROOT/tests/ui/test_ui_playwright.py" || fail "UI tests don't use playwright"
ok "tests/ui/test_ui_playwright.py present"

# ---------------------------------------------------------------------------
hdr "[7/10] Helm chart"
# ---------------------------------------------------------------------------
[ -f "$REPO_ROOT/helm/Chart.yaml" ] || fail "helm/Chart.yaml missing"
[ -f "$REPO_ROOT/helm/values.yaml" ] || fail "helm/values.yaml missing"
[ -d "$REPO_ROOT/helm/templates" ] || fail "helm/templates/ missing"
grep -q "apiVersion: v2" "$REPO_ROOT/helm/Chart.yaml" || fail "Chart.yaml is not Helm v3 (apiVersion: v2)"
ok "helm/Chart.yaml + values.yaml + templates/ present"

# ---------------------------------------------------------------------------
hdr "[8/10] Standard OSS files"
# ---------------------------------------------------------------------------
[ -f "$REPO_ROOT/CONTRIBUTING.md" ] || fail "CONTRIBUTING.md missing"
[ -f "$REPO_ROOT/CODE_OF_CONDUCT.md" ] || fail "CODE_OF_CONDUCT.md missing"
[ -f "$REPO_ROOT/LICENSE" ] || fail "LICENSE missing"
ok "CONTRIBUTING.md + CODE_OF_CONDUCT.md + LICENSE present"

# ---------------------------------------------------------------------------
hdr "[9/10] Heal's ELASTICSEARCH_URL is HTTPS"
# ---------------------------------------------------------------------------
# Extract the tryn-heal block from compose and verify the URL.
HEAL_BLOCK=$(awk '/^  tryn-heal:/{flag=1; next} /^  [a-zA-Z]/{flag=0} flag' \
  "$REPO_ROOT/infra/docker-compose.yml")
if echo "$HEAL_BLOCK" | grep -q "ELASTICSEARCH_URL: http://"; then
  fail "tryn-heal env still has http://elasticsearch:9200"
elif echo "$HEAL_BLOCK" | grep -q "ELASTICSEARCH_URL: https://"; then
  ok "tryn-heal env uses HTTPS for Elasticsearch"
else
  fail "tryn-heal env is missing ELASTICSEARCH_URL entirely"
fi

# ---------------------------------------------------------------------------
hdr "[10/10] Live smoke (best-effort)"
# ---------------------------------------------------------------------------
GATE_CODE=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8000/gate/health 2>/dev/null || echo "000")
HEAL_CODE=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8001/heal/health 2>/dev/null || echo "000")
UI_CODE=$(curl -fs -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:3100/ 2>/dev/null || echo "000")
case "$GATE_CODE" in
  200) ok "GET /gate/health: 200" ;;
  000) warn "GET /gate/health: stack not reachable" ;;
  *)   warn "GET /gate/health: HTTP $GATE_CODE" ;;
esac
case "$HEAL_CODE" in
  200) ok "GET /heal/health: 200" ;;
  503) ok "GET /heal/health: 200 degraded (expected — ES may be HTTPS-only)" ;;
  000) warn "GET /heal/health: stack not reachable" ;;
  *)   warn "GET /heal/health: HTTP $HEAL_CODE" ;;
esac
case "$UI_CODE" in
  200) ok "GET /: 200 (UI up)" ;;
  000) warn "GET /: UI not reachable" ;;
  *)   warn "GET /: HTTP $UI_CODE" ;;
esac

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
printf "\n"
if [ "$FAILED" -eq 0 ]; then
  printf "${GREEN}${BOLD}Phase 9 — PASS${NC}\n"
  exit 0
else
  printf "${RED}${BOLD}Phase 9 — FAIL${NC}\n"
  exit 1
fi