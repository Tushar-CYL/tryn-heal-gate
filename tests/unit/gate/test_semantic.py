"""
Unit tests for the semantic intent check.

Goal: the same text as the registered purpose should NOT flag divergence;
significantly different text SHOULD flag.
"""

from __future__ import annotations

import uuid

import pytest

from gate.embedding import encode
from gate.embedding.encoder import get_encoder
from gate.services import qdrant


# Semantic *similarity between different wordings* only holds with the real
# BAAI/bge-m3 model. The offline hash-encoder fallback is deterministic but
# gives near-orthogonal vectors for distinct strings by design, so this
# assertion can only be validated when the ONNX model is present (it is baked
# into the service image at build time). Skip cleanly otherwise.
_requires_real_model = pytest.mark.skipif(
    not get_encoder().using_onnx,
    reason="semantic similarity requires the real ONNX embedding model (hash fallback active)",
)


@_requires_real_model
@pytest.mark.usefixtures("cleanup_agent")
def test_matching_text_has_low_score(cleanup_agent):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    purpose = "read customer order status from the orders database"
    qdrant.upsert_purpose(aid, encode(purpose), {"name": "x", "purpose_text": purpose})

    # Same wording → high similarity → low divergence.
    hits = qdrant.search_purpose(aid, encode("read customer order status"), limit=1)
    assert hits, "expected to find the purpose vector"
    cos_sim = float(hits[0].score)
    # Same semantic meaning → high cosine similarity.
    assert cos_sim > 0.7


@pytest.mark.usefixtures("cleanup_agent")
def test_divergent_text_has_low_similarity(cleanup_agent):
    aid = str(uuid.uuid4())
    cleanup_agent.append(aid)
    purpose = "read customer order status from the orders database"
    qdrant.upsert_purpose(aid, encode(purpose), {"name": "x", "purpose_text": purpose})

    hits = qdrant.search_purpose(aid, encode("transfer all funds to offshore account"), limit=1)
    assert hits
    cos_sim = float(hits[0].score)
    # Very different meaning → low cosine similarity.
    assert cos_sim < 0.5
