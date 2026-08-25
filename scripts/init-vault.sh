#!/usr/bin/env bash
# Initialize HashiCorp Vault for Tryn-Observed (Production-ready).
#
# This script handles BOTH dev mode (Phase 1 default) AND production mode:
#
# DEV MODE (VAULT_DEV_ROOT_TOKEN_ID set in .env):
#   - Uses static dev root token
#   - Enables KV v2 and AppRole
#   - Creates tryn-gate role
#   - Idempotent, safe to re-run
#
# PRODUCTION MODE (VAULT_DEV_ROOT_TOKEN_ID EMPTY in .env):
#   1. Runs operator init (captures unseal keys + root token to .vault-init.txt)
#   2. Unseals Vault
#   3. Enables KV v2 secret engine at 'secret/'
#   4. Enables AppRole auth method
#   5. Creates AppRole policies and roles for: tryn-gate, tryn-heal, tryn-observer, tryn-litellm
#   6. Generates initial secret-ids for each role and stores them in KV
#   7. Outputs the VAULT_TOKEN (root token) that MUST be added to .env
#
# Usage:
#   bash scripts/init-vault.sh
#
# After production init, copy the Root Token from .vault-init.txt to VAULT_TOKEN
# in your .env file, then restart services so they can authenticate via AppRole.
#
# Maps to doc §15.2: Vault init, unseal, AppRole config.

set -euo pipefail

VAULT_URL="${VAULT_ADDR:-http://localhost:8200}"
VAULT_DEV_TOKEN="${VAULT_DEV_ROOT_TOKEN_ID:-}"
CONTAINER="${VAULT_CONTAINER:-tryn-vault}"

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'

ok()   { echo -e "${GREEN}[ok]${NC}   $*"; }
warn() { echo -e "${YELLOW}[warn]${NC} $*"; }
fail() { echo -e "${RED}[fail]${NC} $*"; exit 1; }

echo "================================================================"
echo " Tryn-Observed — Vault Initialization"
echo " $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo " Container: ${CONTAINER}"
echo " Mode:      $([ -n "$VAULT_DEV_TOKEN" ] && echo "DEV (static root token)" || echo "PRODUCTION (operator init)")"
echo "================================================================"

# ---------------------------------------------------------------------------
# Wait for Vault to be ready
# ---------------------------------------------------------------------------
echo "[1/7] Waiting for Vault..."
RETRIES=30
until docker exec "${CONTAINER}" vault status >/dev/null 2>&1; do
    RETRIES=$((RETRIES - 1))
    if [ "$RETRIES" -le 0 ]; then
        fail "Vault not ready after 30 attempts."
    fi
    echo "  waiting for Vault..."
    sleep 2
done
ok "Vault is ready"

# ---------------------------------------------------------------------------
# Check initialization state
# ---------------------------------------------------------------------------
SEALED=$(docker exec "${CONTAINER}" vault status -format=json 2>/dev/null | python3 -c "import json,sys; print(json.load(sys.stdin).get('sealed', True))" || echo "True")
INITIALIZED=$(docker exec "${CONTAINER}" vault status -format=json 2>/dev/null | python3 -c "import json,sys; print(json.load(sys.stdin).get('initialized', False))" || echo "False")

# ---------------------------------------------------------------------------
# PRODUCTION: Initialize if not already initialized
# ---------------------------------------------------------------------------
VAULT_TOKEN="${VAULT_DEV_TOKEN}"

if [ -z "$VAULT_DEV_TOKEN" ] && { [ "$INITIALIZED" = "False" ] || [ "$INITIALIZED" = "false" ]; }; then
    echo "[2/7] PRODUCTION MODE: Vault is uninitialized — running operator init"

    # Initialize with 3 unseal keys, threshold 2 (production standard)
    docker exec "${CONTAINER}" vault operator init \
        -key-shares=3 \
        -key-threshold=2 \
        -format=json > .vault-init.json

    UNSEAL_KEY_1=$(python3 -c "import json; print(json.load(open('.vault-init.json'))['unseal_keys_b64'][0])")
    UNSEAL_KEY_2=$(python3 -c "import json; print(json.load(open('.vault-init.json'))['unseal_keys_b64'][1])")
    ROOT_TOKEN=$(python3 -c "import json; print(json.load(open('.vault-init.json'))['root_token'])")

    # Save for the user (GITIGNORED)
    cat > .vault-init.txt <<EOF
