#!/usr/bin/env bash
# Generic Docker HEALTHCHECK script used by services that need a custom check.
# The compose file already has healthchecks inline; this file is the pattern
# to copy if a service needs a non-trivial health probe.
#
# Usage: ./scripts/healthcheck.sh <service-name> <url>
# Returns 0 if healthy, 1 otherwise.

set -euo pipefail

SERVICE="${1:-}"
URL="${2:-}"

if [ -z "$SERVICE" ] || [ -z "$URL" ]; then
    echo "Usage: $0 <service-name> <url>" >&2
    exit 1
fi

if curl -fsS --max-time 5 --connect-timeout 2 --max-time 5 "$URL" >/dev/null 2>&1; then
    exit 0
else
    exit 1
fi
