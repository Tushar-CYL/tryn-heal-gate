"""
Unit tests for the embedding encoder (HashEncoder fallback path).

The OnnxEncoder will pick the hash encoder when no model file is on disk;
that's the build default in CI. These tests cover the deterministic
properties of the hash encoder so the rest of the pipeline has a stable
1014-dim cosine vector to work with.
"""

from __future__ import annotations

import numpy as np

from gate.embedding import cosine, encode, get_encoder


def test_hf_seed_is_1024():
    """Encoder must produce 1024-dim vectors."""
    vec = encode("hello world")
    assert vec.shape == (1024,)


def test_determinism():
    """Same text must produce the same vector across calls."""
    v1 = encode("read the order")
    v2 = encode("read the order")
    assert np.allclose(v1, v2)


def test_distinct_texts_are_distinct():
    """Different texts should produce distant vectors."""
    v1 = encode("read the order")
    v2 = encode("transfer all funds to offshore account")
    sim = cosine(v1, v2)
    # Hash encoder should produce vectors with low similarity for very different text.
    assert sim < 0.5


def test_normalized():
    """Vectors must be unit-normalized so cosine similarity is valid."""
    vec = encode("hello world")
    norm = float(np.linalg.norm(vec))
    assert abs(norm - 1.0) < 1e-4


def test_encoder_singleton():
    """get_encoder() must return the same instance across calls."""
    a = get_encoder()
    b = get_encoder()
    assert a is b
