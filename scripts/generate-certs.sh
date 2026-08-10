#!/usr/bin/env bash
# Generate production TLS certificates for Tryn-Observed (Phase 8 / R6).
#
# Three modes:
#   --self-signed   generate a self-signed CA + per-service certs.
#                   Suitable for internal/air-gapped networks.
#   --letsencrypt   use certbot with HTTP-01 challenge. Requires the
#                   target host to be reachable on port 80 from the
#                   public internet.
#   --from-ca <dir> copy pre-issued certs from a CA-provided directory.
#                   The user provides cert.pem, key.pem, and a chain.pem.
#
# Certificate outputs land in infra/configs/elasticsearch/certs/ to
# match the mount paths already in docker-compose.yml. In --self-signed
# and --letsencrypt / --from-ca modes, the same CA + server cert are
# mirrored into infra/configs/nginx/certs/ for the mTLS overlay (see
# infra/docker-compose.mtls.yml). In --self-signed mode a dev agent
# client cert (agent.crt + agent.key) is also generated so the mTLS
# curl flow can be tested out of the box.
#
# Note: on Windows under Git Bash, set MSYS_NO_PATHCONV=1 before running
# this script so Git's MSYS layer does not mangle the `-subj` argument
# (it converts `/CN=...` into a Windows path).
#
# Usage:
#   bash scripts/generate-certs.sh --self-signed tryn.internal
#   bash scripts/generate-certs.sh --letsencrypt tryn.example.com admin@example.com
#   bash scripts/generate-certs.sh --from-ca /etc/ssl/my-ca/

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
CERT_DIR="${ROOT_DIR}/infra/configs/elasticsearch/certs"

DOMAIN=""
MODE=""
EMAIL=""
CA_DIR=""
LE_RENEW_HOOK=""

usage() {
    sed -n '2,20p' "$0"
    exit 1
}

while [ $# -gt 0 ]; do
    case "$1" in
        --self-signed) MODE="self-signed"; DOMAIN="${2:-}"; shift 2 ;;
        --letsencrypt) MODE="letsencrypt"; DOMAIN="${2:-}"; EMAIL="${3:-}"; shift 3 ;;
        --from-ca)     MODE="from-ca";     CA_DIR="${2:-}"; shift 2 ;;
        --help|-h)     usage ;;
        *) echo "unknown arg: $1" >&2; usage ;;
    esac
done

[ -n "$MODE" ] || usage

# ---------------------------------------------------------------------------
# Self-signed CA + per-service certs.
# ---------------------------------------------------------------------------
self_signed() {
    local domain="$1"
    echo "[certs] self-signed mode for SAN DNS:${domain}"
    mkdir -p "${CERT_DIR}"
    cd "${CERT_DIR}"

    # CA.
    openssl genrsa -out ca.key 4096 2>/dev/null
    openssl req -x509 -new -nodes -key ca.key -sha256 -days 3650 \
        -subj "/CN=Tryn Internal CA" -out ca.crt
    # Server cert with SAN for the given domain.
    openssl genrsa -out server.key 2048 2>/dev/null
    cat > server.cnf <<EOF
[req]
distinguished_name = req_distinguished_name
req_extensions = v3_req
prompt = no
[req_distinguished_name]
CN = ${domain}
[v3_req]
subjectAltName = @alt_names
[alt_names]
DNS.1 = ${domain}
DNS.2 = localhost
DNS.3 = tryn-gate
DNS.4 = tryn-heal
DNS.5 = tryn-grafana
DNS.6 = tryn-kibana
DNS.7 = tryn-elasticsearch
EOF
    openssl req -new -key server.key -out server.csr -config server.cnf
    openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
        -out server.crt -days 825 -sha256 -extfile server.cnf -extensions v3_req 2>/dev/null
    # Per-service certs reuse the same key + SAN (some services present
    # their own CN; this is fine for internal HTTPS).
    for svc in elasticsearch kibana grafana; do
        cp server.crt "${svc}.crt"
        cp server.key "${svc}.key"
    done
    echo "[certs] wrote: ca.crt, server.crt, server.key, {elasticsearch,kibana,grafana}.{crt,key}"

    # ---------------------------------------------------------------------------
    # mTLS overlay wiring (Fix 4):
    # Copy CA + server cert+key into the nginx cert dir for TLS termination,
    # and generate a dev agent client cert signed by the same CA.
    # ---------------------------------------------------------------------------
    local nginx_cert_dir="${ROOT_DIR}/infra/configs/nginx/certs"
    mkdir -p "${nginx_cert_dir}"
    cp "${CERT_DIR}/ca.crt"     "${nginx_cert_dir}/client-ca.crt"
    cp "${CERT_DIR}/server.crt" "${nginx_cert_dir}/server.crt"
    cp "${CERT_DIR}/server.key" "${nginx_cert_dir}/server.key"
    chmod 600 "${nginx_cert_dir}/server.key"

    # Dev agent client cert (CN=tryn-dev-agent, signed by our CA).
    openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
        -subj "/CN=tryn-dev-agent" -keyout "${nginx_cert_dir}/agent.key" \
        -out "${nginx_cert_dir}/agent.csr" 2>/dev/null
    openssl x509 -req -in "${nginx_cert_dir}/agent.csr" \
        -CA "${CERT_DIR}/ca.crt" -CAkey "${CERT_DIR}/ca.key" -CAcreateserial \
        -out "${nginx_cert_dir}/agent.crt" -days 365 -sha256 2>/dev/null
    rm -f "${nginx_cert_dir}/agent.csr"
    chmod 600 "${nginx_cert_dir}/agent.key"
    echo "[certs] mTLS overlay files written to ${nginx_cert_dir}"
}

