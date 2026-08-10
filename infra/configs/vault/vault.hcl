# HashiCorp Vault configuration for Tryn-Observed
# Used when Vault is started in non-dev mode (production path via scripts/init-vault.sh).
# In dev mode (Phase 1 default), most of this is bypassed by the -dev flag.

ui = true

# Storage: file backend for single-node. Use raft/Consul for HA clusters.
storage "file" {
  path = "/vault/file"
}

# Network listeners
listener "tcp" {
  address       = "0.0.0.0:8200"
  tls_cert_file = "/vault/tls/tls.crt"
  tls_key_file  = "/vault/tls/tls.key"
  # mTLS requires client certs in front of every service in Phase 8.
  tls_require_and_verify_client_cert = false
}

# API address used by clients (override in production with DNS or LB)
api_addr = "http://vault:8200"

# Cluster address for HA mode (single-node placeholder)
cluster_addr = "http://vault:8201"

# Disable mlock in containerized environments (not recommended for prod)
disable_mlock = true
