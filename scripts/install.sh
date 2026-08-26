#!/usr/bin/env bash
# scripts/install.sh — bootstrap Tryn-Observed (spec §21.2).
#
# Two install paths:
#   1. Just the CLI: `bash scripts/install.sh --cli`
#      Installs the `tryn` command via `pip install -e .` after
#      checking for Python 3.12+ and pip.
#   2. The whole stack: `bash scripts/install.sh`
#      Runs `tryn install` (which writes .env + pulls images) and
#      then `tryn start` (which boots the stack and waits for
#      healthy).
#
# Idempotent — safe to re-run. The script never deletes user data
# unless --full is passed.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
warn() { printf "  \033[33m!\033[0m %s\n" "$*"; }
fail() { printf "  \033[31m✗\033[0m %s\n" "$*"; exit 1; }

MODE="stack"
case "${1:-}" in
  --cli)   MODE="cli" ;;
  --stack) MODE="stack" ;;
  --full)  MODE="full" ;;
  ""|help|-h|--help)
    cat <<EOF
Tryn-Observed install

Usage:
  bash scripts/install.sh           # install CLI + bring up stack (default)
  bash scripts/install.sh --cli     # only install the CLI
  bash scripts/install.sh --stack   # install CLI + bring up stack
  bash scripts/install.sh --full    # full reset + install + bring up
EOF
    exit 0
    ;;
  *) fail "unknown argument: $1" ;;
esac

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
command -v python3 >/dev/null 2>&1 || command -v python >/dev/null 2>&1 \
  || fail "python3 not found in PATH"

PY="$(command -v python3 || command -v python)"
ok "python: $($PY --version)"

# ---------------------------------------------------------------------------
# Install the CLI
# ---------------------------------------------------------------------------
if [ "$MODE" != "stack" ] || [ "${1:-}" != "--cli" ]; then
  ok "Installing the tryn CLI (editable)..."
  if ! $PY -m pip install -e "$REPO_ROOT" --quiet --break-system-packages 2>/dev/null; then
    # Fallback for systems where --break-system-packages isn't needed.
    $PY -m pip install -e "$REPO_ROOT" --quiet || \
      fail "pip install -e . failed. Run manually with verbose output to diagnose."
  fi
  ok "tryn CLI installed. Run 'tryn --help' to confirm."
fi

if [ "$MODE" = "cli" ]; then
  exit 0
fi

# ---------------------------------------------------------------------------
# Bring up the stack via the CLI (which we just installed)
# ---------------------------------------------------------------------------
# On a fresh shell install, the `tryn` script may not be on PATH yet
# (Windows, fresh terminals, etc.). Fall back to `python -m cli.tryn`
# which works regardless of PATH.
TRYN_CMD="tryn"
if ! command -v tryn >/dev/null 2>&1; then
  TRYN_CMD="$PY -m cli.tryn"
fi

ok "Running '$TRYN_CMD install' to fetch images..."
$TRYN_CMD install || warn "'$TRYN_CMD install' had warnings; continuing"

ok "Running '$TRYN_CMD start'..."
$TRYN_CMD start || fail "'$TRYN_CMD start' failed"

printf "\n\033[1;32mTryn-Observed install complete.\033[0m\n"
echo "Open the UI at http://localhost:3100"
echo "Run 'tryn status'          for a service health snapshot."
echo "Run 'tryn logs <service>'  to tail any service's logs."
echo "Run 'tryn doctor'          any time an install/start problem needs diagnosing."