"""
Unit tests for the behavioral drift check.

The baseline is EMA-updated on every request. We test that:
  - the first baseline insertion happens cleanly (no prior baseline)
  - subsequent identical vectors produce high similarity (no drift)
  - vector search returns the agent's own baseline
"""

from __future__ import annotations

import uuid

import pytest

from gate.embedding import encode
from gate.services import qdrant


@pytest.mark.usefixtures("cleanup_agent")
def test_baseline_first_insertion(cleanup_agent):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    pid = qdrant.upsert_baseline(aid, encode("read order status"))
    assert pid
    sim = qdrant.search_baseline(aid, encode("read order status"))
    assert sim > 0.95


@pytest.mark.usefixtures("cleanup_agent")
def test_baseline_ema_stays_close(cleanup_agent):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    # Seed with one example.
    qdrant.upsert_baseline(aid, encode("read order status"))
    # EMA-update with very similar text 10 times.
    for _ in range(10):
        qdrant.upsert_baseline(aid, encode("read order status"))
    # The baseline should still be close to the original (EMA, α=0.05).
    sim = qdrant.search_baseline(aid, encode("read order status"))
    assert sim > 0.95