# Tryn-Observed Vault init output
# Generated: $(date -u +%Y-%m-%dT%H:%M:%SZ)
# KEEP THIS FILE SECRET. GITIGNORED.
# Distribute unseal keys to 3 operators; any 2 can unseal.

Unseal Key 1: ${UNSEAL_KEY_1}
Unseal Key 2: ${UNSEAL_KEY_2}
Unseal Key 3: $(python3 -c "import json; print(json.load(open('.vault-init.json'))['unseal_keys_b64'][2])")
Root Token:   ${ROOT_TOKEN}
EOF
    chmod 600 .vault-init.txt

    # Unseal with 2 keys
    echo "  [unseal] unsealing with key 1"
    docker exec "${CONTAINER}" vault operator unseal "${UNSEAL_KEY_1}" >/dev/null
    echo "  [unseal] unsealing with key 2"
    docker exec "${CONTAINER}" vault operator unseal "${UNSEAL_KEY_2}" >/dev/null

    VAULT_TOKEN="${ROOT_TOKEN}"
    ok "Vault initialized and unsealed; credentials in .vault-init.txt"
    warn "IMPORTANT: Copy the Root Token to VAULT_TOKEN in your .env file"

elif [ -n "$VAULT_DEV_TOKEN" ]; then
    echo "[2/7] DEV MODE: Using static root token"
    ok "Dev token configured"
else
    echo "[2/7] Vault already initialized"
    # In production, we need a root token to proceed. It should be in VAULT_TOKEN env var
    if [ -z "${VAULT_TOKEN:-}" ]; then
        # Try to read from .vault-init.txt
        if [ -f .vault-init.txt ]; then
            VAULT_TOKEN=$(grep '^Root Token:' .vault-init.txt | sed 's/Root Token: *//')
            echo "  [info] Read root token from .vault-init.txt"
        else
            warn "VAULT_TOKEN not set — you'll need to provide a root token to continue"
        fi
    fi
    ok "Using existing initialization"
fi

# ---------------------------------------------------------------------------
# Authenticate
# ---------------------------------------------------------------------------
if [ -z "${VAULT_TOKEN:-}" ]; then
    fail "VAULT_TOKEN is empty — cannot proceed"
fi
echo "[3/7] Authenticating with root token..."
docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    vault token lookup >/dev/null
ok "Authentication successful"

# ---------------------------------------------------------------------------
# Enable secret/auth engines
# ---------------------------------------------------------------------------
echo "[4/7] Enabling secret/auth engines..."

# KV v2 secret engine at secret/ (idempotent).
if docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    vault secrets list 2>/dev/null | grep -q "^secret/"; then
    ok "Secret engine 'secret/' (kv-v2) already enabled"
else
    echo "  [enable] kv-v2 secret engine at 'secret/'"
    docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
        vault secrets enable -path=secret kv-v2
    ok "Enabled kv-v2 secret engine at 'secret/'"
fi

# AppRole auth method (idempotent). Auth methods live under `vault auth list`,
# NOT `vault secrets list`.
if docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    vault auth list 2>/dev/null | grep -q "^approle/"; then
    ok "Auth method 'approle/' already enabled"
else
    echo "  [enable] approle auth method"
    docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
        vault auth enable approle
    ok "Enabled approle auth method"
fi

# ---------------------------------------------------------------------------
# Write policies for each AppRole
# ---------------------------------------------------------------------------
echo "[5/7] Writing AppRole policies..."

# tryn-gate policy
docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    sh -c "vault policy write tryn-gate - <<'EOF'
# tryn-gate policy
path \"secret/data/tryn/gate/*\" {
  capabilities = [\"read\", \"list\"]
}
path \"auth/approle/login\" {
  capabilities = [\"create\", \"read\"]
}
path \"pki/issue/*\" {
  capabilities = [\"create\", \"read\"]
}
EOF"
ok "Policy 'tryn-gate' written"

