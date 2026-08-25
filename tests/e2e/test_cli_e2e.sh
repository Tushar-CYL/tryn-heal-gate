#!/usr/bin/env bash
# tests/e2e/test_cli_e2e.sh — End-to-end CLI tests (spec §23.6).
#
# Verifies that the `tryn` command works against a live stack:
#   1. `tryn status` shows every service running.
#   2. `tryn logs` returns lines for a service.
#   3. `tryn resetpassword` updates a known password.
#   4. `tryn backup` creates an archive.
#
# Usage: bash tests/e2e/test_cli_e2e.sh
# Exit 0 on all pass, non-zero on first failure.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT"

ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
fail() { printf "  \033[31m✗\033[0m %s\n" "$*"; exit 1; }

# ---------------------------------------------------------------------------
# Pre-flight: tryn must be installed
# ---------------------------------------------------------------------------
command -v tryn >/dev/null 2>&1 || \
  fail "tryn CLI not installed. Run 'pip install -e .' first."

# ---------------------------------------------------------------------------
# 1. tryn status
# ---------------------------------------------------------------------------
printf "[1/4] tryn status ...\n"
if tryn status 2>&1 | grep -q "tryn-gate"; then
  ok "tryn status lists containers"
else
  fail "tryn status didn't list tryn-gate. Output above."
fi

# ---------------------------------------------------------------------------
# 2. tryn logs gate
# ---------------------------------------------------------------------------
printf "[2/4] tryn logs gate ...\n"
if tryn logs tryn-gate 2>&1 | head -5 | grep -q "."; then
  ok "tryn logs returned at least one line"
else
  fail "tryn logs gate returned no output."
fi

# ---------------------------------------------------------------------------
# 3. tryn resetpassword (interactive — feed it answers)
# ---------------------------------------------------------------------------
printf "[3/4] tryn resetpassword ...\n"
# Reset Grafana to a known password; the test then verifies the new
# password works. We do this inside the grafana container so curl -k
# succeeds against the self-signed dev cert.
#
# The reset flow verifies the caller's email against ~/.tryn/config.yml,
# so pull the configured admin email and pass it (plus the target service)
# non-interactively; only the new password + confirmation come over stdin.
NEW_PW="e2e-test-password-$(date +%s)"
ADMIN_EMAIL="$(python -c "import yaml,os;p=os.path.expanduser('~/.tryn/config.yml');print((yaml.safe_load(open(p)) or {}).get('admin',{}).get('email','')) if os.path.exists(p) else print('')" 2>/dev/null)"
printf '%s\n%s\n' "${NEW_PW}" "${NEW_PW}" \
  | tryn resetpassword --email "${ADMIN_EMAIL}" --service grafana >/dev/null 2>&1 \
  || fail "tryn resetpassword failed"

# Verify Grafana accepts the new password.
DOCKER_OUT=$(docker exec tryn-grafana \
  curl -k -s -u "admin:${NEW_PW}" \
  -o /dev/null -w "%{http_code}" \
  https://localhost:3000/api/health 2>/dev/null || echo "000")
if [ "$DOCKER_OUT" = "200" ]; then
  ok "tryn resetpassword rotated Grafana admin password"
else
  fail "Grafana login with the rotated password returned ${DOCKER_OUT} (expected 200)."
fi

# ---------------------------------------------------------------------------
# 4. tryn backup
# ---------------------------------------------------------------------------
printf "[4/4] tryn backup ...\n"
BACKUP_DIR="$(mktemp -d)"
BACKUP_FILE="${BACKUP_DIR}/tryn-backup-e2e.tar.gz"
if tryn backup --output "${BACKUP_FILE}" 2>&1 | grep -q "Backup written"; then
  if [ -f "${BACKUP_FILE}" ] && [ -s "${BACKUP_FILE}" ]; then
    ok "tryn backup wrote a non-empty archive to ${BACKUP_FILE}"
  else
    fail "tryn backup claimed success but ${BACKUP_FILE} is missing or empty."
  fi
else
  fail "tryn backup did not report success."
fi
rm -rf "${BACKUP_DIR}" 2>/dev/null || true

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------
printf "\n\033[1;32mAll CLI E2E tests passed.\033[0m\n"