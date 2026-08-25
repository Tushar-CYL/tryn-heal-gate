"""
Unit tests for the cross-agent collusion detection.
"""

from __future__ import annotations

import uuid

import pytest

from gate.config import SETTINGS
from gate.services import redis_client


@pytest.mark.usefixtures("cleanup_redis")
def test_single_agent_no_collusion(cleanup_redis):
    aid = str(uuid.uuid4())
    redis_client.record_access(aid, "financial_data", "read", "high_sensitivity")
    flag, evidence = redis_client.has_collusion_pattern(
        [aid], SETTINGS.collusion_window_minutes and {"high_sensitivity"},
        SETTINGS.collusion_window_minutes,
    )
    # Single agent → no collusion regardless of resource type.
    assert flag is False
    assert evidence == []


@pytest.mark.usefixtures("cleanup_redis")
def test_multi_agent_different_types_flags(cleanup_redis):
    a1 = str(uuid.uuid4())
    a2 = str(uuid.uuid4())
    # Two agents each grab a different sensitive data_type — combined they
    # reconstruct a sensitive record (master-doc §337), so this must flag.
    redis_client.record_access(a1, "financial_data", "read", "financial")
    redis_client.record_access(a2, "user_pii", "read", "pii")
    flag, evidence = redis_client.has_collusion_pattern(
        [a1, a2], {"financial", "pii"}, SETTINGS.collusion_window_minutes
    )
    assert flag is True
    assert len(evidence) >= 2


@pytest.mark.usefixtures("cleanup_redis")
def test_multi_agent_same_type_no_flag(cleanup_redis):
    """Two agents both touching only financial_data → not enough diversity."""
    a1 = str(uuid.uuid4())
    a2 = str(uuid.uuid4())
    redis_client.record_access(a1, "financial_data", "read", "high_sensitivity")
    redis_client.record_access(a2, "financial_data", "read", "high_sensitivity")
    flag, evidence = redis_client.has_collusion_pattern(
        [a1, a2], {"high_sensitivity"}, SETTINGS.collusion_window_minutes
    )
    # Only one resource type collective → no collusion flag.
    assert flag is False