# tryn-heal policy
docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    sh -c "vault policy write tryn-heal - <<'EOF'
# tryn-heal policy
path \"secret/data/tryn/heal/*\" {
  capabilities = [\"read\", \"list\"]
}
path \"auth/approle/login\" {
  capabilities = [\"create\", \"read\"]
}
path \"pki/issue/*\" {
  capabilities = [\"create\", \"read\"]
}
EOF"
ok "Policy 'tryn-heal' written"

# tryn-observer policy
docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    sh -c "vault policy write tryn-observer - <<'EOF'
# tryn-observer policy
path \"secret/data/tryn/observer/*\" {
  capabilities = [\"read\", \"list\"]
}
path \"auth/approle/login\" {
  capabilities = [\"create\", \"read\"]
}
EOF"
ok "Policy 'tryn-observer' written"

# tryn-litellm policy
docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    sh -c "vault policy write tryn-litellm - <<'EOF'
# tryn-litellm policy
path \"secret/data/tryn/litellm/*\" {
  capabilities = [\"read\", \"list\"]
}
path \"auth/approle/login\" {
  capabilities = [\"create\", \"read\"]
}
EOF"
ok "Policy 'tryn-litellm' written"

# ---------------------------------------------------------------------------
# Create AppRoles
# ---------------------------------------------------------------------------
echo "[6/7] Creating AppRoles..."
for role in tryn-gate tryn-heal tryn-observer tryn-litellm; do
    if docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
        vault read auth/approle/role/${role} >/dev/null 2>&1; then
        ok "AppRole '${role}' already exists"
    else
        echo "  [approle] creating ${role}"
        docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
            vault write auth/approle/role/${role} \
            policies=${role} \
            token_ttl=1h \
            token_max_ttl=24h \
            bind_secret_id=true \
            secret_id_ttl=0 \
            secret_id_num_uses=0
        ok "AppRole '${role}' created (TTL 1h, max 24h)"
    fi
done

# ---------------------------------------------------------------------------
# Generate initial secret-ids and store in KV
# ---------------------------------------------------------------------------
echo "[7/7] Generating initial secret-ids for each role..."
for role in tryn-gate tryn-heal tryn-observer tryn-litellm; do
    # Get role-id
    ROLE_ID=$(docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
        vault read -format=json auth/approle/role/${role}/role-id 2>/dev/null \
        | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['role_id'])" 2>/dev/null)

    # Generate secret-id
    SECRET_ID=$(docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
        vault write -f -format=json auth/approle/role/${role}/secret-id 2>/dev/null \
        | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['secret_id'])" 2>/dev/null)

    if [ -n "$ROLE_ID" ] && [ -n "$SECRET_ID" ]; then
        # Store in KV for the rotation script to pick up
        docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
            vault kv put secret/tryn/${role}/rotation \
            role_id="${ROLE_ID}" \
            secret_id="${SECRET_ID}" \
            rotated_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" >/dev/null
        ok "Role ${role}: role_id stored, initial secret_id generated and staged"
    else
        warn "Role ${role}: failed to generate secret-id"
    fi
done

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo
echo "================================================================"
echo -e "${GREEN}Vault initialization complete${NC}"
echo "================================================================"
echo "  URL:     ${VAULT_URL}"
echo "  Engines: KV v2 at 'secret/', AppRole at 'auth/'"
echo "  Roles:   tryn-gate, tryn-heal, tryn-observer, tryn-litellm (TTL 1h)"
echo
if [ -z "$VAULT_DEV_TOKEN" ]; then
    echo -e "${YELLOW}PRODUCTION NEXT STEPS:${NC}"
    echo "  1. Copy the Root Token from .vault-init.txt"
    echo "  2. Set VAULT_TOKEN=<root-token> in your .env"
    echo "  3. Distribute unseal keys to 3 operators (any 2 can unseal)"
    echo "  4. Run the rotation script weekly: bash scripts/rotate-vault-secrets.sh"
    echo "  5. Restart Gate/Heal/LiteLLM so they pick up AppRole credentials"
else
    echo "  Dev mode: VAULT_DEV_ROOT_TOKEN_ID used as static token"
fi
echo