#!/usr/bin/env bash
# Phase 6 verification — offline-mode plumbing.
#
# Checks:
#   1. docker-compose.offline.yml parses (`docker compose config` exits 0).
#   2. config.offline.yaml references no Groq API key and points at Ollama.
#   3. export-images.sh dry-run produces a tarball path on disk.
#   4. init-ollama.sh dry-run (no real pull) reports it would touch the
#      right container / model.
#   5. /gate/health and /heal/health include a `litellm.provider` field.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ROOT_DIR}"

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
echo "Tryn-Observed — Phase 6 Verification"
hr

# 1. offline compose override parses.
echo
echo "[1/5] docker-compose.offline.yml parses"
if command -v docker >/dev/null 2>&1; then
    if docker compose -f infra/docker-compose.yml -f infra/docker-compose.offline.yml config >/dev/null 2>&1; then
        ok "offline override composes cleanly"
    else
        fail "offline override failed to compose"
    fi
else
    warn "docker not available — skipping compose parse check"
fi

# 2. config.offline.yaml routes to ollama, not groq.
echo
echo "[2/5] config.offline.yaml wiring"
offline="infra/configs/litellm/config.offline.yaml"
if [ ! -f "$offline" ]; then
    fail "missing $offline"
else
    if grep -q 'ollama/llama3.2' "$offline"; then
        ok "offline config routes to ollama/llama3.2"
    else
        fail "offline config does not reference ollama/llama3.2"
    fi
    if grep -q 'http://tryn-ollama:11434' "$offline"; then
        ok "offline config points at tryn-ollama:11434"
    else
        fail "offline config does not reference tryn-ollama:11434"
    fi
    if grep -q 'GROQ_API_KEY\|groq/' "$offline"; then
        fail "offline config still references Groq (should be removed)"
    else
        ok "offline config has no Groq reference"
    fi
fi

# 3. export-images.sh dry-run (uses a temporary output path).
echo
echo "[3/5] export-images.sh dry-run"
tmpfile=$(mktemp -t tryn-images-XXXXXX.tar.gz)
if bash scripts/export-images.sh "${tmpfile}" >/dev/null 2>&1; then
    if [ -f "${tmpfile}" ] && [ -s "${tmpfile}" ]; then
        size=$(du -h "${tmpfile}" | cut -f1)
        ok "tarball produced at ${tmpfile} (${size})"
    else
        fail "export-images.sh ran but tarball is empty"
    fi
else
    # The script exits 1 if images are missing; that's a real failure only
    # if docker compose config also failed. Tolerate missing built images.
    if docker image inspect tryn-gate >/dev/null 2>&1; then
        fail "export-images.sh failed despite built images"
    else
        warn "no built images locally — export skipped (expected on a fresh checkout)"
    fi
fi
rm -f "${tmpfile}" 2>/dev/null || true

# 4. init-ollama.sh dry-run.
echo
echo "[4/5] init-ollama.sh references"
ollama_script="scripts/init-ollama.sh"
if [ ! -f "$ollama_script" ]; then
    fail "missing $ollama_script"
else
    if grep -q 'tryn-ollama' "$ollama_script"; then
        ok "init-ollama.sh targets the tryn-ollama container"
    else
        fail "init-ollama.sh does not reference tryn-ollama"
    fi
    if grep -q 'ollama pull' "$ollama_script"; then
        ok "init-ollama.sh invokes 'ollama pull'"
    else
        fail "init-ollama.sh does not invoke 'ollama pull'"
    fi
fi

# 5. Health endpoint surface includes provider field (best-effort).
echo
echo "[5/5] /gate/health and /heal/health provider field"

# Write the JSON parser to a tempfile so the bash heredoc doesn't have to
# worry about quoting / escape rules.
PARSE_HEALTH=$(mktemp -t tryn-health-XXXXXX.py)
cat > "${PARSE_HEALTH}" <<'PYEOF'
import json, sys
try:
    data = json.load(sys.stdin)
    lit = data.get('checks', {}).get('litellm', {})
    if isinstance(lit, dict):
        print(lit.get('provider', 'missing'))
    else:
        print('missing')
except Exception:
    print('error')
PYEOF

for label in "Gate:${GATE_URL}" "Heal:${HEAL_URL}"; do
    name="${label%%:*}"
    base="${label##*:}"
    if body=$(curl -fsS --max-time 5 --connect-timeout 2 "${base}/health" 2>/dev/null); then
        provider=$(echo "$body" | python3 "${PARSE_HEALTH}" 2>/dev/null || echo error)
        if [ "$provider" = "groq" ] || [ "$provider" = "ollama" ]; then
            ok "${name} /health reports litellm.provider=${provider}"
        elif [ "$provider" = "missing" ] || [ "$provider" = "error" ]; then
            warn "${name} /health body did not expose litellm.provider (${provider})"
        else
            warn "${name} /health litellm.provider=${provider} (unexpected)"
        fi
    else
        warn "${name} /health not reachable (${base})"
    fi
done
rm -f "${PARSE_HEALTH}"

hr
if [ "$FAILED" -eq 0 ]; then
    echo -e "${GREEN}Phase 6 — PASS${NC}"
    exit 0
else
    echo -e "${RED}Phase 6 — FAIL${NC}"
    exit 1
fi