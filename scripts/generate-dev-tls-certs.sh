#!/usr/bin/env bash
# Wrapper script for generate-dev-tls-certs.py.
#
# Phase 8 — generates self-signed dev TLS certs for ES, Kibana, Grafana.
# The actual cert generation is in Python because Git Bash on Windows
# rewrites openssl's "-subj /CN=..." argument (the leading slash is
# interpreted as a path). The Python wrapper uses the `cryptography`
# library — already a transitive dependency of httpx / hvac / qdrant.
#
# Run:
#   bash scripts/generate-dev-tls-certs.sh
#
# Idempotent — re-running overwrites the certs.

set -euo pipefail
# PKCS12 generation inside generate-dev-tls-certs.py shells out to
# openssl. On Git Bash on Windows, MSYS rewrites openssl's -name
# argument (the leading forward slash looks like a path). Export
# MSYS_NO_PATHCONV=1 so the openssl child sees the literal flag.
export MSYS_NO_PATHCONV=1
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec python3 "$REPO_ROOT/scripts/generate-dev-tls-certs.py" "$@"