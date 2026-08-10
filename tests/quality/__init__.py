"""Phase 1 large-scale cross-verification test suite.

These tests verify that the foundation infrastructure (Postgres, Redis, Qdrant,
Elasticsearch, OPA, Redpanda) holds up at realistic Phase 2/3 load — not just
"the service is up" but "the service handles thousands of items per second".

Markers:
    quality: opt-in via `pytest -m quality` (excluded by default)
    slow:    >60s — opt-in via `pytest -m quality` (excluded by `-m "not slow"`)

Run patterns:
    pytest tests/unit/ -v                   # fast smoke (~30s)
    pytest tests/quality/ -m "quality and not slow" -v   # quality smoke (~3 min)
    pytest tests/quality/ -v                # full quality suite (~12-15 min)
"""