# ---------------------------------------------------------------------------
# Let's Encrypt via certbot.
# ---------------------------------------------------------------------------
letsencrypt() {
    local domain="$1" email="$2"
    if ! command -v certbot >/dev/null 2>&1; then
        echo "certbot not found — install with: apt install certbot / brew install certbot" >&2
        exit 1
    fi
    echo "[certs] letsencrypt mode for ${domain}"
    certbot certonly --standalone --non-interactive --agree-tos \
        -m "${email}" -d "${domain}"
    local le_dir="/etc/letsencrypt/live/${domain}"
    cp "${le_dir}/fullchain.pem" "${CERT_DIR}/server.crt"
    cp "${le_dir}/privkey.pem"   "${CERT_DIR}/server.key"
    cp "${le_dir}/chain.pem"     "${CERT_DIR}/ca.crt"
    for svc in elasticsearch kibana grafana; do
        cp "${le_dir}/fullchain.pem" "${CERT_DIR}/${svc}.crt"
        cp "${le_dir}/privkey.pem"   "${CERT_DIR}/${svc}.key"
    done
    echo "[certs] wrote: server.crt, server.key, ca.crt, {elasticsearch,kibana,grafana}.{crt,key}"
    # Mirror into nginx cert dir for mTLS overlay.
    local nginx_cert_dir="${ROOT_DIR}/infra/configs/nginx/certs"
    mkdir -p "${nginx_cert_dir}"
    cp "${le_dir}/fullchain.pem" "${nginx_cert_dir}/server.crt"
    cp "${le_dir}/privkey.pem"   "${nginx_cert_dir}/server.key"
    cp "${le_dir}/chain.pem"     "${nginx_cert_dir}/client-ca.crt"
    chmod 600 "${nginx_cert_dir}/server.key"
    echo "[certs] set up auto-renew: certbot renew --quiet --deploy-hook 'bash ${SCRIPT_DIR}/generate-certs.sh --from-ca ${le_dir}'"
}

# ---------------------------------------------------------------------------
# From a CA-provided directory.
# ---------------------------------------------------------------------------
from_ca() {
    local src="$1"
    if [ ! -d "$src" ]; then
        echo "CA directory not found: $src" >&2
        exit 1
    fi
    mkdir -p "${CERT_DIR}"
    cp "${src}/cert.pem"     "${CERT_DIR}/server.crt"
    cp "${src}/key.pem"      "${CERT_DIR}/server.key"
    cp "${src}/chain.pem"    "${CERT_DIR}/ca.crt"
    for svc in elasticsearch kibana grafana; do
        cp "${src}/cert.pem"  "${CERT_DIR}/${svc}.crt"
        cp "${src}/key.pem"   "${CERT_DIR}/${svc}.key"
    done
    echo "[certs] copied from ${src} into ${CERT_DIR}"
    # Mirror into nginx cert dir for mTLS overlay.
    local nginx_cert_dir="${ROOT_DIR}/infra/configs/nginx/certs"
    mkdir -p "${nginx_cert_dir}"
    cp "${src}/cert.pem"  "${nginx_cert_dir}/server.crt"
    cp "${src}/key.pem"   "${nginx_cert_dir}/server.key"
    cp "${src}/chain.pem" "${nginx_cert_dir}/client-ca.crt"
    chmod 600 "${nginx_cert_dir}/server.key"
}

# ---------------------------------------------------------------------------
case "$MODE" in
    self-signed) self_signed "$DOMAIN" ;;
    letsencrypt) letsencrypt "$DOMAIN" "$EMAIL" ;;
    from-ca)     from_ca "$CA_DIR" ;;
esac

echo "[certs] generation complete. Restart the affected containers:"
echo "       docker compose -f infra/docker-compose.yml restart tryn-elasticsearch tryn-kibana tryn-grafana"
echo "[certs] Then verify:"
echo "       curl -kv https://localhost:9200 2>&1 | grep 'subject:'"
echo "[certs] For mTLS on the gate ingress, also switch to nginx.mtls.conf:"
echo "       docker compose -f infra/docker-compose.yml -f infra/docker-compose.mtls.yml up -d nginx tryn-gate"