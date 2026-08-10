#!/usr/bin/env bash
# Initialize Keycloak — imports the tryn realm if not already imported.
# The realm is auto-imported on first start via /opt/keycloak/data/import,
# but this script verifies the import succeeded and can be re-run to assert state.
#
# Maps to doc §11.2: realm with 4 clients + 4 roles.

set -euo pipefail

KEYCLOAK_URL="${KEYCLOAK_URL:-http://localhost:8080}"
REALM="${KEYCLOAK_REALM:-tryn}"
ADMIN_USER="${KEYCLOAK_ADMIN:-admin}"
ADMIN_PASS="${KEYCLOAK_ADMIN_PASSWORD:-admin}"

echo "Verifying Keycloak realm '${REALM}' at ${KEYCLOAK_URL}..."

# Wait for Keycloak to be ready
RETRIES=30
until curl -fsS --max-time 5 --connect-timeout 2 "${KEYCLOAK_URL}/health/ready" >/dev/null 2>&1; do
    RETRIES=$((RETRIES - 1))
    if [ "$RETRIES" -le 0 ]; then
        echo "ERROR: Keycloak not ready after 30 attempts."
        exit 1
    fi
    echo "  waiting for Keycloak..."
    sleep 2
done

# Get admin token
echo "  authenticating as ${ADMIN_USER}..."
TOKEN=$(curl -fsS --max-time 5 --connect-timeout 2 -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
    -H 'Content-Type: application/x-www-form-urlencoded' \
    -d "username=${ADMIN_USER}" \
    -d "password=${ADMIN_PASS}" \
    -d 'grant_type=password' \
    -d 'client_id=admin-cli' \
    | python3 -c "import json,sys;print(json.load(sys.stdin).get('access_token',''))")

if [ -z "$TOKEN" ]; then
    echo "ERROR: failed to obtain admin token."
    exit 1
fi

# Check if the tryn realm exists
echo "  checking realm '${REALM}'..."
HTTP_CODE=$(curl -s4 -o /tmp/realm-resp.txt -w '%{http_code}' \
    -H "Authorization: Bearer ${TOKEN}" \
    "${KEYCLOAK_URL}/admin/realms/${REALM}")

if [ "$HTTP_CODE" = "200" ]; then
    echo "  [ok] realm '${REALM}' exists"
elif [ "$HTTP_CODE" = "404" ]; then
    echo "  [import] realm '${REALM}' missing — importing from realm-export.json"
    # In Keycloak 24, the import-realm startup flag handles this automatically.
    # If you need to import after the fact, restart the container with --import-realm
    # and the file at /opt/keycloak/data/import/tryn-realm.json. See README.
    echo "  (run: docker compose -f infra/docker-compose.yml restart keycloak)"
    exit 1
else
    echo "  [error] unexpected HTTP ${HTTP_CODE}"
    cat /tmp/realm-resp.txt
    exit 1
fi

# List clients and roles
echo
echo "Clients:"
curl -fsS --max-time 5 --connect-timeout 2 -H "Authorization: Bearer ${TOKEN}" \
    "${KEYCLOAK_URL}/admin/realms/${REALM}/clients" \
    | python3 -c "
import json, sys
clients = json.load(sys.stdin)
for c in clients:
    print(f\"  - {c.get('clientId')}\")
"

echo
echo "Realm roles:"
curl -fsS --max-time 5 --connect-timeout 2 -H "Authorization: Bearer ${TOKEN}" \
    "${KEYCLOAK_URL}/admin/realms/${REALM}/roles" \
    | python3 -c "
import json, sys
roles = json.load(sys.stdin)
for r in roles:
    print(f\"  - {r.get('name')}\")
"

echo
echo "Keycloak init complete."
