#!/usr/bin/env bash
# scripts/export-helm.sh — package the Helm chart for air-gapped install
# (spec §24.3). On an internet-connected machine, this script:
#
#   1. Packages the helm/ tree into a tarball.
#   2. Calls `helm package helm/ -d ./dist` to produce a chart archive
#      named like `tryn-observed-<version>.tgz`.
#   3. Prints the path so the user can scp it to the air-gapped box.
#
# On the air-gapped box, the operator does:
#
#   helm install tryn-observed ./tryn-observed-chart.tgz \
#     --set llm.mode=offline \
#     -n tryn-observed
#
# Idempotent — re-runs just overwrite the existing tarball.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

VERSION="${VERSION:-0.9.0}"
OUT_DIR="${OUT_DIR:-./dist}"
CHART_NAME="tryn-observed"
TARBALL="${OUT_DIR}/${CHART_NAME}-${VERSION}.tgz"

ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
warn() { printf "  \033[33m!\033[0m %s\n" "$*"; }
fail() { printf "  \033[31m✗\033[0m %s\n" "$*"; exit 1; }

# helm preflight.
command -v helm >/dev/null 2>&1 \
  || fail "helm not found in PATH — install helm 3.x first"

[ -d "${REPO_ROOT}/helm" ] || fail "helm/ directory missing — nothing to package"

mkdir -p "${OUT_DIR}"

ok "Packaging ${CHART_NAME} v${VERSION}..."
helm package "${REPO_ROOT}/helm" \
  --version "${VERSION}" \
  --app-version "${VERSION}" \
  --destination "${OUT_DIR}" \
  || fail "helm package failed"

ok "Chart packaged at ${TARBALL}"
echo
echo "Next steps (air-gapped machine):"
echo "  helm install ${CHART_NAME} ${TARBALL} \\"
echo "    --set llm.mode=offline \\"
echo "    --set llm.offline.ollamaUrl=http://ollama:11434 \\"
echo "    -n ${CHART_NAME}"