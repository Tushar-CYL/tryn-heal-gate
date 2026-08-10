"""
Redis connectivity + basic ops tests.
"""

import os
import pytest
import redis

REDIS_HOST = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))


@pytest.fixture
def client():
    return redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        decode_responses=True,
        socket_timeout=5,
    )


def test_redis_ping(client):
    assert client.ping() is True


def test_redis_set_get_roundtrip(client):
    key = "tryn:test:setget"
    client.set(key, "hello-tryn", ex=30)
    try:
        assert client.get(key) == "hello-tryn"
    finally:
        client.delete(key)


def test_redis_incr_decr(client):
    key = "tryn:test:counter"
    client.set(key, 0)
    try:
        client.incr(key)
        client.incr(key)
        client.incrby(key, 5)
        assert int(client.get(key)) == 7
        client.decr(key)
        assert int(client.get(key)) == 6
    finally:
        client.delete(key)


def test_redis_ttl_works(client):
    key = "tryn:test:ttl"
    client.set(key, "value", ex=2)
    ttl = client.ttl(key)
    assert 0 < ttl <= 2
    client.delete(key)


def test_redis_zadd_zrange_for_collusion_window(client):
    """Verify sorted-set ops used by the collusion window (doc §4.3)."""
    key = "tryn:test:zset"
    try:
        client.zadd(key, {"a": 1.0, "b": 2.0, "c": 3.0})
        # ZRANGEBYSCORE 1..3 returns all three
        result = client.zrangebyscore(key, 1, 3)
        assert set(result) == {"a", "b", "c"}
    finally:
        client.delete(key)
