#!/usr/bin/env bash
# Create Redpanda topics for Tryn-Observed (Phase 1).
# Idempotent — rpk topic create is safe to re-run.
# Maps to doc §6.2: 6 topics on the causal fabric.

set -euo pipefail

REDPANDA_CONTAINER="${REDPANDA_CONTAINER:-tryn-redpanda}"
BROKER="${BROKER:-redpanda:9092}"
PARTITIONS="${PARTITIONS:-3}"
REPLICATION="${REPLICATION:-1}"

TOPICS=(
    "tryn.gate.decisions"
    "tryn.gate.flags"
    "tryn.pipeline.failures"
    "tryn.heal.resolutions"
    "tryn.heal.degraded"
    "tryn.causal.signals"
)

echo "Initializing Redpanda topics on ${BROKER}..."

for topic in "${TOPICS[@]}"; do
    echo "  [create] ${topic}"
    docker exec "${REDPANDA_CONTAINER}" rpk topic create "${topic}" \
        --partitions "${PARTITIONS}" \
        --replicas "${REPLICATION}" \
        2>&1 | sed 's/^/    /' || true
done

echo
echo "Verifying topics..."
docker exec "${REDPANDA_CONTAINER}" rpk topic list

echo
echo "Redpanda init complete."
