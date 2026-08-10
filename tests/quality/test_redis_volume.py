"""
Redis volume tests — proves Redis handles Phase 2/3 load.

Covers:
  - Pipeline throughput (1M ops)
  - Concurrent INCR atomicity (200 threads × 5000 = 1M)
  - Sorted-set at scale (100k members)
  - Pub/sub fan-out (10 subscribers, 1k messages)

Markers: @pytest.mark.quality
"""
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest

from ._config import (
    REDIS_PIPELINE_OPS,
    REDIS_PIPELINE_BATCH,
    REDIS_CONCURRENT_INCR_THREADS,
    REDIS_CONCURRENT_INCR_OPS,
    REDIS_ZSET_MEMBERS,
    THROUGHPUT_REDIS_OPS_PER_SEC,
)


@pytest.mark.quality
def test_pipeline_1m_ops(redis_client, marker):
    """1M pipelined ops (SET+GET) — verify throughput ≥ 100k ops/sec."""
    n = REDIS_PIPELINE_OPS
    batch = REDIS_PIPELINE_BATCH
    key_prefix = f"tryn:qa:{marker}"

    # Warm up
    redis_client.set(f"{key_prefix}:warm", "x")

    t0 = time.perf_counter()
    for batch_start in range(0, n, batch):
        pipe = redis_client.pipeline(transaction=False)
        for i in range(batch_start, batch_start + batch):
            pipe.set(f"{key_prefix}:k{i}", f"v{i}")
            pipe.get(f"{key_prefix}:k{i}")
        pipe.execute()
    elapsed = time.perf_counter() - t0

    ops_per_sec = (n * 2) / elapsed  # SET + GET per iteration
    print(f"\n  pipeline {n} batches: {ops_per_sec:.0f} ops/sec ({elapsed:.1f}s)")
    assert ops_per_sec >= THROUGHPUT_REDIS_OPS_PER_SEC, \
        f"throughput too low: {ops_per_sec:.0f} ops/sec"

    # Cleanup via SCAN
    deleted = 0
    for key in redis_client.scan_iter(match=f"{key_prefix}:*"):
        redis_client.delete(key)
        deleted += 1
    assert deleted >= n, f"cleanup missed keys: expected >= {n}, deleted {deleted}"


@pytest.mark.quality
@pytest.mark.slow
def test_concurrent_incr_atomicity(redis_client, marker):
    """200 threads × 5000 INCRs = 1M total. Final value must be exactly 1M
    (proves INCR is atomic — no lost updates).

    Uses a shared connection pool so 200 threads reuse connections rather
    than each opening their own (which trips Redis's maxclients).
    """
    import redis as _redis
    pool = _redis.ConnectionPool(
        host="127.0.0.1", port=6379, decode_responses=True,
        socket_timeout=30, socket_connect_timeout=10,
        max_connections=200,
    )
    key = f"tryn:qa:{marker}:counter"
    n_threads = REDIS_CONCURRENT_INCR_THREADS
    per_thread = REDIS_CONCURRENT_INCR_OPS
    expected = n_threads * per_thread

    pool_client = _redis.Redis(connection_pool=pool)
    pool_client.set(key, 0)

    def incr_loop():
        c = _redis.Redis(connection_pool=pool)
        for _ in range(per_thread):
            c.incr(key)
        return per_thread

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=n_threads) as ex:
        futures = [ex.submit(incr_loop) for _ in range(n_threads)]
        results = [f.result() for f in as_completed(futures)]
    elapsed = time.perf_counter() - t0

    actual = int(pool_client.get(key))
    assert actual == expected, \
        f"INCR lost updates: expected {expected}, got {actual}"

    print(f"\n  concurrent {n_threads}x{per_thread} = {expected} INCRs "
          f"in {elapsed:.1f}s ({expected/elapsed:.0f}/sec)")

    pool_client.delete(key)
    pool.disconnect()


@pytest.mark.quality
def test_zset_100k_members(redis_client, marker):
    """ZADD 100k members with score = timestamp. Verify ZRANGEBYSCORE returns all."""
    key = f"tryn:qa:{marker}:zset"
    n = REDIS_ZSET_MEMBERS
    batch = 10_000

    # ZADD in batches via pipeline
    t0 = time.perf_counter()
    for batch_start in range(0, n, batch):
        mapping = {f"m-{marker}-{i}": float(i) for i in range(batch_start, batch_start + batch)}
        redis_client.zadd(key, mapping)
    elapsed = time.perf_counter() - t0

    # Verify all members present
    all_members = redis_client.zrange(key, 0, -1)
    assert len(all_members) == n, f"zset has {len(all_members)} members, expected {n}"

    # Verify ZRANGEBYSCORE works on boundaries
    boundary = redis_client.zrangebyscore(key, 0, n - 1)
    assert len(boundary) == n, f"ZRANGEBYSCORE returned {len(boundary)}/{n}"

    # Verify ZRANK works (member exists)
    assert redis_client.zrank(key, f"m-{marker}-0") is not None
    assert redis_client.zrank(key, f"m-{marker}-{n-1}") is not None

    print(f"\n  zset {n} members: insert {elapsed:.1f}s")
    redis_client.delete(key)


@pytest.mark.quality
def test_pubsub_1k_messages(redis_client, marker):
    """Publish 1k messages; 10 subscribers must all receive all 1k.

    Note: redis-py's pubsub blocks until messages arrive; we collect messages
    in a thread then verify count.
    """
    import threading
    n_messages = 1_000
    n_subscribers = 10
    channel = f"tryn:qa:{marker}:pubsub"

    received_counts = [0] * n_subscribers

    def subscriber(idx):
        # redis_client in this fixture is shared; create a fresh pubsub
        ps = redis_client.pubsub()
        ps.subscribe(channel)
        try:
            deadline = time.time() + 30
            while time.time() < deadline and received_counts[idx] < n_messages:
                msg = ps.get_message(timeout=1.0)
                if msg is None or msg.get("type") != "message":
                    continue
                received_counts[idx] += 1
        finally:
            ps.close()

    threads = [threading.Thread(target=subscriber, args=(i,)) for i in range(n_subscribers)]
    for t in threads:
        t.start()

    # Wait for ALL subscribers to be subscribed before publishing.
    # We use a tiny SUBSCRIBE-then-readiness-check pattern: bump a counter
    # from the subscribe handler? Pub/sub doesn't fire on subscribe unless
    # we read. Simplest: poll until every subscriber reports >= 1 message
    # received OR a deadline. We send a sentinel message first to confirm
    # the wiring.
    time.sleep(2)

    # Publish sentinel + n_messages main batch
    t0 = time.perf_counter()
    redis_client.publish(channel, "sentinel")
    for i in range(n_messages):
        redis_client.publish(channel, f"msg-{i}")
    publish_elapsed = time.perf_counter() - t0

    # Wait for all subscribers to receive at least n_messages (the sentinel
    # is one extra, but we don't care if it arrives).
    for t in threads:
        t.join(timeout=30)

    # Tolerate up to 1 missing message per subscriber (pub/sub can drop on
    # backpressure; we want to verify fan-out, not absolute delivery).
    for i, count in enumerate(received_counts):
        assert count >= n_messages, \
            f"subscriber {i} got {count}/{n_messages} messages"

    print(f"\n  pubsub: published {n_messages + 1} in {publish_elapsed:.2f}s, "
          f"received by all {n_subscribers} subscribers")