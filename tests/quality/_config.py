"""
Scale constants for Phase 1 quality tests.

Sized to fit within ~3 GB Docker memory budget while still exercising
realistic Phase 2/3 loads. Smaller-than-1M targets are deliberate:
100k Postgres rows + 50k Qdrant vectors + 100k ES docs is plenty to prove
the infrastructure holds; pushing further risks OOMing the dev box.
"""

# Postgres
PG_AGENTS_VOLUME = 100_000        # bulk insert target
PG_AUDIT_VOLUME = 500_000         # bulk audit_log target
PG_CONCURRENT_WRITERS = 20        # threads for concurrency tests

# Redis
REDIS_PIPELINE_OPS = 1_000_000    # total pipelined ops
REDIS_PIPELINE_BATCH = 1_000      # ops per pipeline
REDIS_CONCURRENT_INCR_THREADS = 200
REDIS_CONCURRENT_INCR_OPS = 5_000 # per thread
REDIS_ZSET_MEMBERS = 100_000

# Qdrant
QDRANT_VOLUME_VECTORS = 50_000    # bulk upsert target
QDRANT_CONCURRENT_UPSERTERS = 20
QDRANT_VECTOR_SIZE = 1024         # must match what init-qdrant.sh creates

# Elasticsearch
ES_VOLUME_DOCS = 100_000          # bulk index target
ES_CONCURRENT_SEARCHERS = 50
ES_CONCURRENT_SEARCHES_PER_THREAD = 100

# OPA
OPA_SEQUENTIAL_EVALS = 100_000    # single-thread throughput test
OPA_LATENCY_SAMPLE = 10_000       # for percentile measurement
OPA_CONCURRENT_THREADS = 50
OPA_CONCURRENT_EVALS_PER_THREAD = 100

# Redpanda
KAFKA_BULK_PRODUCE = 500_000      # bulk producer test
KAFKA_CONCURRENT_PRODUCERS = 50
KAFKA_PER_PRODUCER = 10_000
KAFKA_IDEMPOTENT_TEST = 5_000

# Cross-service
CROSS_PIPELINE_EVENTS = 10_000    # Kafka→PG
CROSS_PIPELINE_FAILURES = 1_000   # full Kafka→PG→ES flow

# Throughput thresholds (informational — tests assert at least this)
THROUGHPUT_PG_AGENTS_PER_SEC = 10_000
THROUGHPUT_REDIS_OPS_PER_SEC = 100_000
THROUGHPUT_QDRANT_VECS_PER_SEC = 1_000
THROUGHPUT_ES_DOCS_PER_SEC = 5_000
THROUGHPUT_KAFKA_MSG_PER_SEC = 10_000
THROUGHPUT_OPA_RPS = 500
LATENCY_OPA_P99_MS = 50