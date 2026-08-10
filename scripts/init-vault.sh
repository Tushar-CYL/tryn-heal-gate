#!/usr/bin/env bash
# Initialize HashiCorp Vault for Tryn-Observed (Phase 1).
# In dev mode (Phase 1 default), this script just verifies the root token works
# and enables the engines/policies the platform needs.
#
# For production (non-dev), this would:
#   1. Run operator init (capturing unseal key + root token to .vault-init.txt)
#   2. Unseal
#   3. Enable AppRole auth
#   4. Write tryn-gate policy and create the tryn-gate role
#
# Maps to doc §15.2: Vault init, unseal, AppRole config.

set -euo pipefail

VAULT_URL="${VAULT_ADDR:-http://localhost:8200}"
VAULT_TOKEN="${VAULT_DEV_ROOT_TOKEN_ID:-tryn-dev-root-token}"
CONTAINER="${VAULT_CONTAINER:-tryn-vault}"

echo "Initializing Vault at ${VAULT_URL}..."

# Wait for Vault
RETRIES=30
until docker exec "${CONTAINER}" vault status >/dev/null 2>&1; do
    RETRIES=$((RETRIES - 1))
    if [ "$RETRIES" -le 0 ]; then
        echo "ERROR: Vault not ready after 30 attempts."
        exit 1
    fi
    echo "  waiting for Vault..."
    sleep 2
done

# Check if this is dev mode (already initialized) or prod (needs init)
SEALED=$(docker exec "${CONTAINER}" vault status -format=json 2>/dev/null | python3 -c "import json,sys;print(json.load(sys.stdin).get('sealed', True))" || echo "true")
INITIALIZED=$(docker exec "${CONTAINER}" vault status -format=json 2>/dev/null | python3 -c "import json,sys;print(json.load(sys.stdin).get('initialized', False))" || echo "false")

if [ "$INITIALIZED" = "False" ] || [ "$INITIALIZED" = "false" ]; then
    echo "  [init] Vault is uninitialized — running operator init"
    docker exec "${CONTAINER}" vault operator init \
        -key-shares=1 \
        -key-threshold=1 \
        -format=json > .vault-init.json

    UNSEAL_KEY=$(python3 -c "import json;print(json.load(open('.vault-init.json'))['unseal_keys_b64'][0])")
    ROOT_TOKEN=$(python3 -c "import json;print(json.load(open('.vault-init.json'))['root_token'])")

    # Save for the user
    cat > .vault-init.txt <<EOF
# Tryn-Observed Vault init output
# Generated: $(date)
# KEEP THIS FILE SECRET. GITIGNORED.

Unseal Key: ${UNSEAL_KEY}
Root Token:  ${ROOT_TOKEN}
EOF
    chmod 600 .vault-init.txt

    echo "  [unseal] unsealing with key"
    docker exec "${CONTAINER}" vault operator unseal "${UNSEAL_KEY}" >/dev/null

    VAULT_TOKEN="${ROOT_TOKEN}"
    echo "  -> unsealed; credentials in .vault-init.txt"
else
    echo "  [skip] Vault already initialized"
fi

# Authenticate
echo "  [auth] using root token"
docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    vault token lookup >/dev/null

# Enable required secret/auth engines
for engine in "secrets kv-v2" "auth approle"; do
    name="${engine%% *}"
    type="${engine##* }"
    if docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
        vault secrets list 2>/dev/null | grep -q "^${name}/"; then
        echo "  [skip] ${type} engine '${name}' already enabled"
    else
        echo "  [enable] ${type} engine '${name}'"
        docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
            vault "auth" enable "${type}" 2>/dev/null || \
        docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
            vault secrets enable -path="${name}" "${type}"
    fi
done

# Write a sample policy
echo "  [policy] writing tryn-gate policy"
docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    sh -c "vault policy write tryn-gate - <<EOF
# tryn-gate policy
path \"secret/data/tryn/gate/*\" {
  capabilities = [\"read\", \"list\"]
}
path \"auth/approle/login\" {
  capabilities = [\"create\", \"read\"]
}
EOF"

# Create AppRole
if docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
    vault read auth/approle/role/tryn-gate >/dev/null 2>&1; then
    echo "  [skip] approle 'tryn-gate' already exists"
else
    echo "  [approle] creating tryn-gate role"
    docker exec -e VAULT_TOKEN="${VAULT_TOKEN}" "${CONTAINER}" \
        vault write auth/approle/role/tryn-gate \
        policies=tryn-gate \
        token_ttl=1h
fi

echo
echo "Vault init complete."
echo "  URL:    ${VAULT_URL}"
echo "  Token:  ${VAULT_TOKEN}"
echo "  Engines: kv-v2 at 'secret/', approle at 'auth/'"
echo "  Role:    tryn-gate (TTL 1h)"
